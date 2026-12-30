"""Station-scoped WSJT-X ADIF reader for history and operator-selected exports."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from wsjtx_autopilot.logbooks import contact_key, record
from wsjtx_autopilot.wsjtx.models import PacketHeader, QsoLoggedPacket

from .adif import iter_adif_records
from .bands import BandResolver


def _time(day, clock):
    if not re.fullmatch(r"[0-9]{8}", day) or not re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-9]{2}(?:[0-9]{2})?", clock):
        raise ValueError("Invalid date or time")
    return datetime.fromisoformat(day + "T" + clock + "Z")


@dataclass(frozen=True)
class HistoryContact:
    key: str
    packet: QsoLoggedPacket
    band: str


@dataclass(frozen=True, slots=True)
class Contact(HistoryContact):
    adif: str


def parse_contact(f, station, *, history_only=False):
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
    if history_only:
        return HistoryContact(contact_key(packet, station), packet, band)
    key, adif = record(packet, station)
    return Contact(key, packet, band, adif)


def read_contacts(path: Path, station: str, since: datetime, until: datetime, *, history_only=False):
    contacts = {}
    skipped = 0
    earliest = since.strftime("%Y%m%d")
    station = station.strip().upper()
    for fields in iter_adif_records(path):
        try:
            if fields.get("QSO_DATE") and fields["QSO_DATE"] < earliest:
                continue
            item = parse_contact(fields, station, history_only=history_only)
        except (ValueError, KeyError, OverflowError):
            skipped += 1
            continue
        if since <= item.packet.time_on <= until:
            contacts.setdefault(item.key, item)
    return sorted(contacts.values(), key=lambda c: c.packet.time_on, reverse=True), skipped
