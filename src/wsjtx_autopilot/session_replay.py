"""Replay recorded FT8 windows using the decision engine alone, with no control adapter."""
from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from contextlib import closing, nullcontext
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from threading import get_ident

from .config import AppConfig
from .engine.cq import CqEligibility
from .engine.decision import DecisionEngine
from .engine.dxcc import CtyDatResolver, FallbackDxccResolver, PrefixDxccResolver
from .engine.models import DecodeEvent, EngineEventKind, OriginalDecode, StationProfile, WorkedCheck
from .engine.parser import parse_ft8_message
from .engine.scoring import CandidateScorer, ScoringPreferences
from .worked.bands import BandResolver
from .worked.store import normalize_callsign

BLOCK = 128 * 1024


@dataclass(frozen=True)
class Window:
    utc: datetime
    frequency: int
    heard: int
    selected: str
    audio: int | None
    refusals: tuple[tuple[str, str], ...]
    recorded_tx: str


def _backwards(path):
    # Read complete lines across block boundaries, including a final line without a newline.
    with path.open("rb") as stream:
        pos = stream.seek(0, 2)
        carry = b""
        while pos:
            length = min(pos, BLOCK)
            pos -= length
            stream.seek(pos)
            lines = (stream.read(length) + carry).split(b"\n")
            carry = lines.pop(0)[:257]
            yield from reversed(lines)
        yield carry


def _utc_end(end: datetime | None) -> datetime | None:
    if end is None:
        return None
    return end.astimezone(timezone.utc) if end.tzinfo else end.replace(tzinfo=timezone.utc)


