"""Replay recorded FT8 windows using the decision engine alone, with no control adapter."""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from threading import get_ident

from .config import AppConfig
from .engine.decision import DecisionEngine
from .engine.models import DecodeEvent, EngineEventKind, OriginalDecode
from .engine.parser import parse_ft8_message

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


def _read(path: Path, end=None):
    until = (end + timedelta(seconds=29)).strftime("%y%m%d_%H%M%S").encode() if end else None
    for line in _backwards(path):
        if until and line[:13] > until:
            continue
        if len(line) > 256:
            continue
        fields = line.decode("ascii", "replace").split(maxsplit=7)
        if len(fields) != 8 or fields[2] not in ("Rx", "Tx") or fields[3] != "FT8":
            continue
        if len(fields[0]) != 13:
            continue
        try:
            utc = datetime.strptime(fields[0], "%y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
            hz = round(float(fields[1]) * 1e6)
            snr, dt, df = int(fields[4]), float(fields[5]), int(fields[6])
        except (ValueError, OverflowError):
            continue
        if not (0 < hz <= 100_000_000_000 and -99 <= snr <= 99 and isfinite(dt) and 0 <= df <= 10000):
            continue
        yield utc, hz, fields[2], snr, dt, df, fields[7].strip()


def simulate(path: Path, local: str, direct_only=False, end=None) -> list[Window]:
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
        config = AppConfig(local_callsign=local.strip().upper())
        rows = []
        for utc, hz in sorted(rx)[-120:]:
            # Treat each slot independently as an idle station. No fabricated prior QSO state.
            events = []
            engine = DecisionEngine(config, event_sink=events.append)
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
    finally:
        logger.removeFilter(live)
