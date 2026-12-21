"""Station-scoped WSJT-X ADIF reader for history and operator-selected exports."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from wsjtx_autopilot.logbooks import record
from wsjtx_autopilot.wsjtx.models import PacketHeader, QsoLoggedPacket

from .adif import _FIELD
from .bands import BandResolver

_MARK = re.compile(r"<(EOH|EOR)\s*>", re.I)


def _records(text):
    # Respect declared field lengths, including literal tag-like text in comments.
    pos, fields, invalid = 0, {}, False
    while (pos := text.find("<", pos)) >= 0:
        if mark := _MARK.match(text, pos):
            if mark[1].upper() == "EOR":
                yield {} if invalid else fields
            fields, invalid, pos = {}, False, mark.end()
        elif match := _FIELD.match(text, pos):
            key = match[1].upper()
            if key in fields or len(match[2]) > 7:
                invalid = True
            size = int(match[2][:7])
            pos = match.end() + size
            fields[key] = text[match.end():pos].strip()
        else:
            pos += 1


def _time(day, clock):
    if not re.fullmatch(r"\d{8}", day) or not re.fullmatch(r"\d{4}(\d{2})?", clock):
        raise ValueError("Invalid date or time")
    return datetime.strptime(day + clock.ljust(6, "0"), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Contact:
    key: str
    packet: QsoLoggedPacket
    band: str
    adif: str


def parse_contact(f, station):
    if not station or f.get("STATION_CALLSIGN", "").upper() != station:
        raise ValueError("station")
    mode = (f.get("SUBMODE") or f["MODE"]).upper()
    if mode not in ("FT8", "FT4"):
        raise ValueError("mode")
    start = _time(f["QSO_DATE"], f["TIME_ON"])
    end = _time(f.get("QSO_DATE_OFF") or f["QSO_DATE"], f.get("TIME_OFF") or f["TIME_ON"])
    if end < start and not f.get("QSO_DATE_OFF"):
        end += timedelta(days=1)
    hz = round(float(f["FREQ"]) * 1_000_000)
    band = BandResolver().resolve(hz)
    if not band or f.get("BAND", band).lower() != band:
        raise ValueError("band")
    packet = QsoLoggedPacket(
        PacketHeader(3, 5, "WSJT-X"), end, f["CALL"].upper(), f.get("GRIDSQUARE", ""), hz, mode,
        f.get("RST_SENT", ""), f.get("RST_RCVD", ""), f.get("TX_PWR", ""), f.get("COMMENT", ""),
        f.get("NAME", ""), start, f.get("OPERATOR", ""), station, f.get("MY_GRIDSQUARE", ""),
        f.get("STX_STRING", ""), f.get("SRX_STRING", ""), f.get("PROP_MODE", ""),
        f.get("SAT_NAME", ""), f.get("SAT_MODE", ""),
    )
    key, adif = record(packet, station)
    return Contact(key, packet, band, adif)


def read_contacts(path: Path, station: str, since: datetime, until: datetime):
    contacts = {}
    skipped = 0
    earliest = since.strftime("%Y%m%d")
    station = station.strip().upper()
    for fields in _records(path.read_text(encoding="utf-8-sig", errors="replace")):
        try:
            if fields.get("QSO_DATE") and fields["QSO_DATE"] < earliest:
                continue
            item = parse_contact(fields, station)
        except (ValueError, KeyError, OverflowError):
            skipped += 1
            continue
        if since <= item.packet.time_on <= until:
            contacts.setdefault(item.key, item)
    return sorted(contacts.values(), key=lambda c: c.packet.time_on, reverse=True), skipped
