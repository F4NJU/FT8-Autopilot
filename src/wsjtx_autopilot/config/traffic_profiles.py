"""Local operating profiles. Never copy station, logbook or credential fields."""
from __future__ import annotations

import json
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import normalize

from .settings import CQ_TIMING_FIELDS, ActivityPolicy, DirectCallPolicy, SettingsStore, UserSettings

# Deliberately opt in. New station settings must never enter a profile by default.
TRAFFIC_FIELDS = (
    "max_call_repeats", "max_exchange_repeats", "max_no_progress_periods", "max_final_retries",
    "stalled_qso_cooldown_seconds", "remote_busy_cooldown_seconds", "max_remote_cq_during_attempt",
    "remote_returned_to_cq_cooldown_seconds", "pending_direct_ttl_seconds",
    "selection_strategy", "minimum_distance_km", "minimum_snr", "favor_strong_signals",
    "preferred_continents", "preferred_dxcc", "direct_call_policy", "allow_direct_call_dupes",
    "allow_dupes", "exclude_previously_worked_calls", "pota_policy", "sota_policy", "qrp_policy",
    "prioritize_special_calls_in_reply", "prioritize_favorable_path_in_reply", "rare_stations_only",
    "respond_to_cq_dx", "wavelog_unconfirmed_dxcc_only", "pskreporter_mqtt_enabled",
    "ignore_minutes", "dx_targets", "dx_order",
    "cq_mode", "cq_free_audio", *CQ_TIMING_FIELDS,
    "automatic_band_hopping_enabled", "allowed_auto_hop_bands", "auto_hop_band_frequencies",
    "minimum_band_dwell_minutes", "maximum_band_dwell_minutes", "forced_band_hopping_enabled",
    "forced_band_hop_bands", "rotation_windows", "forced_band_hop_interval_minutes",
    "forced_band_hop_settle_seconds", "adaptive_operation_enabled", "adaptive_parity_enabled",
    "adaptive_opportunity_quiet_minutes",
    "propagation_band_filter_enabled", "propagation_min_decodes_to_keep",
)


@dataclass(frozen=True)
class Preset:
    title: str
    description: str
    calls: int
    stages: int
    strategy: str

    def apply(self, current: UserSettings) -> UserSettings:
        return replace(deepcopy(current), max_call_repeats=self.calls - 1, max_exchange_repeats=self.stages - 1,
                       selection_strategy=self.strategy)


PRESETS = (
    Preset("Équilibré", "Classe les stations selon tes priorités et le signal.", 3, 4, "score"),
    Preset("Appels rapides", "Privilégie les signaux forts et passe plus vite à la suite.", 2, 3, "signal"),
    Preset("DX patient", "Privilégie les stations lointaines et laisse plus de temps aux réponses.", 5, 6, "distance"),
)


def snapshot(settings: UserSettings) -> dict:
    """Return a detached, JSON-compatible subset of the applied preferences."""
    return json.loads(json.dumps({key: getattr(settings, key) for key in TRAFFIC_FIELDS},
                                 default=sorted, allow_nan=False))


def restore(current: UserSettings, data: dict) -> UserSettings:
    if not isinstance(data, dict) or set(data) != set(TRAFFIC_FIELDS):
        raise ValueError("Invalid traffic fields")
    values = deepcopy(data)
    for key in ("preferred_continents", "preferred_dxcc"):
        values[key] = set(values[key])
    values["direct_call_policy"] = DirectCallPolicy(values["direct_call_policy"])
    for key in ("pota_policy", "sota_policy", "qrp_policy"):
        values[key] = ActivityPolicy(values[key])
    defaults = UserSettings()
    for key, value in values.items():
        default = getattr(defaults, key)
        if key == "minimum_snr":
            valid = value is None or type(value) is int
        elif type(default) is float:
            valid = type(value) in (float, int)
        else:
            valid = type(value) is type(default)
        if not valid:
            raise ValueError("Invalid traffic field type")
    check = replace(defaults, **deepcopy(values))
    check.normalize()
    if snapshot(check) != data:
        raise ValueError("Inconsistent traffic settings")
    return replace(deepcopy(current), **values)


