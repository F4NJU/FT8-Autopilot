"""Local operating history. Keep radio decisions independent of report I/O."""
from __future__ import annotations

import logging
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta, timezone

from .engine.location import distance_and_bearing, grid_to_location
from .logbooks import record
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
            CREATE TABLE IF NOT EXISTS replies(
                station TEXT, session TEXT, utc TEXT, band TEXT, mode TEXT, call TEXT, success INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS reply_time ON replies(station,utc);
            CREATE TABLE IF NOT EXISTS reception(
                station TEXT, session TEXT, utc TEXT, band TEXT, mode TEXT, heard INTEGER,
                PRIMARY KEY(station,session,utc,band,mode));
        """)
        self.last_reply = None
        self.minutes = defaultdict(set)
        self.flush_at = None
        self.cache_key = None
        self.weights = {}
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
        contacts, _ = read_contacts(path, self.station, now - timedelta(days=90), now)
        self.cache_key = None
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?,?,?,?,?,?)",
                                (self._row(c.key, c.packet, c.band, "") for c in contacts))

    def logged(self, packet):
        if packet.mode.upper() not in ("FT8", "FT4"):
            return
        try:
            key, _ = record(packet, self.station)
        except ValueError:
            return
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?,?,?,?,?,?)",
                            self._row(key, packet, BandResolver().resolve(packet.tx_frequency), self.session))

    def sent(self, call, frequency, mode, now):
        band = BandResolver().resolve(frequency) if frequency else None
        if not band:
            return
        with self.db:
            row = self.db.execute("INSERT INTO replies(station,session,utc,band,mode,call) VALUES(?,?,?,?,?,?)",
                                  (self.station, self.session, stamp(now), band, mode, call.upper()))
            self.last_reply = (row.lastrowid, call.upper(), now)

    def disconnected(self):
        self.last_reply = None

    def completed(self, call, now):
        if (self.last_reply and self.last_reply[1] == call.upper() and now is not None
                and timedelta(0) <= now - self.last_reply[2] <= timedelta(minutes=15)):
            with self.db:
                self.db.execute("UPDATE replies SET success=1 WHERE rowid=? AND session=?",
                                (self.last_reply[0], self.session))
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
            self.flush()
        finally:
            self.db.close()

    def _learn(self, now, mode):
        # Only prior UTC days are used as history. Live activity is applied separately.
        date = stamp(now)[:10]
        hour = stamp(now)[11:13]
        key = date, hour, mode
        if self.cache_key == key:
            return
        params = (self.station, stamp(now - timedelta(days=30))[:10], date, hour, mode)
        where = " WHERE station=? AND utc>=? AND utc<? AND substr(utc,12,2)=? AND mode=? GROUP BY band"
        contacts = dict(self.db.execute("SELECT band,count(*) FROM contacts" + where, params))
        heard = dict(self.db.execute("SELECT band,avg(heard) FROM reception" + where, params))
        replies = self.db.execute("SELECT band,count(*),sum(success) FROM replies" + where, params)
        rates = {b: completed / (attempts + 3) for b, attempts, completed in replies}
        self.weights = {b: min(contacts.get(b, 0), 12) + min(heard.get(b, 0), 20) / 4 + 8 * rates.get(b, 0)
                        for b in contacts.keys() | heard.keys() | rates.keys()}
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
        for utc, call, band, country, km in self.db.execute(
                "SELECT utc,call,band,country,km FROM contacts" + where, params):
            bands[band] += 1
            countries[country] += 1
            dates[utc[:10]] += 1
            hours[utc[11:13]] += 1
            openings[utc[:13], band] += 1
            if km is not None:
                longest = max(longest, (km, call))
                band_dx[band] = max(band_dx[band], km)
        for band, count, wins in self.db.execute(
                "SELECT band,count(*),sum(success) FROM replies" + where + " GROUP BY band", params):
            attempts[band], completed[band] = count, wins
        by_band = [(b, bands[b], attempts[b], completed[b], band_dx[b])
                   for b in sorted(bands.keys() | attempts.keys(), key=lambda b: (-bands[b], b))]
        return Report(sum(bands.values()), sum(attempts.values()), sum(completed.values()), longest, by_band,
                      countries.most_common(), sorted(hours.items()),
                      [(dt, b, count) for (dt, b), count in openings.most_common(12)],
                      sorted(dates.items(), reverse=True))
