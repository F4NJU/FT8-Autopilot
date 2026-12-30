"""Local operating history. Keep radio decisions independent of report I/O."""
from __future__ import annotations

import logging
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .engine.location import distance_and_bearing, grid_to_location
from .logbooks import contact_key
from .worked.bands import BandResolver
from .worked.contacts import read_contacts

LOGGER = logging.getLogger(__name__)


def stamp(at):
    return at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@dataclass(frozen=True)
class Report:
    total: int
    attempts: int
    completed: int
    farthest: tuple[int, str]
    bands: list
    countries: list
    hours: list
    openings: list
    days: list
    unique_calls: int
    modes: list
    efficiency: list
    yield_by_band: list


class StationHistory:
    """Owned by the backend thread. No network, ADIF comments or API keys here."""

    def __init__(self, path, station, session, resolver):
        self.station = station.strip().upper()
        self.session = session
        self.resolver = resolver
        self.db = sqlite3.connect(path, timeout=0.1)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS contacts(
                station TEXT, id TEXT PRIMARY KEY, session TEXT, utc TEXT, call TEXT,
                band TEXT, mode TEXT, country TEXT, km INTEGER);
            CREATE INDEX IF NOT EXISTS contact_time ON contacts(station,utc);
            CREATE INDEX IF NOT EXISTS contact_session ON contacts(station,session,utc);
            CREATE TABLE IF NOT EXISTS replies(
                station TEXT, session TEXT, utc TEXT, band TEXT, mode TEXT, call TEXT, success INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS reply_time ON replies(station,utc);
            CREATE INDEX IF NOT EXISTS reply_session ON replies(station,session);
            CREATE TABLE IF NOT EXISTS cq_calls(
                station TEXT, session TEXT, utc TEXT, band TEXT, answered INTEGER DEFAULT 0,
                PRIMARY KEY(station,session,utc,band));
            CREATE TABLE IF NOT EXISTS reception(
                station TEXT, session TEXT, utc TEXT, band TEXT, mode TEXT, heard INTEGER,
                PRIMARY KEY(station,session,utc,band,mode));
            CREATE INDEX IF NOT EXISTS reception_time ON reception(station,utc);
        """)
        if "abandoned" not in {row[1] for row in self.db.execute("PRAGMA table_info(replies)")}:
            with self.db:
                self.db.execute("ALTER TABLE replies ADD COLUMN abandoned INTEGER DEFAULT 0")
        self.last_reply = None
        self.minutes = defaultdict(set)
        self.flush_at = None
        self.cache_key = None
        self.weights = {}
        self.observations = {}
        self.visited = set()
        self.last_band = None

    def _row(self, key, packet, band, session):
        local = grid_to_location(packet.my_grid)
        remote = grid_to_location(packet.dx_grid)
        route = distance_and_bearing(local, remote) if local and remote else None
        country = self.resolver.resolve(packet.dx_call).country_name
        return (self.station, key, session, stamp(packet.time_on), packet.dx_call.upper(),
                band, packet.mode.upper(), country, route[0] if route else None)

    def seed(self, path, now):
        if not path.is_file():
            return
        contacts, _ = read_contacts(path, self.station, now - timedelta(days=90), now, history_only=True)
        if not contacts:
            return
        # Reopening the same log should not resolve DXCC and distance again for
        # contacts already in history. Keep INSERT OR IGNORE for concurrent writes.
        existing = {key for (key,) in self.db.execute(
            "SELECT id FROM contacts WHERE station=? AND utc BETWEEN ? AND ?",
            (self.station, stamp(contacts[-1].packet.time_on), stamp(contacts[0].packet.time_on)))}
        self.cache_key = None
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?,?,?,?,?,?)",
                                (self._row(c.key, c.packet, c.band, "") for c in contacts if c.key not in existing))

    def logged(self, packet):
        if packet.mode.upper() not in ("FT8", "FT4"):
            return
        try:
            key = contact_key(packet, self.station)
        except ValueError:
            return
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?,?,?,?,?,?)",
                            self._row(key, packet, BandResolver().resolve(packet.tx_frequency), self.session))
            self.cache_key = None

    def cq_event(self, frequency, slot, answered=False):
        band = BandResolver().resolve(frequency) if frequency else None
        if not band or not slot:
            return
        key = self.station, self.session, stamp(datetime.fromtimestamp(slot, timezone.utc)), band
        with self.db:
            if answered:
                self.db.execute("UPDATE cq_calls SET answered=1 WHERE station=? AND session=? AND utc=? AND band=?", key)
            else:
                self.db.execute("INSERT OR IGNORE INTO cq_calls(station,session,utc,band) VALUES(?,?,?,?)", key)

    def abandon(self):
        if self.last_reply:
            with self.db:
                self.db.execute("UPDATE replies SET abandoned=1 WHERE rowid=? AND session=? AND success=0",
                                (self.last_reply[0], self.session))
            self.last_reply = None

    def sent(self, call, frequency, mode, now):
        band = BandResolver().resolve(frequency) if frequency else None
        if not band:
            return
        self.abandon()
        with self.db:
            row = self.db.execute("INSERT INTO replies(station,session,utc,band,mode,call) VALUES(?,?,?,?,?,?)",
                                  (self.station, self.session, stamp(now), band, mode, call.upper()))
            self.last_reply = (row.lastrowid, call.upper(), now, band, mode)
            self.cache_key = None

    def disconnected(self):
        self.abandon()

    def completed(self, call, now, frequency=None, mode=None):
        if (self.last_reply and self.last_reply[1] == call.upper() and now is not None
                and (not frequency or BandResolver().resolve(frequency) == self.last_reply[3])
                and (not mode or mode == self.last_reply[4])
                and timedelta(0) <= now - self.last_reply[2] <= timedelta(minutes=15)):
            with self.db:
                self.db.execute("UPDATE replies SET success=1 WHERE rowid=? AND session=?",
                                (self.last_reply[0], self.session))
            self.cache_key = None
            self.last_reply = None

    def heard(self, band, mode, call, now):
        if call and call != self.station:
            self.minutes[stamp(now)[:16], band, mode].add(call)

    def tick(self, now, status):
        if self.flush_at and now < self.flush_at:
            return
        self.flush_at = now + timedelta(seconds=30)
        band = BandResolver().resolve(status.dial_frequency) if status.dial_frequency else None
        if band and status.mode in ("FT8", "FT4") and not status.transmitting:
            self.minutes.setdefault((stamp(now)[:16], band, status.mode), set())
        self.flush(stamp(now)[:16])

    def flush(self, current=None):
        with self.db:
            self.db.executemany("""INSERT INTO reception VALUES(?,?,?,?,?,?)
                ON CONFLICT(station,session,utc,band,mode) DO UPDATE SET heard=max(heard,excluded.heard)""",
                ((self.station, self.session, minute, band, mode, len(calls))
                 for (minute, band, mode), calls in self.minutes.items() if minute != current))
        self.minutes = defaultdict(set, {k: v for k, v in self.minutes.items() if k[0] == current})

    def close(self):
        try:
            self.abandon()
            self.flush()
        finally:
            self.db.close()

    def _learn(self, now, mode):
        # Compare like UTC hours and modes. The last seven days carry more weight.
        current = stamp(now)
        key = current[:16], mode
        if self.cache_key == key:
            return
        start = stamp(now - timedelta(days=30))[:10]
        recent = stamp(now - timedelta(days=7))
        # Seek only the matching UTC hour each day through the station/time
        # indexes. Reception times stop at minutes, other rows include seconds.
        first_day = datetime.fromisoformat(start).date()
        last_day = datetime.fromisoformat(current).date()
        count_days = (last_day - first_day).days + 1
        bounds = []
        for offset in range(count_days):
            hour = (first_day + timedelta(days=offset)).isoformat() + current[10:13]
            bounds.extend((hour, min(current, hour + ":59:59")))
        hours = "WITH hours(lo,hi) AS (VALUES " + ",".join(["(?,?)"] * count_days) + ") "
        where = " WHERE station=? AND mode=? AND utc BETWEEN lo AND hi GROUP BY band"
        contacts = dict(self.db.execute(
            hours + "SELECT band,sum(CASE WHEN utc>=? THEN 1.0 ELSE 0.35 END) FROM hours CROSS JOIN contacts" + where,
            (*bounds, recent, self.station, mode)))
        # Compare activity per listening minute, including silent minutes.
        # Weighted sums avoid giving an isolated burst the weight of an entire hour.
        samples = self.db.execute(
            hours + "SELECT band,sum(CASE WHEN utc>=? THEN 1.0 ELSE 0.35 END),"
            "sum(heard * CASE WHEN utc>=? THEN 1.0 ELSE 0.35 END),count(*),sum(heard) FROM hours CROSS JOIN reception" + where,
            (*bounds, recent, recent, self.station, mode))
        minutes, heard, self.observations = {}, {}, {}
        for band, duration, stations, count, total in samples:
            minutes[band] = duration
            heard[band] = stations / (duration + 3)
            self.observations[band] = (count, round(total / count, 1))
        replies = self.db.execute(
            hours + "SELECT band,sum(CASE WHEN utc>=? THEN 1.0 ELSE 0.35 END),"
            "sum(success * CASE WHEN utc>=? THEN 1.0 ELSE 0.35 END) FROM hours CROSS JOIN replies" + where,
            (*bounds, recent, recent, self.station, mode))
        # Shrink small samples towards a neutral 1 in 4. A single win cannot dominate.
        rates = {b: (wins - 0.25 * tries) / (tries + 4) for b, tries, wins in replies}
        self.weights = {
            b: (min(4, 8 * contacts.get(b, 0) / (16 + minutes.get(b, 0)))
                + min(heard.get(b, 0), 20) / 5 + 16 * rates.get(b, 0))
            for b in contacts.keys() | heard.keys() | rates.keys()
        }
        self.cache_key = key

    def visit(self, band, allowed):
        if not allowed or band not in allowed:
            return
        self.visited.intersection_update(allowed)
        if band in self.visited and band != self.last_band:
            self.visited.clear()
        self.visited.add(band)
        self.last_band = band

    def choose(self, ordered, current, now, mode, recent, preferred=()):
        """Stable tie break follows the scan order. Every band gets a turn."""
        try:
            self._learn(now, mode)
        except sqlite3.Error:
            return None
        remaining = [band for band in ordered if band != current and band not in self.visited]
        candidates = remaining or [band for band in ordered if band != current]
        if not candidates:
            return None
        candidates = [b for b in candidates if b in preferred] or candidates
        scores = {band: self.weights.get(band, 0) + min(10, recent.get(band, 0)) for band in candidates}
        return max(candidates, key=scores.get) if self.weights or recent or self.visited else None

    def report(self, now, days):
        if days:
            where = " WHERE station=? AND utc>=? AND utc<=?"
            params = (self.station, stamp(now - timedelta(days=days - 1))[:10], stamp(now))
        else:
            where = " WHERE station=? AND session=?"
            params = (self.station, self.session)
        bands, countries, hours, dates = Counter(), Counter(), Counter(), Counter()
        openings, attempts, completed = Counter(), Counter(), Counter()
        longest, band_dx = (0, ""), Counter()
        unique, modes = set(), Counter()
        mode_calls = defaultdict(set)
        for utc, call, band, country, km, mode in self.db.execute(
                "SELECT utc,call,band,country,km,mode FROM contacts" + where, params):
            unique.add(call)
            mode_calls[mode].add(call)
            modes[mode] += 1
            bands[band] += 1
            countries[country] += 1
            dates[utc[:10]] += 1
            hours[utc[11:13]] += 1
            openings[utc[:13], band] += 1
            if km is not None:
                longest = max(longest, (km, call))
                band_dx[band] = max(band_dx[band], km)
        mode_attempts, mode_wins = Counter(), Counter()
        hourly_attempts, hourly_wins = Counter(), Counter()
        lost = Counter()
        for band, mode, hour, count, wins, abandoned in self.db.execute(
                "SELECT band,mode,substr(utc,12,2),count(*),sum(success),sum(abandoned) FROM replies"
                + where + " GROUP BY band,mode,substr(utc,12,2)", params):
            attempts[band] += count
            completed[band] += wins
            lost[band] += abandoned or 0
            mode_attempts[mode] += count
            mode_wins[mode] += wins
            hourly_attempts[hour] += count
            hourly_wins[hour] += wins
        by_mode = [(m, modes[m], len(mode_calls[m]), mode_attempts[m], mode_wins[m])
                   for m in sorted(modes.keys() | mode_attempts.keys())]
        efficiency = [(h, hours[h], hourly_attempts[h], hourly_wins[h])
                      for h in sorted(hours.keys() | hourly_attempts.keys())]
        by_band = [(b, bands[b], attempts[b], completed[b], band_dx[b])
                   for b in sorted(bands.keys() | attempts.keys(), key=lambda b: (-bands[b], b))]
        cq = {band: (n, answered) for band, n, answered in self.db.execute(
            "SELECT band,count(*),sum(answered) FROM cq_calls" + where + " GROUP BY band", params)}
        yields = [(b, *cq.get(b, (0, 0)), completed[b], lost.get(b, 0)) for b in sorted(cq.keys() | attempts.keys())]
        return Report(sum(bands.values()), sum(attempts.values()), sum(completed.values()), longest, by_band,
                      countries.most_common(), sorted(hours.items()),
                      [(dt, b, count) for (dt, b), count in openings.most_common(12)],
                      sorted(dates.items(), reverse=True), len(unique), by_mode, efficiency, yields)
