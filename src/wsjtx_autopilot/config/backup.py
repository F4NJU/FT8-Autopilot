"""Private, authenticated settings archives for this Windows account. No plaintext temporary file."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, fields
from pathlib import Path
from tempfile import NamedTemporaryFile

from .settings import CQ_TIMING_FIELDS, ActivityPolicy, DirectCallPolicy, UserSettings

_HEADER = b"FT8-AutoPilot/settings/v1\n"
_LIMIT = 8 * 1024 * 1024


def _protect(data: bytes) -> bytes:
    import win32crypt

    return win32crypt.CryptProtectData(data, "FT8 AutoPilot settings", _HEADER, None, None, 1)


def _unprotect(data: bytes) -> bytes:
    import win32crypt

    return win32crypt.CryptUnprotectData(data, _HEADER, None, None, 1)[1]


def _payload(settings: UserSettings, language: str) -> bytes:
    saved = deepcopy(settings)
    saved.normalize()
    if language not in {"fr", "en"}:
        raise ValueError("language")
    return json.dumps({"language": language, "settings": asdict(saved)}, default=sorted,
                      sort_keys=True, allow_nan=False).encode("utf-8")


def write_backup(path: Path, settings: UserSettings, language: str) -> None:
    data = _HEADER + _protect(_payload(settings, language))
    if len(data) > _LIMIT:
        raise ValueError("backup too large")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_bytes(data)
        read_backup(staged)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def read_backup(path: Path) -> tuple[UserSettings, str]:
    with path.open("rb") as stream:
        data = stream.read(_LIMIT + 1)
    if len(data) > _LIMIT or not data.startswith(_HEADER):
        raise ValueError("invalid backup")
    raw = _unprotect(data[len(_HEADER):])
    payload = json.loads(raw)
    values = payload["settings"]
    expected = {field.name for field in fields(UserSettings)}
    # v1.0.16 has the same authenticated envelope, without DX preferences.
    missing = expected - set(values)
    added = {"selection_strategy", "minimum_distance_km", "do_not_call", "ignore_incoming", "cq_mode", "cq_free_audio"}
    timing = {*CQ_TIMING_FIELDS, "max_call_repeats", "max_exchange_repeats"}
    legacy = missing - timing if timing <= missing else missing
    if added <= legacy:
        legacy = legacy - added
    if set(values) - expected or legacy not in (
        set(), {"rotation_windows"}, {"dx_targets", "dx_order"}, {"dx_targets", "dx_order", "rotation_windows"}
    ):
        raise ValueError("incompatible preferences")
    for key in ("preferred_continents", "preferred_dxcc", "blacklist", "do_not_call", "ignore_incoming"):
        if key in values:
            values[key] = set(values[key])
    values["direct_call_policy"] = DirectCallPolicy(values["direct_call_policy"])
    for key in ("pota_policy", "sota_policy", "qrp_policy"):
        values[key] = ActivityPolicy(values[key])
    settings = UserSettings(**values)
    settings.normalize()
    language = payload["language"]
    canonical = _payload(settings, language)
    if missing:
        previous = json.loads(canonical)
        for key in missing:
            del previous["settings"][key]
        canonical = json.dumps(previous, sort_keys=True, allow_nan=False).encode("utf-8")
    if canonical != raw:
        raise ValueError("inconsistent preferences")
    return settings, language
