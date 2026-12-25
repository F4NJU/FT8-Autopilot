"""Daily UTC windows for scheduled band rotation. End times are exclusive."""
import re
from datetime import datetime, timezone

_CLOCK = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"


def valid_window(value: object) -> bool:
    return bool(isinstance(value, str) and re.fullmatch(f"{_CLOCK}-{_CLOCK}", value) and value[:5] != value[-5:])


def in_window(value: str, now: datetime) -> bool:
    if not valid_window(value):
        return False
    start, end = value.split("-")
    clock = now.astimezone(timezone.utc).strftime("%H:%M")
    return start <= clock < end if start < end else clock >= start or clock < end
