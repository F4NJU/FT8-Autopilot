import base64
import json
import sys
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from .paths import AppPaths

if TYPE_CHECKING:
    from . import AppConfig


CQ_TIMING_FIELDS = ("cq_series_limit", "cq_pause_seconds", "cq_interval_seconds", "cq_listen_seconds")
FTX1_POWER_WATTS = range(5, 101)
_FTX1_POWER_KEYS = {f"att_{watts}w": watts for watts in FTX1_POWER_WATTS}


def ftx1_power_levels(profile: dict[str, int]) -> dict[int, int]:
    """Only accept canonical wattage keys and integer AP1 slider positions."""
    return {
        _FTX1_POWER_KEYS[key]: value
        for key, value in profile.items()
        if key in _FTX1_POWER_KEYS and type(value) is int and 0 <= value <= 450
    }


class DirectCallPolicy(StrEnum):
    ALWAYS_PRIORITY = "always_priority"
    NORMAL = "normal"
    IGNORE = "ignore"


class ActivityPolicy(StrEnum):
    NORMAL = "normal"
    PRIORITY = "priority"
    IGNORE = "ignore"


@dataclass(slots=True)
class UserSettings:
    local_callsign: str = "F4NJU"
    bind_address: str = "127.0.0.1"
    udp_port: int = 2237
    preferred_continents: set[str] = field(default_factory=set)
    preferred_dxcc: set[str] = field(default_factory=set)
    direct_call_policy: DirectCallPolicy = DirectCallPolicy.ALWAYS_PRIORITY
    allow_direct_call_dupes: bool = False
    allow_dupes: bool = False
    exclude_previously_worked_calls: bool = False
    minimum_snr: int | None = None
    favor_strong_signals: bool = True
    direct_call_bonus: int = 10_000
    preferred_dxcc_bonus: int = 1_000
    preferred_continent_bonus: int = 500
    signal_bonus_max: int = 50
    pota_policy: ActivityPolicy = ActivityPolicy.NORMAL
    sota_policy: ActivityPolicy = ActivityPolicy.NORMAL
    qrp_policy: ActivityPolicy = ActivityPolicy.NORMAL
    activity_priority_bonus: int = 750
    prioritize_special_calls_in_reply: bool = False
    prioritize_favorable_path_in_reply: bool = False
    rare_stations_only: bool = False
    respond_to_cq_dx: bool = False
    selection_strategy: str = "score"
    minimum_distance_km: int = 0
    do_not_call: set[str] = field(default_factory=set)
    ignore_incoming: set[str] = field(default_factory=set)
    cq_mode: str = "off"
    cq_free_audio: bool = False
    cq_series_limit: int = 3
    cq_pause_seconds: int = 30
    cq_interval_seconds: int = 30
    cq_listen_seconds: int = 60
    max_call_repeats: int = -1
    max_exchange_repeats: int = -1
    blacklist: set[str] = field(default_factory=set)
    ignore_minutes: int = 10
    cty_dat_path: str | None = None
    wsjtx_log_path: str | None = None
    launch_wsjtx_with_autopilot: bool = False
    wsjtx_executable_path: str = ""
    sync_adif_on_startup: bool = True
    worked_store_path: str | None = None
    direct_reply_patched: bool = False
    activity_debug: bool = False
    max_no_progress_periods: int = 10
    stalled_qso_cooldown_seconds: float = 300.0
    remote_busy_cooldown_seconds: float = 180.0
    max_remote_cq_during_attempt: int = 2
    remote_returned_to_cq_cooldown_seconds: float = 90.0
    finalization_hold_periods: int = 1
    final_tx_timeout_periods: int = 2
    max_final_retries: int = 3
    adaptive_operation_enabled: bool = True
    stagnation_attempt_window: int = 8
    stagnation_min_failed_attempts: int = 6
    stagnation_max_unique_calls: int = 3
    adaptive_parity_enabled: bool = True
    parity_trial_failed_attempts: int = 6
    adaptive_opportunity_quiet_minutes: float = 3.0
    pskreporter_mqtt_enabled: bool = False
    pskreporter_mqtt_spot_max_age_seconds: float = 180.0
    automatic_band_hopping_enabled: bool = False
    allowed_auto_hop_bands: list[str] = field(default_factory=list)
    auto_hop_band_frequencies: dict[str, dict[str, int]] = field(default_factory=dict)
    minimum_band_dwell_minutes: float = 5.0
    maximum_band_dwell_minutes: float = 30.0
    dial_change_confirmation_timeout_seconds: float = 5.0
    forced_band_hopping_enabled: bool = False
    forced_band_hop_bands: list[str] = field(default_factory=list)
    rotation_windows: dict[str, str] = field(default_factory=dict)
    forced_band_hop_interval_minutes: float = 30.0
    forced_band_hop_settle_seconds: float = 30.0
    pending_direct_ttl_seconds: float = 30.0
    ftx1_cat2_enabled: bool = False
    ftx1_cat2_confirmed_ftx1: bool = False
    ftx1_cat2_port: str = ""
    ftx1_cat2_baudrate: int = 38_400
    ftx1_cat2_timeout_seconds: float = 0.25
    ftx1_hamlib_enabled: bool = True
    hamlib_rig_model: int = 1051
    ftx1_tuner_path: str = "auto"
    ftx1_hamlib_rigctld_path: str = ""
    ftx1_hamlib_tcp_port: int = 4533
    ftx1_meter_poll_seconds: float = 0.5
    ftx1_alc_control_enabled: bool = True
    ftx1_alc_minimum: float = 0.23
    ftx1_alc_maximum: float = 0.30
    ftx1_alc_attenuation_step: int = 3
    ftx1_swr_protection_enabled: bool = True
    ftx1_swr_limit: float = 2.0
    ftx1_swr_trip_samples: int = 2
    atu100_tune_on_band_change: bool = False
    ftx1_auto_apply_band_profiles: bool = False
    ftx1_band_profiles: dict[str, dict[str, int]] = field(default_factory=dict)
    learn_band_activity: bool = True
    propagation_band_filter_enabled: bool = True
    propagation_min_decodes_to_keep: int = 2
    discord_presence_enabled: bool = True
    discord_application_id: str = "1561768680193400902"
    special_calls_api_key: str = ""
    special_calls_refresh_minutes: int = 15
    special_calls_lookback_minutes: int = 1440
    wavelog_api_url: str = ""
    wavelog_api_token: str = field(default="", repr=False)
    autolog_wave: bool = False
    autolog_wave_profile: int = 0
    autolog_qrz: bool = False
    autolog_qrz_api_key: str = field(default="", repr=False)
    autolog_lotw: bool = False
    autolog_location: str = ""
    autolog_tqsl_path: str = ""
    autolog_udp: bool = False
    autolog_udp_port: int = 2235
    autolog_adif: bool = False
    autolog_adif_path: str = ""
    wavelog_lotw_refresh_minutes: int = 60
    wavelog_unconfirmed_dxcc_only: bool = False
    dx_targets: str = ""
    dx_order: str = "personal,dxcc,special"
    logging_level: str = "normal"

    def normalize(self) -> None:
        self.local_callsign = self.local_callsign.strip().upper()
        self.preferred_continents = {value.strip().upper() for value in self.preferred_continents if value.strip()}
        self.preferred_dxcc = {value.strip().upper() for value in self.preferred_dxcc if value.strip()}
        self.do_not_call = {v.strip().upper() for v in self.do_not_call if v.strip()}
        self.ignore_incoming = {v.strip().upper() for v in self.ignore_incoming if v.strip()}
        if self.selection_strategy not in ("score", "signal", "distance"):
            self.selection_strategy = "score"
        if type(self.minimum_distance_km) is not int or not 0 <= self.minimum_distance_km <= 20016:
            self.minimum_distance_km = 0
        if self.cq_mode not in ("off", "cq", "alternate", "mix"):
            self.cq_mode = "off"
        self.cq_free_audio = self.cq_free_audio is True
        self.cq_series_limit = min(20, max(1, int(self.cq_series_limit)))
        for key in ("cq_pause_seconds", "cq_interval_seconds"):
            seconds = int(getattr(self, key))
            setattr(self, key, min(600, max(30, (seconds + 29) // 30 * 30)))
        if self.cq_listen_seconds not in (30, 60, 90, 120):
            self.cq_listen_seconds = 60
        self.max_call_repeats = min(20, max(-1, int(self.max_call_repeats)))
        self.max_exchange_repeats = min(20, max(-1, int(self.max_exchange_repeats)))
        self.blacklist = {value.strip().upper() for value in self.blacklist if value.strip()}
        self.discord_application_id = "".join(character for character in str(self.discord_application_id) if character.isdigit())
        if not self.discord_application_id:
            self.discord_presence_enabled = False
        self.special_calls_api_key = str(self.special_calls_api_key).strip()
        self.launch_wsjtx_with_autopilot = self.launch_wsjtx_with_autopilot is True
        self.wsjtx_executable_path = str(self.wsjtx_executable_path).strip()
        self.prioritize_special_calls_in_reply = self.prioritize_special_calls_in_reply is True
        self.prioritize_favorable_path_in_reply = self.prioritize_favorable_path_in_reply is True
        self.rare_stations_only = self.rare_stations_only is True
        self.special_calls_refresh_minutes = max(5, min(24 * 60, int(self.special_calls_refresh_minutes)))
        self.special_calls_lookback_minutes = max(60, min(2880, int(self.special_calls_lookback_minutes)))
        self.wavelog_api_url = str(self.wavelog_api_url).strip().rstrip("/")
        self.wavelog_api_token = str(self.wavelog_api_token).strip()
        for name in ("autolog_wave", "autolog_qrz", "autolog_lotw", "autolog_udp", "autolog_adif"):
            setattr(self, name, getattr(self, name) is True)
        for name in ("autolog_qrz_api_key", "autolog_location", "autolog_tqsl_path", "autolog_adif_path"):
            value = getattr(self, name)
            setattr(self, name, value.strip() if isinstance(value, str) else "")
        for name in ("autolog_wave_profile", "autolog_udp_port"):
            value = getattr(self, name)
            setattr(self, name, value if type(value) is int and 0 <= value <= 2147483647 else 0)
        self.wavelog_lotw_refresh_minutes = max(5, min(24 * 60, int(self.wavelog_lotw_refresh_minutes)))
        self.dx_targets = self.dx_targets.strip().upper() if isinstance(self.dx_targets, str) else ""
        if not isinstance(self.dx_order, str) or sorted(self.dx_order.split(",")) != ["dxcc", "personal", "special"]:
            self.dx_order = "personal,dxcc,special"
        self.wavelog_unconfirmed_dxcc_only = self.wavelog_unconfirmed_dxcc_only is True
        self.exclude_previously_worked_calls = self.exclude_previously_worked_calls is True
        self.ignore_minutes = max(1, int(self.ignore_minutes))
        self.max_no_progress_periods = max(1, int(self.max_no_progress_periods))
        self.stalled_qso_cooldown_seconds = max(0.0, float(self.stalled_qso_cooldown_seconds))
        self.remote_busy_cooldown_seconds = max(0.0, float(self.remote_busy_cooldown_seconds))
        self.max_remote_cq_during_attempt = max(1, int(self.max_remote_cq_during_attempt))
        self.remote_returned_to_cq_cooldown_seconds = max(
            0.0,
            float(self.remote_returned_to_cq_cooldown_seconds),
        )
        self.finalization_hold_periods = max(1, int(self.finalization_hold_periods))
        self.final_tx_timeout_periods = max(1, int(self.final_tx_timeout_periods))
        self.max_final_retries = max(0, int(self.max_final_retries))
        self.stagnation_attempt_window = max(1, int(self.stagnation_attempt_window))
        self.stagnation_min_failed_attempts = max(1, int(self.stagnation_min_failed_attempts))
        self.stagnation_max_unique_calls = max(1, int(self.stagnation_max_unique_calls))
        self.parity_trial_failed_attempts = max(1, int(self.parity_trial_failed_attempts))
        self.adaptive_opportunity_quiet_minutes = max(1.0, float(self.adaptive_opportunity_quiet_minutes))
        self.pskreporter_mqtt_enabled = self.pskreporter_mqtt_enabled is True
        self.pskreporter_mqtt_spot_max_age_seconds = max(30.0, min(900.0, float(self.pskreporter_mqtt_spot_max_age_seconds)))
        self.allowed_auto_hop_bands = [value.strip().lower() for value in self.allowed_auto_hop_bands if value.strip()]
        self.auto_hop_band_frequencies = {
            str(band).strip().lower(): {
                str(mode).upper(): int(frequency)
                for mode, frequency in values.items()
                if isinstance(frequency, int) and frequency > 0
            }
            for band, values in self.auto_hop_band_frequencies.items()
            if isinstance(values, dict)
        }
        self.minimum_band_dwell_minutes = max(0.0, float(self.minimum_band_dwell_minutes))
        self.maximum_band_dwell_minutes = max(0.0, float(self.maximum_band_dwell_minutes))
        self.dial_change_confirmation_timeout_seconds = max(1.0, float(self.dial_change_confirmation_timeout_seconds))
        self.forced_band_hopping_enabled = self.forced_band_hopping_enabled is True
        self.forced_band_hop_bands = [value.strip().lower() for value in self.forced_band_hop_bands if value.strip()]
        # A corrupt time range must never silently open a band all day.
        if not isinstance(self.rotation_windows, dict):
            self.rotation_windows = dict.fromkeys(self.forced_band_hop_bands, "")
        self.rotation_windows = {
            band: value if isinstance(value, str) else ""
            for band, value in self.rotation_windows.items() if band in self.forced_band_hop_bands
        }
        self.forced_band_hop_interval_minutes = max(0.0, float(self.forced_band_hop_interval_minutes))
        self.forced_band_hop_settle_seconds = max(0.0, float(self.forced_band_hop_settle_seconds))
        self.pending_direct_ttl_seconds = max(1.0, float(self.pending_direct_ttl_seconds))
        self.ftx1_cat2_enabled = self.ftx1_cat2_enabled is True
        self.ftx1_cat2_confirmed_ftx1 = self.ftx1_cat2_confirmed_ftx1 is True
        self.ftx1_cat2_port = self.ftx1_cat2_port.strip()
        self.ftx1_cat2_baudrate = max(1_200, min(115_200, int(self.ftx1_cat2_baudrate)))
        self.ftx1_cat2_timeout_seconds = max(0.05, min(5.0, float(self.ftx1_cat2_timeout_seconds)))
        self.ftx1_hamlib_enabled = self.ftx1_hamlib_enabled is True
        if self.ftx1_tuner_path not in ("auto", "00", "10"):
            self.ftx1_tuner_path = "auto"
        self.hamlib_rig_model = max(1, int(self.hamlib_rig_model))
        self.ftx1_hamlib_rigctld_path = self.ftx1_hamlib_rigctld_path.strip()
        self.ftx1_hamlib_tcp_port = max(1_024, min(65_535, int(self.ftx1_hamlib_tcp_port)))
        self.ftx1_meter_poll_seconds = max(0.2, min(5.0, float(self.ftx1_meter_poll_seconds)))
        self.ftx1_alc_control_enabled = self.ftx1_alc_control_enabled is True
        self.ftx1_alc_minimum = max(0.0, min(1.0, float(self.ftx1_alc_minimum)))
        self.ftx1_alc_maximum = max(self.ftx1_alc_minimum, min(1.0, float(self.ftx1_alc_maximum)))
        if abs(self.ftx1_alc_minimum - 0.02) < 0.001 and abs(self.ftx1_alc_maximum - 0.08) < 0.001:
            self.ftx1_alc_minimum = 0.23
            self.ftx1_alc_maximum = 0.30
        self.ftx1_alc_attenuation_step = max(1, min(50, int(self.ftx1_alc_attenuation_step)))
        self.ftx1_swr_protection_enabled = self.ftx1_swr_protection_enabled is True
        self.ftx1_swr_limit = max(1.1, min(5.0, float(self.ftx1_swr_limit)))
        self.ftx1_swr_trip_samples = max(1, min(10, int(self.ftx1_swr_trip_samples)))
        self.atu100_tune_on_band_change = self.atu100_tune_on_band_change is True
        self.ftx1_auto_apply_band_profiles = self.ftx1_auto_apply_band_profiles is True
        self.learn_band_activity = self.learn_band_activity is True
        self.propagation_band_filter_enabled = self.propagation_band_filter_enabled is True
        self.propagation_min_decodes_to_keep = max(1, min(20, int(self.propagation_min_decodes_to_keep)))
        raw_band_profiles = self.ftx1_band_profiles if isinstance(self.ftx1_band_profiles, dict) else {}
        self.ftx1_band_profiles = {
            str(band).strip().lower(): {
                "tx_audio_attenuation": values["tx_audio_attenuation"],
                **({"validated_attenuation": values["validated_attenuation"]}
                   if type(values.get("validated_attenuation")) is int
                   and 0 <= values["validated_attenuation"] <= 450 else {}),
                **({"protective_attenuation": values["protective_attenuation"]}
                   if type(values.get("protective_attenuation")) is int
                   and type(values.get("validated_attenuation")) is int
                   and 0 <= values["validated_attenuation"] < values["protective_attenuation"] <= 450
                   and values["tx_audio_attenuation"] < values["protective_attenuation"] else {}),
                **{f"att_{watts}w": att for watts, att in ftx1_power_levels(values).items()},
            }
            for band, values in raw_band_profiles.items()
            if str(band).strip().lower() in {"160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m"}
            and isinstance(values, dict)
            and isinstance(values.get("tx_audio_attenuation"), int)
            and not isinstance(values.get("tx_audio_attenuation"), bool)
            and 0 <= values["tx_audio_attenuation"] <= 450
        }
        self.logging_level = "debug" if str(self.logging_level).strip().lower() == "debug" else "normal"

    def to_app_config(self, worked_store_path: Path) -> "AppConfig":
        """Build the runtime configuration from the normalized user settings."""
        from . import AppConfig

        self.normalize()
        return AppConfig(
            local_callsign=self.local_callsign,
            bind_address=self.bind_address,
            udp_port=self.udp_port,
            allow_dupes=self.allow_dupes,
            exclude_previously_worked_calls=self.exclude_previously_worked_calls,
            wsjtx_direct_reply_patched=self.direct_reply_patched,
            worked_store_path=worked_store_path,
            wsjtx_log_path=Path(self.wsjtx_log_path) if self.wsjtx_log_path else None,
            respond_to_cq_dx=self.respond_to_cq_dx,
            max_no_progress_periods=self.max_no_progress_periods,
            stalled_qso_cooldown_seconds=self.stalled_qso_cooldown_seconds,
            remote_busy_cooldown_seconds=self.remote_busy_cooldown_seconds,
            max_remote_cq_during_attempt=self.max_remote_cq_during_attempt,
            remote_returned_to_cq_cooldown_seconds=self.remote_returned_to_cq_cooldown_seconds,
            finalization_hold_periods=self.finalization_hold_periods,
            final_tx_timeout_periods=self.final_tx_timeout_periods,
            max_final_retries=self.max_final_retries,
            adaptive_operation_enabled=self.adaptive_operation_enabled,
            stagnation_attempt_window=self.stagnation_attempt_window,
            stagnation_min_failed_attempts=self.stagnation_min_failed_attempts,
            stagnation_max_unique_calls=self.stagnation_max_unique_calls,
            adaptive_parity_enabled=self.adaptive_parity_enabled,
            parity_trial_failed_attempts=self.parity_trial_failed_attempts,
            adaptive_opportunity_quiet_seconds=self.adaptive_opportunity_quiet_minutes * 60,
            pskreporter_mqtt_enabled=self.pskreporter_mqtt_enabled,
            pskreporter_mqtt_spot_max_age_seconds=self.pskreporter_mqtt_spot_max_age_seconds,
            automatic_band_hopping_enabled=self.automatic_band_hopping_enabled,
            allowed_auto_hop_bands=tuple(self.allowed_auto_hop_bands),
            auto_hop_band_frequencies=deepcopy(self.auto_hop_band_frequencies),
            minimum_band_dwell_minutes=self.minimum_band_dwell_minutes,
            maximum_band_dwell_minutes=self.maximum_band_dwell_minutes,
            dial_change_confirmation_timeout_seconds=self.dial_change_confirmation_timeout_seconds,
            forced_band_hopping_enabled=self.forced_band_hopping_enabled,
            forced_band_hop_bands=tuple(self.forced_band_hop_bands),
            rotation_windows=dict(self.rotation_windows),
            forced_band_hop_interval_minutes=self.forced_band_hop_interval_minutes,
            forced_band_hop_settle_seconds=self.forced_band_hop_settle_seconds,
            autocq_enabled=self.cq_mode != "off",
            cq_mode=self.cq_mode,
            cq_free_audio=self.cq_free_audio,
            cq_series_limit=self.cq_series_limit,
            cq_pause_seconds=self.cq_pause_seconds,
            cq_interval_seconds=self.cq_interval_seconds,
            cq_listen_seconds=self.cq_listen_seconds,
            max_call_repeats=self.max_call_repeats,
            max_exchange_repeats=self.max_exchange_repeats,
            pending_direct_ttl_seconds=self.pending_direct_ttl_seconds,
            ftx1_cat2_enabled=self.ftx1_cat2_enabled,
            ftx1_cat2_confirmed_ftx1=self.ftx1_cat2_confirmed_ftx1,
            ftx1_cat2_port=self.ftx1_cat2_port,
            ftx1_cat2_baudrate=self.ftx1_cat2_baudrate,
            ftx1_cat2_timeout_seconds=self.ftx1_cat2_timeout_seconds,
            ftx1_hamlib_enabled=self.ftx1_hamlib_enabled,
            hamlib_rig_model=self.hamlib_rig_model,
            ftx1_tuner_path=self.ftx1_tuner_path if self.hamlib_rig_model == 1051 else "auto",
            ftx1_hamlib_rigctld_path=self.ftx1_hamlib_rigctld_path,
            ftx1_hamlib_tcp_port=self.ftx1_hamlib_tcp_port,
            ftx1_meter_poll_seconds=self.ftx1_meter_poll_seconds,
            ftx1_alc_control_enabled=self.ftx1_alc_control_enabled,
            ftx1_alc_minimum=self.ftx1_alc_minimum,
            ftx1_alc_maximum=self.ftx1_alc_maximum,
            ftx1_alc_attenuation_step=self.ftx1_alc_attenuation_step,
            ftx1_swr_protection_enabled=self.ftx1_swr_protection_enabled,
            ftx1_swr_limit=self.ftx1_swr_limit,
            ftx1_swr_trip_samples=self.ftx1_swr_trip_samples,
            atu100_tune_on_band_change=self.atu100_tune_on_band_change,
            ftx1_auto_apply_band_profiles=self.ftx1_auto_apply_band_profiles,
            ftx1_band_profiles=deepcopy(self.ftx1_band_profiles),
            learn_band_activity=self.learn_band_activity,
            propagation_band_filter_enabled=self.propagation_band_filter_enabled,
            propagation_min_decodes_to_keep=self.propagation_min_decodes_to_keep,
            cty_dat_path=Path(self.cty_dat_path) if self.cty_dat_path else None,
        )


_LOG_SECRETS = ("autolog_qrz_api_key", "wavelog_api_token")


def _unprotect(value: str) -> str:
    if not isinstance(value, str):
        return ""
    if not value.startswith("dpapi:"):
        return value
    if sys.platform != "win32":
        return ""
    import pywintypes
    import win32crypt

    try:
        protected = base64.b64decode(value[6:], validate=True)
        return win32crypt.CryptUnprotectData(protected, None, None, None, 1)[1].decode()
    except (ValueError, pywintypes.error):
        return ""


class SettingsStore:
    """Version-tolerant JSON preferences. Runtime arming is never persisted."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_settings_path()

    @staticmethod
    def _fresh_install_defaults() -> UserSettings:
        """Set up new stations without overriding saved repeat limits or AP1 choices."""

        # These fields count retries after the first transmission.
        settings = UserSettings(max_call_repeats=2, max_exchange_repeats=3)
        try:
            from wsjtx_autopilot.wsjtx_process import bundled_wsjtx_executable

            settings.launch_wsjtx_with_autopilot = bundled_wsjtx_executable() is not None
        except OSError:
            # A preference load must never fail because a frozen application
            # directory cannot be inspected.
            pass
        return settings

    def load(self) -> UserSettings:
        if not self.path.is_file():
            return self._fresh_install_defaults()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return UserSettings()
        if not isinstance(payload, dict):
            return UserSettings()
        allowed = UserSettings.__dataclass_fields__
        values = {key: value for key, value in payload.items() if key in allowed}
        for key in _LOG_SECRETS:
            if key in values:
                values[key] = _unprotect(values[key])
        for key in ("preferred_continents", "preferred_dxcc", "blacklist", "do_not_call", "ignore_incoming"):
            if key in values:
                raw_values = values[key]
                values[key] = set(raw_values) if isinstance(raw_values, list) else set()
        if "allowed_auto_hop_bands" in values and not isinstance(values["allowed_auto_hop_bands"], list):
            values["allowed_auto_hop_bands"] = []
        if "forced_band_hop_bands" in values and not isinstance(values["forced_band_hop_bands"], list):
            values["forced_band_hop_bands"] = []
        if "auto_hop_band_frequencies" in values and not isinstance(values["auto_hop_band_frequencies"], dict):
            values["auto_hop_band_frequencies"] = {}
        if "ftx1_band_profiles" in values and not isinstance(values["ftx1_band_profiles"], dict):
            values["ftx1_band_profiles"] = {}
        if "direct_call_policy" in values:
            try:
                values["direct_call_policy"] = DirectCallPolicy(values["direct_call_policy"])
            except ValueError:
                values["direct_call_policy"] = DirectCallPolicy.ALWAYS_PRIORITY
        for key in ("pota_policy", "sota_policy", "qrp_policy"):
            if key in values:
                try:
                    values[key] = ActivityPolicy(values[key])
                except ValueError:
                    values[key] = ActivityPolicy.NORMAL
        settings = UserSettings(**values)
        # Older profiles predate the integrated-AP1 preference.  Preserve a
        # choice that was actually saved, but make the bundled runtime the
        # same sensible default as a brand-new installation otherwise.
        if "launch_wsjtx_with_autopilot" not in payload:
            settings.launch_wsjtx_with_autopilot = (
                self._fresh_install_defaults().launch_wsjtx_with_autopilot
            )
        settings.normalize()
        return settings

    def save(self, settings: UserSettings) -> None:
        settings.normalize()
        payload = asdict(settings)
        if sys.platform == "win32":
            import win32crypt

            for key in _LOG_SECRETS:
                if payload[key]:
                    encrypted = win32crypt.CryptProtectData(payload[key].encode(), "FT8 AutoPilot", None, None, None, 1)
                    payload[key] = "dpapi:" + base64.b64encode(encrypted).decode("ascii")
        for key in ("preferred_continents", "preferred_dxcc", "blacklist", "do_not_call", "ignore_incoming"):
            payload[key] = sorted(payload[key])
        payload["direct_call_policy"] = DirectCallPolicy(settings.direct_call_policy).value
        for key in ("pota_policy", "sota_policy", "qrp_policy"):
            payload[key] = ActivityPolicy(getattr(settings, key)).value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(self.path)


def default_data_dir() -> Path:
    return AppPaths.from_environment().data_dir


def default_settings_path() -> Path:
    return AppPaths.from_environment().settings_path

