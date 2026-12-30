import logging
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from .bands import BandResolver
from .store import WorkedQsoStore

LOGGER = logging.getLogger(__name__)
_BLOCK = 128 * 1024
_MARK = re.compile(r"<(EOH|EOR)\s*>", re.IGNORECASE)
_FIELD = re.compile(r"<([A-Z0-9_]+):(\d+)(?::[^>]*)?>", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ImportResult:
    records_seen: int
    records_added: int
    records_existing: int


def import_adif(
    path: Path,
    store: WorkedQsoStore,
    bands: BandResolver | None = None,
    source: str = "WSJTX_ADIF",
) -> ImportResult:
    resolver = bands or BandResolver()
    seen = valid = 0

    def rows():
        nonlocal seen, valid
        for fields in iter_adif_records(path):
            if not fields.get("CALL") or not fields.get("QSO_DATE"):
                continue
            seen += 1
            try:
                day, logged_at = _logged_at(fields)
                frequency_hz = round(float(fields["FREQ"]) * 1_000_000) if fields.get("FREQ") else 0
                band = resolver.normalize(fields.get("BAND", ""))
                if fields.get("FREQ"):
                    derived = resolver.resolve(frequency_hz)
                    if not derived or (band and band != derived):
                        raise ValueError("inconsistent frequency")
                    band = derived
                if not band:
                    raise ValueError("unknown band")
            except (ValueError, OverflowError):
                LOGGER.warning("[WORKED] skipped invalid ADIF record number=%d", seen)
                continue
            valid += 1
            mode = fields.get("SUBMODE") or fields.get("MODE", "")
            yield day, fields["CALL"], band, mode, frequency_hz, logged_at, source

    added = store.record_many(rows())
    existing = valid - added
    LOGGER.info(
        "[ADIF] source=%s path=%s imported=%d existing=%d records=%d",
        source,
        path,
        added,
        existing,
        seen,
    )
    return ImportResult(seen, added, existing)


def detect_wsjtx_log(local_app_data: Path | None = None) -> tuple[Path | None, list[Path]]:
    """Return an unambiguous Windows WSJT-X log path and all candidates."""
    root = local_app_data
    if root is None:
        value = os.environ.get("LOCALAPPDATA")
        root = Path(value) if value else None
    if root is None or not root.is_dir():
        return None, []
    candidates = sorted(
        {path for directory in root.glob("WSJT-X*") if directory.is_dir() for path in [directory / "wsjtx_log.adi"] if path.is_file()}
    )
    return (candidates[0] if len(candidates) == 1 else None), candidates


def iter_adif_records(path: Path):
    """Only complete records. Text inside a declared field may itself contain tags."""
    fields, invalid, carry = {}, False, ""
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        while chunk := stream.read(_BLOCK):
            text, carry, pos = carry + chunk, "", 0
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
                    value = text[match.end():pos]
                    if pos > len(text):
                        # Finish this field before scanning the next block for tags.
                        value += stream.read(pos - len(text))
                    fields[key] = value.strip()
                elif text.find(">", pos) == -1:
                    # A split tag starts at the last '<'. Bound malformed input.
                    carry = text[text.rfind("<"):]
                    if len(carry) > 8192:
                        carry, invalid = "", True
                    break
                else:
                    pos += 1


def _day(value: str) -> date:
    if not re.fullmatch(r"[0-9]{8}", value):
        raise ValueError("invalid ADIF date")
    return date.fromisoformat(value)


def _clock(value: str) -> time:
    # ISO accepts 24:00 in newer Python versions. ADIF hours stop at 23.
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-9]{2}(?:[0-9]{2}(?:\.[0-9]+)?)?", value):
        raise ValueError("invalid ADIF time")
    return time.fromisoformat(value)


def _logged_at(fields: dict[str, str]) -> tuple[date, datetime | None]:
    """Use the end of the QSO like QSOLogged, retaining older date-only logs."""
    day = _day(fields["QSO_DATE"])
    start = _clock(fields["TIME_ON"]) if fields.get("TIME_ON") else None
    if not fields.get("TIME_OFF"):
        return day, datetime.combine(day, start, timezone.utc) if start else None
    end = _clock(fields["TIME_OFF"])
    if fields.get("QSO_DATE_OFF"):
        last = _day(fields["QSO_DATE_OFF"])
        if last < day or (last == day and start and end < start):
            raise ValueError("end before start")
        day = last
    elif start and end < start:
        day += timedelta(days=1)
    return day, datetime.combine(day, end, timezone.utc)