def _read(path: Path, end=None, *, local=None):
    until = (end + timedelta(seconds=29)).strftime("%y%m%d_%H%M%S").encode() if end else None
    needle = local.encode("ascii") if local and local.isascii() else None
    yielded_stamp = None
    previous_stamp = None
    for line in _backwards(path):
        if len(line) > 256:
            continue
        if until and line[:13] > until:
            continue
        # Always yield the first valid line of a slot, even a non-local one:
        # it can anchor or close the 24-hour timeline. For the other lines at
        # that instant, skip full decoding if the station cannot be involved.
        if needle and line[:13] == yielded_stamp and needle not in line.upper():
            continue
        fields = line.decode("ascii", "replace").split(maxsplit=7)
        if len(fields) != 8 or fields[2] not in ("Rx", "Tx") or fields[3] != "FT8":
            continue
        if len(fields[0]) != 13:
            continue
        try:
            # Many decodes share one slot, including across read blocks.
            # Only cache a successfully parsed timestamp, never a whole row.
            if fields[0] != previous_stamp:
                utc = datetime.strptime(fields[0], "%y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
                previous_stamp = fields[0]
            hz = round(float(fields[1]) * 1e6)
            snr, dt, df = int(fields[4]), float(fields[5]), int(fields[6])
        except (ValueError, OverflowError):
            continue
        if not (0 < hz <= 100_000_000_000 and -99 <= snr <= 99 and isfinite(dt) and 0 <= df <= 10000):
            continue
        if needle:
            yielded_stamp = fields[0].encode("ascii")
        yield utc, hz, fields[2], snr, dt, df, fields[7].strip()


@dataclass(frozen=True)
class Exchange:
    utc: datetime
    frequency: int
    direction: str
    audio: int
    text: str
    remote: str
    phase: str
    repeat: int
    attempt: int


def exchanges(path: Path, local: str, end=None) -> list[Exchange]:
    """Chronological evidence only. A 73 in ALL.TXT is not a logbook receipt."""
    local = local.strip().upper()
    if not local:
        return []
    entries, seen = [], set()
    end = _utc_end(end)
    earliest = end - timedelta(hours=24) if end else None
    for utc, hz, side, _, _, df, text in _read(path, end, local=local):
        if end and utc > end:
            continue
        if earliest is None:
            earliest = utc - timedelta(hours=24)
        if utc < earliest:
            break
        if local not in text.upper():
            continue
        parsed = parse_ft8_message(text)
        if not parsed:
            continue
        phase = parsed.kind.name
        if side == "Tx" and parsed.sender == local:
            remote = parsed.addressee or "CQ"
        elif side == "Rx" and (parsed.is_addressed_to(local) or parsed.rr73_addressee == local):
            remote = parsed.sender
            if parsed.rr73_addressee == local:
                phase = "RR73"
        else:
            continue
        key = (utc, hz, side, df, text)
        if key in seen:
            continue
        seen.add(key)
        entries.append((*key, remote, phase))
        if len(entries) >= 240:
            break

    rows = []
    attempt = 0
    tracks = {}
    previous_hz = last_peer = None
    for utc, hz, side, df, text, remote, phase in reversed(entries):
        if hz != previous_hz:
            tracks.clear()
            last_peer = None
        previous_hz = hz
        if side == "Tx" and remote != last_peer:
            # Receiving other callers cannot by itself abandon the active exchange.
            if last_peer:
                tracks.pop(last_peer, None)
            last_peer = remote
        track = tracks.get(remote)
        if (not track or not timedelta(0) <= utc - track[0] <= timedelta(seconds=90)
                or (track[3] and phase in {"DIRECTED", "REPORT", "R_REPORT"})):
            attempt += 1
            track = utc, attempt, {}, False
        _, number, previous, terminal = track
        last, count = previous.get(side, (None, 0))
        count = count + 1 if last == (phase, text) else 0
        previous[side] = (phase, text), count
        tracks[remote] = utc, number, previous, terminal or phase == "SEVENTY_THREE"
        rows.append(Exchange(utc, hz, side, df, text, remote, phase, count, number))
    return rows


@dataclass(frozen=True)
class ReplayProfile:
    # Only selection inputs cross threads. No API credentials, radio, or live database connection.
    config: AppConfig
    preferences: ScoringPreferences
    database: Path
    priorities: tuple[str, ...] = ()
    dx_targets: str | None = None
    dx_order: str = "personal,dxcc,special"
    worked: frozenset[str] | None = None
    confirmed: frozenset[str] | None = None

    @classmethod
    def capture(cls, runtime, scorer, database):
        cfg, engine = runtime.config, runtime.engine
        dx = engine.dx
        targets = sorted(dx.targets) + [p + "*" for p in dx.prefixes] + ["@" + g for g in dx.grids]
        config = AppConfig(local_callsign=cfg.local_callsign, allow_dupes=cfg.allow_dupes,
                           exclude_previously_worked_calls=cfg.exclude_previously_worked_calls,
                           respond_to_cq_dx=cfg.respond_to_cq_dx, cty_dat_path=cfg.cty_dat_path)
        return cls(config, deepcopy(scorer.preferences), Path(database), tuple(engine.session_priorities),
                   ",".join(targets) if dx.running else None, ",".join(dx.order),
                   frozenset(dx.worked) if dx.worked is not None else None,
                   frozenset(dx.confirmed) if dx.confirmed is not None else None)


class ReplaySelection:
    """Apply a frozen scoring policy to each slot and consult only prior QSOs."""

    def __init__(self, profile, db):
        self.profile = profile
        self.db = db
        self.bands = BandResolver()
        self._first_logged: dict[tuple[str, ...], str | None] = {}
        cfg = profile.config
        resolver = FallbackDxccResolver(CtyDatResolver(cfg.cty_dat_path)) if cfg.cty_dat_path else PrefixDxccResolver()
        self.scorer = CandidateScorer(deepcopy(profile.preferences), resolver)
        self.eligibility = CqEligibility(StationProfile(cfg.local_callsign, resolver.resolve(cfg.local_callsign)),
                                         resolver, cfg.respond_to_cq_dx)
        db.execute("PRAGMA query_only=ON")
        db.execute("SELECT logged_at_utc FROM worked_qso LIMIT 0")

    def lookup(self, call, frequency, at):
        band = self.bands.resolve(frequency) if frequency else None
        if not band:
            return WorkedCheck(None, False)
        history = self.profile.config.exclude_previously_worked_calls
        # Cache the first UTC instant, not the verdict. The same call may
        # become a duplicate halfway through the replay. Cache misses too.
        station = normalize_callsign(call)
        key = (station,) if history else (station, at.date().isoformat(), band)
        if key not in self._first_logged:
            query = "SELECT MIN(logged_at_utc) FROM worked_qso WHERE callsign=?"
            if not history:
                query += " AND qso_date_utc=? AND band=?"
            self._first_logged[key] = self.db.execute(query, key).fetchone()[0]
        first = self._first_logged[key]
        duplicate = first is not None and first < at.isoformat()
        return WorkedCheck(band, duplicate, "history" if history and duplicate else "today")

    def engine(self, sink):
        p = self.profile
        engine = DecisionEngine(p.config, self.lookup, self.scorer, sink, self.eligibility)
        engine.session_priorities = list(p.priorities)
        if p.dx_targets is not None:
            engine.dx.configure(True, p.dx_targets, p.dx_order)
            engine.dx.special = self.scorer.preferences.special_calls
            engine.dx.worked, engine.dx.confirmed = p.worked, p.confirmed
        return engine


def simulate(path: Path, local: str, direct_only=False, end=None, profile=None) -> list[Window]:
    end = _utc_end(end)
    # Hide simulated decisions from live station logs, without muting other threads.
    thread = get_ident()
    def live(record):
        return record.thread != thread

    logger = logging.getLogger(DecisionEngine.__module__)
    logger.addFilter(live)
    try:
        rx, tx = defaultdict(list), {}
        for utc, hz, side, snr, dt, df, text in _read(path, end):
            if side == "Tx":
                # AP1 can start slightly late. Do not assign a TX from a different slot or dial.
                if utc.second % 15 <= 3:
                    if len(tx) < 2048:
                        tx[utc - timedelta(seconds=utc.second % 15), hz] = text
            elif (end is None or utc <= end) and len(rx[utc, hz]) < 256:
                if len(rx) > 120:
                    del rx[utc, hz]
                    break
                rx[utc, hz].append((snr, dt, df, text))
        connection = (closing(sqlite3.connect(profile.database.resolve().as_uri() + "?mode=ro", uri=True, timeout=1))
                      if profile else nullcontext())
        with connection as db:
            selection = ReplaySelection(profile, db) if profile else None
            return _decide(rx, tx, local, direct_only, selection)
    finally:
        logger.removeFilter(live)


def _decide(rx, tx, local, direct_only, selection):
    config = AppConfig(local_callsign=local.strip().upper())
    rows = []
    for utc, hz in sorted(rx)[-120:]:
        # Treat each slot independently as an idle station. No fabricated prior QSO state.
        events = []
        engine = selection.engine(events.append) if selection else DecisionEngine(config, event_sink=events.append)
        for snr, dt, df, text in reversed(rx[utc, hz]):
            parsed = parse_ft8_message(text)
            if not parsed:
                continue
            source = OriginalDecode("offline", 2, utc.time(), snr, dt, df, "~", text, False, True, None)
            event = DecodeEvent(parsed, utc, "FT8", snr, hz, 15, f"{df}|{text}", source)
            engine.note_station_working_other(event)
            engine.observe(event, utc)
        action = engine.decide(utc + timedelta(seconds=1), direct_only=direct_only)
        rejected = tuple((e.station, e.reason) for e in events if e.kind == EngineEventKind.CANDIDATE_REFUSED
                         and e.reason not in ("duplicate decode", "exchange not actionable"))
        rows.append(Window(utc, hz, len(rx[utc, hz]), action.station if action else "",
                           action.original_decode.delta_frequency if action and action.original_decode else None,
                           rejected, tx.get((utc + timedelta(seconds=15), hz), "")))
    return rows