@contextmanager
def _staged(path: Path, raw: bytes):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_bytes(raw)
        yield staged
    finally:
        staged.unlink(missing_ok=True)


def profile_name(text: str) -> str:
    name = normalize("NFC", text.strip())
    if not name or len(name) > 48 or not name.isprintable():
        raise ValueError("Invalid profile name")
    return name


class TrafficProfiles:
    """One local file next to settings.json. Names are labels, never paths."""

    def __init__(self, settings_path: Path):
        self.path = settings_path.with_name("traffic-profiles.json")
        self.named: dict[str, dict] = {}
        self.previous: dict | None = None
        self._source = self._read()
        if self._source is None:
            return
        try:
            payload = json.loads(self._source)
            if (set(payload) != {"version", "profiles", "previous"}
                    or type(payload["version"]) is not int or payload["version"] != 1):
                raise ValueError("Unknown format")
            for name, data in payload["profiles"].items():
                name = self._unique(name)
                restore(UserSettings(), data)
                self.named[name] = data
            self.previous = payload["previous"]
            if self.previous is not None:
                restore(UserSettings(), self.previous)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, FileExistsError) as exc:
            raise ValueError("Invalid profile library") from exc

    def _read(self):
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    def _unique(self, text: str, exclude: str | None = None) -> str:
        name = profile_name(text)
        if any(other != exclude and other.casefold() == name.casefold() for other in self.named):
            raise FileExistsError("Profile name taken")
        return name

    def _write(self, profiles: dict, previous: dict | None) -> None:
        raw = json.dumps({"version": 1, "profiles": profiles, "previous": previous},
                         ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _staged(self.path, raw) as staged:
            if self._read() != self._source:
                raise OSError("Profile library changed")
            staged.replace(self.path)
        self._source, self.named, self.previous = raw, profiles, previous

    def save(self, text: str, current: UserSettings, *, overwrite: bool = False) -> str:
        name = self._unique(text, text if overwrite else None)
        data = snapshot(current)
        restore(UserSettings(), data)
        self._write({**self.named, name: data}, self.previous)
        return name

    def rename(self, old: str, text: str) -> str:
        name = self._unique(text, old)
        updated = self.named.copy()
        updated[name] = updated.pop(old)
        self._write(updated, self.previous)
        return name

    def delete(self, name: str) -> None:
        updated = self.named.copy()
        del updated[name]
        self._write(updated, self.previous)

    def before_switch(self, current: UserSettings, save_as: str | None) -> None:
        prior = snapshot(current)
        restore(UserSettings(), prior)
        updated = self.named.copy()
        if save_as is not None:
            updated[self._unique(save_as)] = deepcopy(prior)
        self._write(updated, prior)

    def activate(self, store: SettingsStore, current: UserSettings, target: UserSettings, save_as: str | None):
        """Patch only changed traffic keys. Preserve encrypted values and newer station fields verbatim."""
        raw = store.path.read_bytes()
        payload = json.loads(raw)
        prior = snapshot(current)
        if not isinstance(payload, dict) or snapshot(store.load()) != prior:
            raise ValueError("Active settings changed")
        requested = snapshot(target)
        result = restore(current, requested)
        payload.update({key: value for key, value in requested.items() if value != prior[key]})
        updated = json.dumps(payload, indent=2, sort_keys=True, allow_nan=False).encode("utf-8")
        with _staged(store.path, updated) as staged:
            named, previous = self.named, self.previous
            self.before_switch(current, save_as)
            try:
                if store.path.read_bytes() != raw:
                    raise OSError("Active settings changed")
                staged.replace(store.path)
            except OSError:
                # A locked settings file must not consume the one-click return point.
                self._write(named, previous)
                raise
        return result
