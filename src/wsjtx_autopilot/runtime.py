import logging
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Callable

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.control.base import ControlAdapter, Endpoint
from wsjtx_autopilot.control.dry_run import DryRunControl
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.engine.adaptive import (
    PRIMARY_FT8_DIALS,
    AdaptiveState,
    AttemptOutcome,
    BandOpportunityTracker,
    StagnationTracker,
)
from wsjtx_autopilot.engine.band_activity import BandActivityTracker
from wsjtx_autopilot.engine.cq import CqEligibility
from wsjtx_autopilot.engine.cq_cycle import CqCycle
from wsjtx_autopilot.engine.decision import DecisionEngine
from wsjtx_autopilot.engine.dxcc import CtyDatResolver, FallbackDxccResolver, PrefixDxccResolver
from wsjtx_autopilot.engine.finalization import FinalizationTracker
from wsjtx_autopilot.engine.location import StationLocatorCache, distance_and_bearing, grid_to_location
from wsjtx_autopilot.engine.models import (
    ActionOutcome,
    Candidate,
    CooldownKind,
    DecodeEvent,
    IntendedAction,
    MessageKind,
    OriginalDecode,
    ParsedMessage,
    StationMetadata,
    StationProfile,
)
from wsjtx_autopilot.engine.parser import parse_ft8_message
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.ftx1 import FTX1BandDriveController, FTX1CatController
from wsjtx_autopilot.hamlib import HamlibFtx1Controller
from wsjtx_autopilot.logging_setup import current_logging_session
from wsjtx_autopilot.runtime_support.adaptive import AdaptiveMixin
from wsjtx_autopilot.runtime_support.attenuation import AttenuationMixin, PendingProfileSave
from wsjtx_autopilot.runtime_support.atu100 import Atu100Mixin
from wsjtx_autopilot.runtime_support.band_hop import BandHopMixin
from wsjtx_autopilot.runtime_support.band_transitions import BandTransitionMixin
from wsjtx_autopilot.runtime_support.constants import _tr_period_seconds
from wsjtx_autopilot.runtime_support.decision import DecisionMixin
from wsjtx_autopilot.runtime_support.drive_learning import DriveLearningMixin, DriveTrial, PausedAudio
from wsjtx_autopilot.runtime_support.frequencies import FrequencyPlanMixin
from wsjtx_autopilot.runtime_support.hamlib_meters import AlcRecovery, HamlibMetersMixin
from wsjtx_autopilot.runtime_support.hunt import HuntMixin
from wsjtx_autopilot.runtime_support.models import (
    HuntRemoteSpot,
    HuntTarget,
    PendingAtu100Tune,
    PendingDialFrequency,
    PendingWatchdogHalt,
)
from wsjtx_autopilot.runtime_support.power_control import PowerStep
from wsjtx_autopilot.runtime_support.swr import SwrRecovery, SwrRecoveryMixin
from wsjtx_autopilot.runtime_support.watchdogs import _WATCHDOG_HALT_CONFIRM_TIMEOUT, WatchdogDial, WatchdogMixin
from wsjtx_autopilot.tx_incidents import TxRecorder
from wsjtx_autopilot.tx_trace import TxTrace
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.worked.service import WorkedTodayService
from wsjtx_autopilot.wsjtx.models import (
    ClearPacket,
    DecodePacket,
    HeartbeatPacket,
    QsoLoggedPacket,
    StatusPacket,
    TuneStatePacket,
    TxAudioAttenuationStatePacket,
    WsjtxPacket,
)

LOGGER = logging.getLogger(__name__)
_SWR_RX_CONFIRM_TIMEOUT = timedelta(seconds=5)
_SWR_AUTOMATIC_RECOVERY_ENABLED = True
_MINIMUM_DXCC_MQTT_PATH_PROBABILITY = 55




@dataclass(slots=True)
class WsjtxStatus:
    dial_frequency: int | None = None
    mode: str | None = None
    dx_call: str = ""
    tx_enabled: bool = False
    transmitting: bool = False
    tx_df: int | None = None
    tx_message: str = ""
    period: int | None = None
    instance_id: str = ""
    local_grid: str = ""


@dataclass(slots=True)
class SessionDiagnostics:
    """Small, session-only operational ledger for the Reply screen."""

    candidates_selected: int = 0
    replies_sent: int = 0
    qso_completed: int = 0
    candidates_refused: int = 0
    stations_busy: int = 0
    local_rejections: int = 0
    control_failures: int = 0
    autopilot_watchdogs: int = 0
    wsjtx_watchdogs: int = 0
    recent: list[str] | None = None
    refusals: list[tuple[str, str]] = field(default_factory=list)
    report_pairs: dict[tuple, tuple[int, int]] = field(default_factory=dict)

    def note_reports(self, packet: QsoLoggedPacket) -> None:
        if packet.mode.upper() not in ("FT8", "FT4"):
            return
        try:
            sent, received = int(packet.report_sent), int(packet.report_received)
        except (ValueError, TypeError):
            return
        if not (-50 <= sent <= 49 and -50 <= received <= 49):
            return
        key = (packet.dx_call.strip().upper(), packet.time_on, packet.mode, packet.tx_frequency)
        self.report_pairs[key] = (sent, received)


    def __post_init__(self) -> None:
        if self.recent is None:
            self.recent = []

    def note(self, message: str) -> None:
        assert self.recent is not None
        self.recent.append(message)
        del self.recent[:-5]

    def snapshot(self) -> dict[str, object]:
        reply_success_percent = round(100 * self.qso_completed / self.replies_sent) if self.replies_sent else None
        return {
            "report_count": len(self.report_pairs),
            "report_delta": median(r - s for s, r in self.report_pairs.values()) if self.report_pairs else None,
            "last_reports": next(reversed(self.report_pairs.values()), None),
            "candidates_selected": self.candidates_selected,
            "replies_sent": self.replies_sent,
            "qso_completed": self.qso_completed,
            "candidates_refused": self.candidates_refused,
            "stations_busy": self.stations_busy,
            "local_rejections": self.local_rejections,
            "control_failures": self.control_failures,
            "autopilot_watchdogs": self.autopilot_watchdogs,
            "wsjtx_watchdogs": self.wsjtx_watchdogs,
            "reply_success_percent": reply_success_percent,
            "recent": tuple(reversed(self.recent or [])),
            "refusals": tuple(reversed(self.refusals)),
        }


@dataclass(frozen=True, slots=True)
class HaltTxResult:
    radio_ok: bool
    wsjtx_ok: bool
    observed_ptt: bool | None = None






class AutopilotRuntime(
    FrequencyPlanMixin,
    HuntMixin,
    Atu100Mixin,
    HamlibMetersMixin,
    DriveLearningMixin,
    BandHopMixin,
    WatchdogMixin,
    AttenuationMixin,
    SwrRecoveryMixin,
    DecisionMixin,
    BandTransitionMixin,
    AdaptiveMixin,
):
    """Connect parsed WSJT-X packets to the dry-run decision engine."""

    def __init__(
        self,
        config: AppConfig,
        engine: DecisionEngine | None = None,
        control: ControlAdapter | None = None,
        worked_service: WorkedTodayService | None = None,
        ftx1_band_drive: FTX1BandDriveController | None = None,
        ftx1_band_profiles_changed: Callable[[dict[str, dict[str, int]]], None] | None = None,
    ) -> None:
        self.config = config
        self.worked_service = worked_service
        if engine is None:
            resolver = FallbackDxccResolver(CtyDatResolver(config.cty_dat_path)) if config.cty_dat_path else PrefixDxccResolver()
            local_profile = StationProfile(config.local_callsign, resolver.resolve(config.local_callsign))
            engine = DecisionEngine(
                config,
                worked_service.check if worked_service is not None else None,
                cq_eligibility=CqEligibility(local_profile, resolver, config.respond_to_cq_dx),
            )
        self.engine = engine
        self.control = control or DryRunControl()
        if isinstance(self.control, WsjtxUdpControl):
            self.control.primary_only = config.autocq_enabled
            LOGGER.info(
                "[REPEAT-LIMIT] FT8 call_total=%s stage_total=%s cooldown_seconds=%g",
                config.max_call_repeats + 1 if config.max_call_repeats >= 0 else "unlimited",
                config.max_exchange_repeats + 1 if config.max_exchange_repeats >= 0 else "unlimited",
                config.stalled_qso_cooldown_seconds,
            )
        self.status = WsjtxStatus()
        self.station_locator_cache = StationLocatorCache()
        self._last_reported_band: str | None = None
        self._last_runtime_at: datetime | None = None
        self._last_heartbeat_at: datetime | None = None
        self._rotation_rx_ready_at: datetime | None = None
        self.stop_after_qso = False
        self._session_was_armed = bool(getattr(self.control, "armed", False))
        self._waiting_window = False
        self.current_tx_audio_attenuation: int | None = None
        self.pending_tx_audio_attenuation: int | None = None
        self._pending_profile_save: PendingProfileSave | None = None
        self.tx_audio_attenuation_last_update: datetime | None = None
        self._tx_audio_attenuation_deadline: datetime | None = None
        self._attenuation_query_instance_id = ""
        self._last_attenuation_query_at: datetime | None = None
        self.arm_failure = ""
        self._hamlib_next_meter_at: datetime | None = None
        self._hamlib_tx_started_at: datetime | None = None
        self.allow_swr_recovery = True
        self._hamlib_tx_active = False
        self._blocked_alc_band: str | None = None
        self._alc_recovery: AlcRecovery | None = None
        self._paused_audio: PausedAudio | None = None
        self._recovery_samples = 0
        self._drive_trial: DriveTrial | None = None
        self._learning_excluded: set[str] = set()
        self._learning_failed = False
        self._learning_skip_deadline: datetime | None = None
        self._alc_low_run = (None, 0)
        self._alc_floor: dict[tuple[str, str, float | None], int] = {}
        self._ft8_step: PowerStep | None = None
        self._ft8_setpoint: int | None = None
        self._ft8_cuts: dict[tuple[str, int], int] = {}
        self._tx_initial_att: int | None = None
        self.ptt_unconfirmed = False
        self.stop_wait_instance = ""
        self.decode_feedback = ("", "")
        self._tx_ptt: list[bool | None] = []
        self._next_ptt_sample: datetime | None = None
        self.last_tx_diagnosis = None
        self._hamlib_drive_samples: list[tuple[float | None, float | None]] = []
        self._tx_readings: list[tuple[datetime, float, float]] = []
        self._tx_swr_unverified = False
        self._tx_target_invalid = False
        self._tx_dial: int | None = None
        self.last_tx_measurement: tuple[datetime, int, float, float, float] | None = None
        self.last_tx_zero_watts = False
        self._hamlib_high_swr_samples = 0
        self._hamlib_swr_fault_latched = False
        self._swr_recovery: SwrRecovery | None = None
        self.manual_swr_active = False
        self._swr_excluded_bands: set[str] = set()
        self.antenna_safety_level = "ok"
        self.antenna_safety_events: list[str] = []
        self._pending_alc_profile_band: str | None = None
        self.last_hamlib_alc: float | None = None
        self.last_hamlib_swr: float | None = None
        self.last_hamlib_swr_protection = "uncertain"
        self.last_hamlib_power_watts: float | None = None
        self.last_hamlib_requested_power_watts: float | None = None
        self.last_qso_notice = ""
        self.session_diagnostics = SessionDiagnostics()
        self.tx_trace = None
        self.tx_recorder = TxRecorder()
        self.last_live_decode = None
        self.cq = CqCycle.from_config(config)
        self.engine.add_event_listener(self.note_engine_event)
        self._watchdog_halt_failed = False
        self._pending_watchdog_halt: PendingWatchdogHalt | None = None
        self._watchdog_resume_at: datetime | None = None
        self._watchdog_dial: WatchdogDial | None = None
        self._wsjtx_watchdog_active: dict[str, bool] = {}
        self.finalization = FinalizationTracker(
            config.finalization_hold_periods,
            config.max_final_retries,
            config.final_tx_timeout_periods,
        )
        self._clear_epochs: dict[str, int] = {}
        self._pending_dial_frequency: PendingDialFrequency | None = None
        self._pending_ftx1_band_change: PendingDialFrequency | None = None
        self._pending_ftx1_profile_apply: PendingDialFrequency | None = None
        self._blocked_band_drive_change: PendingDialFrequency | None = None
        self.profile_arm_error = False
        self._pending_atu100_tune: PendingAtu100Tune | None = None
        self.ftx1_band_drive = ftx1_band_drive
        direct_ftx1_allowed = config.ftx1_cat2_confirmed_ftx1 and not config.ftx1_hamlib_enabled
        if self.ftx1_band_drive is None and config.ftx1_cat2_enabled and (config.ftx1_hamlib_enabled or direct_ftx1_allowed):
            vendor_cat = None if config.ftx1_hamlib_enabled else FTX1CatController(
                config.ftx1_cat2_port, config.ftx1_cat2_baudrate, config.ftx1_cat2_timeout_seconds
            )
            radio = (
                HamlibFtx1Controller(
                    config.ftx1_cat2_port,
                    config.ftx1_cat2_baudrate,
                    config.ftx1_cat2_timeout_seconds,
                    config.ftx1_hamlib_rigctld_path,
                    config.ftx1_hamlib_tcp_port,
                    None,
                    rig_model=config.hamlib_rig_model,
                )
                if config.ftx1_hamlib_enabled
                else vendor_cat
            )
            self.ftx1_band_drive = FTX1BandDriveController(
                radio,
                config.ftx1_band_profiles,
                ftx1_band_profiles_changed,
                self._request_ftx1_profile_attenuation,
                lambda: self.status.transmitting,
            )
        elif self.ftx1_band_drive is not None:
            # Runtime owns the RX gate and AP1 confirmation path for injected test/custom controllers too.
            self.ftx1_band_drive._set_tx_audio_attenuation = self._request_ftx1_profile_attenuation
            self.ftx1_band_drive._is_transmitting = lambda: self.status.transmitting
        self.ap1_controls_available = False
        self.wsjtx_revision = ""
        # Display only. Multiple WSJT-X instances can share the UDP listener.
        self._display_revisions: dict[str, tuple[datetime, str]] = {}
        self.current_tx_first: bool | None = None
        self.requested_tx_period: bool | None = None
        self.adaptive_state = AdaptiveState.NORMAL
        self._adaptive_pending_origin: AdaptiveState | None = None
        self.stagnation = StagnationTracker(
            config.stagnation_attempt_window,
            config.stagnation_min_failed_attempts,
            config.stagnation_max_unique_calls,
        )
        self.opportunities = BandOpportunityTracker()
        self.band_activity = BandActivityTracker()
        self.station_history = None
        self.last_band_change_at: datetime | None = None
        self._band_resume_at: datetime | None = None
        self._band_resume_band: str | None = None
        self._forced_band_hop_dwell_started_at: datetime | None = None
        self._forced_band_hop_dwell_band: str | None = None
        self._rotation_error = ""
        self._rotation_restart = False
        self._forced_band_hop_pending_band: str | None = None
        self._forced_band_hop_config_warning_logged = False
        self._hunt_active = False
        self._hunt_manual_target = ""
        self._hunt_targets: tuple[HuntTarget, ...] = ()
        self._reply_rare_targets: tuple[HuntTarget, ...] = ()
        self._hunt_band_started_at: datetime | None = None
        self._hunt_observed_band: str | None = None
        self._hunt_rotation_index = 0
        self._remote_hunt_enabled = config.pskreporter_mqtt_enabled
        self._hunt_remote_spots: dict[str, HuntRemoteSpot] = {}
        self._unconfirmed_dxcc_follow_enabled = False
        self._unconfirmed_dxcc_remote_spots: dict[str, HuntRemoteSpot] = {}
        self._unconfirmed_dxcc_target = ""
        self._unconfirmed_dxcc_target_started_at: datetime | None = None
        if isinstance(self.control, WsjtxUdpControl):
            self.control.set_disarm_context(self._disarm_context)
        session = current_logging_session()
        if session is not None:
            session.context.feature_flags = {
                "autocall": config.autocall_enabled,
                "direct_reply_patch": config.wsjtx_direct_reply_patched,
            }


    def initialize_ftx1_cat2(self) -> bool:
        """Open and identify the configured CAT-2 port during backend startup."""
        LOGGER.info(
            "[FTX1] CAT-2 config enabled=%s port=%s baud=%d hamlib=%s",
            self.config.ftx1_cat2_enabled,
            self.config.ftx1_cat2_port,
            self.config.ftx1_cat2_baudrate,
            self.config.ftx1_hamlib_enabled,
        )
        if not self.config.ftx1_cat2_enabled:
            return False
        if not self.config.ftx1_hamlib_enabled and not self.config.ftx1_cat2_confirmed_ftx1:
            return False
        if self.ftx1_band_drive is None:
            LOGGER.error("[FTX1] CAT-2 open failed: controller is unavailable")
            return False
        if not self.ftx1_band_drive.cat.identify():
            return False
        detected_model = getattr(
            self.ftx1_band_drive.cat,
            "detected_radio_model",
            "Yaesu FTX-1" if not self.config.ftx1_hamlib_enabled else "Hamlib generic",
        )
        LOGGER.info(
            "[RADIO] control ready source=%s backend_model=%s detected=%s",
            "Hamlib" if self.config.ftx1_hamlib_enabled else "direct FTX-1",
            self.config.hamlib_rig_model if self.config.ftx1_hamlib_enabled else "direct",
            detected_model,
        )
        return True

    def working_location_detail(self, callsign: str, metadata: StationMetadata) -> str:
        """Return observed-grid distance first, then an approximate DXCC reference."""
        local = grid_to_location(self.status.local_grid)
        if local is None:
            return ""
        observed = self.station_locator_cache.get(callsign)
        if observed is not None:
            result = distance_and_bearing(local, observed)
            if result is not None:
                distance, bearing = result
                return f"{distance} km {bearing}°"
        result = distance_and_bearing(local, metadata)
        if result is None:
            return ""
        distance, bearing = result
        return f"~{distance} km ~{bearing}°"

    def history_event(self, method, *args):
        # A local statistics failure must never interrupt the radio control loop.
        if self.station_history is not None:
            try:
                getattr(self.station_history, method)(*args)
            except Exception:
                LOGGER.exception("[HISTORY] recording disabled for this session")
                self.station_history = None

    def wsjtx_disconnected(self) -> None:
        """Drop stale WSJT-X state while keeping learned profiles and SWR exclusions."""
        self.tx_recorder.finish(self._last_runtime_at, "disconnected")
        self.last_live_decode = self.tx_trace = None
        self.engine.dx.notice = None
        self.history_event("disconnected")
        self.cancel_swr_recovery()
        if isinstance(self.control, WsjtxUdpControl):
            for instance in self.control.forget_sessions():
                self.engine.invalidate_instance_decodes(instance)
        self._clear_epochs.clear()
        self.engine.abort_qso("WSJT-X connection lost")
        self.engine.clear_candidates()
        self.finalization.close("WSJT-X connection lost")
        self.invalidate_tx_audio_attenuation_state("WSJT-X connection lost")
        self._last_heartbeat_at = None
        self._rotation_rx_ready_at = None
        self._clear_session_actions()
        self.ap1_controls_available = False
        self.wsjtx_revision = ""
        self._display_revisions.clear()
        self.status = WsjtxStatus()
        self._last_reported_band = None
        self.current_tx_first = self.requested_tx_period = None
        self._pending_dial_frequency = self._pending_ftx1_band_change = None
        self._pending_ftx1_profile_apply = None
        self.profile_arm_error = False
        self._pending_atu100_tune = self._pending_watchdog_halt = None
        self._watchdog_resume_at = None
        self._wsjtx_watchdog_active.clear()
        self._band_resume_at = self._band_resume_band = None
        self._clear_rotation_clock()
        self._rotation_restart = False
        self._rotation_error = ""
        self._tx_readings.clear()
        self.last_tx_measurement = None
        self.last_tx_diagnosis = None
        self._tx_ptt.clear()
        self._blocked_alc_band = None
        self._hamlib_tx_active = False
        self.last_tx_zero_watts = False
        self._hamlib_drive_samples.clear()
        self._hamlib_high_swr_samples = 0

    def _clear_session_actions(self) -> None:
        self._watchdog_dial = None
        self._pause_protected_audio(disarmed=True)
        self._ft8_step = None
        self._alc_recovery = None
        self._pending_alc_profile_band = None
        self._pending_profile_save = None
        if self._drive_trial:
            self._pending_ftx1_profile_apply = None
            self.invalidate_tx_audio_attenuation_state("end of drive trial")
        self._drive_trial = None
        self._learning_excluded.clear()
        self._learning_skip_deadline = None
        if self.cq.pending_slot:
            self.control.halt_tx(self.status.instance_id, "cq_cancel")
        self.cq = CqCycle.from_config(self.config)
        self.stop_after_qso = False
        self._waiting_window = False
        self.engine.session_priority = ""
        self._session_was_armed = False

    def _qso_in_progress(self) -> bool:
        return self.engine.state.session.state is not QsoState.IDLE or self.finalization.active

    def request_stop_after_qso(self, enabled: bool = True) -> None:
        self.stop_after_qso = bool(enabled and getattr(self.control, "armed", False))
        if self.stop_after_qso:
            self.engine.clear_candidates()
            self._finish_requested_stop()

    def _finish_requested_stop(self) -> bool:
        if not self.stop_after_qso:
            return False
        if not self._qso_in_progress() and not self._pending_watchdog_halt:
            # Finalization already waits for the terminal transmission and grace.
            # Do not let an enabled WSJT-X scheduler initiate another cycle.
            if self.status.tx_enabled or self.status.transmitting or self.cq.pending_slot:
                self.fail_safe_disarm("after_qso", "request_stop_after_qso")
            else:
                self._disarm_control("after_qso", "request_stop_after_qso")
            self.engine.clear_candidates()
            if self.status.instance_id:
                self.engine.invalidate_instance_decodes(self.status.instance_id)
        return True

    def arm_control(self, start_band: str = "") -> bool:
        """Arm the live UDP control adapter on an explicit GUI request."""
        if self.manual_swr_active:
            self.arm_failure = "Mesure ROS en cours."
            return False
        LOGGER.info("[RUNTIME] ARM request received")
        self.arm_failure = ""
        if not isinstance(self.control, WsjtxUdpControl):
            LOGGER.error("[RUNTIME] ARM request rejected: control is not WsjtxUdpControl")
            return False
        if self.stop_wait_instance or self.control.stop_requested:
            self.arm_failure = "Arrêt TX en attente. Vérifie le retour en réception dans WSJT-X et sur le poste."
            return False
        if start_band in self._swr_excluded_bands or (not start_band and self._on_swr_excluded_band()):
            self.arm_failure = "Bande exclue pour ROS élevé. Vérifie l’antenne ou choisis une autre bande."
            return False
        if self.config.autocq_enabled and not start_band and not self._primary_ft8():
            self.arm_failure = "CQ limité aux fréquences principales FT8. Choisis une bande de départ avant de réarmer."
            return False
        if self.config.autocq_enabled and not self.control.supports_cq(self.status.instance_id):
            self.arm_failure = "CQ indisponible. Ouvre AP1-CQ1 sur ce PC ou désactive le CQ automatique."
            return False
        if (
            self.config.ftx1_cat2_enabled
            and self.config.ftx1_hamlib_enabled
            and (self.config.ftx1_alc_control_enabled or self.config.ftx1_swr_protection_enabled)
        ):
            cat = self.ftx1_band_drive.cat if self.ftx1_band_drive is not None else None
            radio_ready = bool(cat is not None and cat.identify())
            swr_unavailable_reason: str | None = None
            swr_unavailable_event: str | None = None
            if not radio_ready:
                if self.config.ftx1_swr_protection_enabled:
                    swr_unavailable_reason = "Hamlib radio not ready"
                    swr_unavailable_event = "Hamlib ne répond pas"
            elif self.config.ftx1_swr_protection_enabled:
                capability = getattr(cat, "swr_protection_capability", None)
                if not (callable(capability) and capability() == "numeric"):
                    swr_unavailable_reason = "numeric SWR measurement unavailable"
                    swr_unavailable_event = "Hamlib ne fournit pas de mesure SWR numérique"
            if swr_unavailable_reason is not None:
                self.arm_failure = "Mesure du ROS indisponible. Vérifie le modèle Hamlib et la lecture du ROS." if radio_ready else "Poste inaccessible. Vérifie le câble USB, le port CAT et le débit."
                self.antenna_safety_level = "fault"
                self.last_qso_notice = (
                    f"SWR SAFETY UNAVAILABLE - {swr_unavailable_reason} - AutoPilot disarmed"
                )
                self._antenna_event(
                    self._last_runtime_at or datetime.now(timezone.utc),
                    f"Armement refusé : protection SWR indisponible ({swr_unavailable_event})",
                )
                self.control.disarm(
                    "swr_protection_unavailable",
                    source="AutopilotRuntime.arm_control",
                )
                return False
            if not radio_ready:
                LOGGER.warning(
                    "[HAMLIB] radio source unavailable during ARM; ALC monitoring will retry during TX"
                )
        if self.ptt_unconfirmed:
            if self._read_stop_ptt() is not False:
                self.arm_failure = "Retour en réception non confirmé. Vérifie le PTT et la liaison CAT."
                self._disarm_control("ptt_not_confirmed", "arm_control")
                return False
            self.ptt_unconfirmed = False
        if self._hamlib_swr_fault_latched:
            LOGGER.info("[HAMLIB] SWR safety latch reset by explicit ARM request")
            self._hamlib_swr_fault_latched = False
            self._hamlib_high_swr_samples = 0
            self.antenna_safety_level = "ok"
            self._swr_recovery = None
            self._antenna_event(
                self._last_runtime_at or datetime.now(timezone.utc),
                "Protection SWR réarmée par l'opérateur",
            )
        if self._blocked_band_drive_change is not None:
            blocked = self._blocked_band_drive_change
            LOGGER.warning(
                "[BAND-HOP] Drive block for %s cleared by explicit operator ARM",
                blocked.band,
            )
            self._blocked_band_drive_change = None
            self._pending_ftx1_band_change = None
            self._pending_ftx1_profile_apply = None
            self._forced_band_hop_pending_band = None
            self.adaptive_state = AdaptiveState.NORMAL
        if not self.control.armed:
            self._paused_audio = None
            self._ft8_step = None
            self._alc_recovery = None
            self._alc_low_run = (None, 0)
            self._cancel_pending_start()
        was_armed = self.control.armed
        armed = self.control.arm()
        if not armed:
            self.arm_failure = "Arrêt de sécurité actif. Vérifie la cause avant de retirer le fichier DISARM_AUTOPILOT."
        if armed:
            self._session_was_armed = True
            if not was_armed:
                self.tx_recorder.finish(self._last_runtime_at, "interrupted")
                self.tx_trace = None
                if self.config.autocq_enabled:
                    self.cq.start_band(self._last_runtime_at or datetime.now(timezone.utc))
                self.profile_arm_error = False
                self._learning_failed = False
                self._clear_rotation_clock()
                self._rotation_error = ""
                if start_band and not self._start_on_ft8_band(start_band):
                    self._disarm_control("start_band_unavailable", "arm_control")
                    return False
                self._rotation_restart = not start_band or self._pending_dial_frequency is None
                if self._rotation_restart and not self._prepare_arm_profile():
                    return False
                if self.adaptive_state in (AdaptiveState.BAND_HOP_PENDING, AdaptiveState.PARITY_CHANGE_PENDING):
                    self.adaptive_state = AdaptiveState.NORMAL
                    self._adaptive_pending_origin = None
            self._pending_watchdog_halt = None
            self._watchdog_halt_failed = False
            if self.last_qso_notice.startswith("SWR SAFETY"):
                self.last_qso_notice = ""
            band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
            self.opportunities.reset(band, self.status.mode, self._last_runtime_at or datetime.now(timezone.utc))
        return armed

    def reset_swr_safety_and_rearm(self) -> bool:
        """Clear session SWR safety state and resume after an explicit operator reset."""
        return self.reset_swr_safety() and self.arm_control()

    def reset_swr_safety(self) -> bool:
        """Clear the session lockout only. Never arm as a side effect."""
        if self.status.transmitting:
            self.last_qso_notice = "SWR RESET REFUSED - transmission active"
            LOGGER.warning("[ANTENNA-SAFETY] Réinitialisation refusée : émission encore active")
            return False
        if not self._stop_swr_tune():
            self.last_qso_notice = "SWR RESET REFUSED - tuner stop unconfirmed"
            LOGGER.warning("[ANTENNA-SAFETY] Réinitialisation refusée : arrêt du tuner non confirmé")
            return False
        excluded = tuple(sorted(self._swr_excluded_bands))
        self._swr_recovery = None
        self._swr_excluded_bands.clear()
        self._hamlib_swr_fault_latched = False
        self._hamlib_high_swr_samples = 0
        self._band_resume_at = None
        self._band_resume_band = None
        self.antenna_safety_level = "ok"
        self.antenna_safety_events.clear()
        self.last_qso_notice = ""
        LOGGER.warning(
            "[ANTENNA-SAFETY] Protection réinitialisée par l'opérateur; exclusions effacées=%s",
            ",".join(excluded) or "none",
        )
        return True

    def _disarm_context(self) -> dict[str, object]:
        heartbeat_age_seconds: float | None = None
        if self._last_runtime_at is not None and self._last_heartbeat_at is not None:
            heartbeat_age_seconds = round((self._last_runtime_at - self._last_heartbeat_at).total_seconds(), 1)
        return {
            "wsjtx_online": bool(self.status.instance_id),
            "heartbeat_age_seconds": heartbeat_age_seconds if heartbeat_age_seconds is not None else "unknown",
            "transmitting": self.status.transmitting,
            "learning_state": "DISABLED",
            "exception": "none",
        }

    def _request_halt_tx(self, instance_id: str | None, reason: str) -> HaltTxResult:
        """Request hardware PTT OFF and cancel WSJT-X's TX scheduler."""
        if isinstance(self.control, DryRunControl):
            wsjtx_ok = self.control.halt_tx(instance_id, reason)
            return HaltTxResult(True, wsjtx_ok, False)
        cat = self.ftx1_band_drive.cat if self.ftx1_band_drive is not None else None
        stop_transmit = getattr(cat, "stop_transmit", None)
        # Stop the scheduler before potentially slow CAT I/O. Each channel
        # must still be attempted if the other driver raises an exception.
        try:
            wsjtx_ok = self.control.halt_tx(instance_id, reason)
        except Exception:
            LOGGER.exception("[CONTROL] HaltTx transport failure")
            wsjtx_ok = False
        command_ok = True
        if callable(stop_transmit):
            try:
                command_ok = bool(stop_transmit())
            except Exception:
                LOGGER.exception("[HAMLIB] PTT off failed")
                command_ok = False
        read_ptt = getattr(cat, "read_ptt", None)
        observed = None
        readback_started = time.monotonic()
        if callable(stop_transmit) and callable(read_ptt):
            observed = self._read_stop_ptt()
            if observed is not False:
                observed = self._read_stop_ptt()
            self.ptt_unconfirmed = observed is not False
        elif callable(stop_transmit):
            self.ptt_unconfirmed = not command_ok
        LOGGER.warning(
            "[HAMLIB] PTT OFF reason=%s command_ok=%s observed_ptt=%s readback_ms=%.1f",
            reason, command_ok, observed, (time.monotonic() - readback_started) * 1000,
        )
        return HaltTxResult(not self.ptt_unconfirmed, wsjtx_ok, observed)

    def _read_stop_ptt(self) -> bool | None:
        read_ptt = getattr(getattr(self.ftx1_band_drive, "cat", None), "read_ptt", None)
        try:
            return read_ptt() if callable(read_ptt) else None
        except Exception:
            LOGGER.exception("[HAMLIB] Unable to confirm PTT")
            return None

    def operator_stop(self, reason: str, source: str) -> HaltTxResult:
        """Cancel an armed session, including actions already accepted by WSJT-X."""
        instance = self.status.instance_id
        if isinstance(self.control, WsjtxUdpControl):
            self.control.stop_requested = False
        self.stop_wait_instance = instance
        try:
            return self.fail_safe_disarm(reason, source)
        finally:
            self.engine.abort_qso(reason)
            self.finalization.close(reason)
            self.engine.clear_candidates()
            if instance:
                self.engine.invalidate_instance_decodes(instance)
            self._pending_watchdog_halt = None
            self._watchdog_resume_at = None
            self._cancel_pending_start()
            self._pending_dial_frequency = self._pending_ftx1_band_change = None
            self._pending_ftx1_profile_apply = self._forced_band_hop_pending_band = None
            self._band_resume_at = self._band_resume_band = None
            self.invalidate_tx_audio_attenuation_state(reason)
            if isinstance(self.control, WsjtxUdpControl) and instance:
                self.control.request_rx_status(instance)

    def fail_safe_disarm(self, reason: str, source: str) -> HaltTxResult:
        """Request an immediate TX halt and always leave control disarmed."""
        try:
            self.cq.pending_slot = 0
            if self._pending_atu100_tune:
                pending, self._pending_atu100_tune = self._pending_atu100_tune, None
                try:
                    self.control.set_tune(pending.instance_id, False)
                except Exception:
                    LOGGER.exception("[ATU-100] carrier stop failed")
            return self._request_halt_tx(self.status.instance_id or None, reason)
        finally:
            self._disarm_control(reason, source)

    def _halt_tx(self, instance_id: str | None, reason: str) -> bool:
        """Cancel the WSJT-X scheduler and request PTT OFF independently via Hamlib."""
        result = self._request_halt_tx(instance_id, reason)
        return result.radio_ok and result.wsjtx_ok

    def handle(
        self,
        packet: WsjtxPacket | None,
        now: datetime,
        endpoint: Endpoint | None = None,
    ) -> IntendedAction | None:
        self._last_runtime_at = now
        if self._pending_profile_save and now >= self._pending_profile_save.deadline:
            LOGGER.warning("[BAND-DRIVE] Profile save cancelled: AP1 query expired")
            self._pending_profile_save = None
        if isinstance(packet, DecodePacket):
            self.decode_feedback = ("Sélection en pause", "")
        self.control.poll()
        if isinstance(self.control, WsjtxUdpControl) and self.control.stop_requested:
            self.operator_stop("kill_switch_file", "AutopilotRuntime.handle")
            return None
        if self._pending_atu100_tune and not self._guard_atu100_tune(packet, endpoint, now):
            return None
        self.tx_recorder.sample(self, now)
        if getattr(self.control, "armed", False):
            self._session_was_armed = True
        elif self._session_was_armed:
            self._clear_session_actions()
            self.tx_recorder.finish(now, "interrupted")
        if not getattr(self.control, "armed", False):
            self._alc_low_run = (None, 0)
            self._clear_rotation_clock()
        elif self._rotation_restart:
            # Base both timers on the first fresh worker tick after arming.
            self._rotation_restart = False
            self.last_band_change_at = now
            band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
            self.opportunities.reset(band, self.status.mode or "unknown", now)
            if band and band not in self._swr_excluded_bands and self._timed_band_hopping_enabled():
                self._start_forced_band_hop_dwell(band, now)
        if self._swr_recovery is not None and not getattr(self.control, "armed", False):
            self.cancel_swr_recovery()
        transition = self._pending_dial_frequency or self._pending_ftx1_band_change or self._pending_ftx1_profile_apply
        if transition and transition.source not in ("arm", "manual"):
            if isinstance(packet, (StatusPacket, HeartbeatPacket, TxAudioAttenuationStatePacket)) and (
                packet.header.instance_id != transition.instance_id
                or (isinstance(self.control, WsjtxUdpControl)
                    and not self.control.accepts_endpoint(transition.instance_id, endpoint))
            ):
                packet = None  # Keep the original session's deadlines running.
            if transition.source != "swr_recovery":
                self._guard_auto_transition(transition, packet, now)
            elif transition.verify_cat and not self.control.armed:
                self._pending_dial_frequency = None
                self.adaptive_state = AdaptiveState.NORMAL
        if not self._check_drive_trial(packet, now, endpoint):
            return None
        if not self._check_arm_profile(packet, now, endpoint):
            return None
        dial = self._pending_dial_frequency
        if isinstance(packet, TxAudioAttenuationStatePacket):
            instance = self.status.instance_id or self._attenuation_query_instance_id
            if (not 0 <= packet.attenuation <= 450
                    or (instance and packet.header.instance_id != instance)
                    or (isinstance(self.control, WsjtxUdpControl) and (
                        endpoint is None or not self.control.accepts_endpoint(packet.header.instance_id, endpoint)
                    ))):
                # Ignore unrelated state without suspending any confirmation timers.
                packet = None
        if isinstance(packet, StatusPacket):
            # Only the original WSJT-X session can count a TX or confirm the RX edge.
            guard = self._pending_watchdog_halt or self.finalization.state
            instance = guard.instance_id if guard else self.engine.state.session.instance_id
            if ((guard and instance and packet.header.instance_id != instance)
                    or (instance and packet.header.instance_id == instance
                        and isinstance(self.control, WsjtxUdpControl)
                        and (endpoint is None or not self.control.accepts_endpoint(instance, endpoint)))):
                packet = None  # Keep the safety deadline running.
        if packet is not None:
            self.control.observe(packet, endpoint)
        handled_action: IntendedAction | None = None
        if isinstance(packet, HeartbeatPacket):
            self._last_heartbeat_at = now
            source = f"{endpoint[0]}:{endpoint[1]}" if endpoint is not None else "unknown"
            LOGGER.info(
                "[WSJTX] heartbeat instance=%s schema=%d version=%s endpoint=%s",
                packet.header.instance_id,
                packet.header.schema,
                packet.version,
                source,
            )
            self.wsjtx_revision = packet.revision
            self._display_revisions = {
                name: item for name, item in self._display_revisions.items() if item[0] >= now
            }
            self._display_revisions[packet.header.instance_id] = (now + timedelta(seconds=35), packet.revision)
            self.ap1_controls_available = "AP1" in packet.revision.upper()
            LOGGER.info("[WSJTX] revision=%s", packet.revision)
            LOGGER.info("[WSJTX] AP1 controls available=%s", str(self.ap1_controls_available).lower())
            if self._attenuation_query_instance_id and self._attenuation_query_instance_id != packet.header.instance_id:
                self.invalidate_tx_audio_attenuation_state("WSJT-X instance changed")
            if self.ap1_controls_available:
                self._query_tx_audio_attenuation_if_needed(packet.header.instance_id, now)
            else:
                self.invalidate_tx_audio_attenuation_state("AP1 is unavailable")
            session = current_logging_session()
            if session is not None:
                session.context.wsjtx_version = packet.version
                session.context.wsjtx_schema = packet.header.schema
                session.context.wsjtx_instance = packet.header.instance_id
                session.context.wsjtx_endpoint = source
                session.context.wsjtx_revision = packet.revision
                session.context.ap1_controls_available = self.ap1_controls_available
        elif isinstance(packet, TxAudioAttenuationStatePacket):
            if self._tx_audio_attenuation_deadline and now > self._tx_audio_attenuation_deadline:
                applying = self._pending_ftx1_profile_apply
                self._expire_tx_audio_attenuation_request(now)
                if applying:
                    return None
            applying = self._pending_ftx1_profile_apply
            if applying or self._ft8_step or (getattr(self.control, "armed", False) and self._ft8_control_available()):
                instance = applying.instance_id if applying else self.status.instance_id
                if (packet.header.instance_id != instance or (isinstance(self.control, WsjtxUdpControl)
                        and not self.control.accepts_endpoint(instance, endpoint))):
                    return None
            self._observe_tx_audio_attenuation(packet.attenuation, now)
            self._finish_pending_ftx1_profile_apply(now)
            self._complete_pending_ftx1_band_change(now)
        elif isinstance(packet, TuneStatePacket):
            self._observe_atu100_tune_state(packet, now)
        elif isinstance(packet, StatusPacket):
            if packet.transmitting or packet.tx_enabled:
                self._pending_profile_save = None
            if packet.transmitting:
                self._pending_alc_profile_band = None
            if (self.status.dial_frequency, self.status.mode, self.status.instance_id) != (
                    packet.dial_frequency, packet.mode, packet.header.instance_id):
                self._pending_profile_save = None
                self._pending_alc_profile_band = None
                if self.status.instance_id:
                    self.engine.clear_candidates()
                    self.engine.invalidate_instance_decodes(self.status.instance_id, reason="CONTEXT_CHANGED")
                self.tx_recorder.finish(now, "interrupted")
                self.last_live_decode = self.tx_trace = None
                if self.engine.dx.notice and self.engine.dx.notice[0] == "local":
                    self.engine.dx.notice = None
                self._pause_protected_audio()
                self._ft8_step = None
                self._ft8_setpoint = None
                self._alc_low_run = (None, 0)
                self._alc_recovery = None
                if self._hamlib_tx_active:
                    self._tx_dial = None
            if self.config.autocq_enabled:
                if self.cq.pending_slot and (
                    packet.header.instance_id != self.status.instance_id or packet.mode != "FT8"
                    or packet.dial_frequency != self.status.dial_frequency or packet.tx_watchdog
                    or packet.de_call.upper() != self.config.local_callsign.upper()
                ):
                    self.fail_safe_disarm("cq_context_changed", "cq_watchdog")
                    return None
                self.cq.update_status(packet, now)
            if self.tx_trace:
                self.tx_trace.observe(packet, now)
            was_transmitting = self.status.transmitting
            if was_transmitting and not packet.transmitting:
                self._rotation_rx_ready_at = now + timedelta(seconds=2)
            period = _tr_period_seconds(packet.tr_period)
            self.status = WsjtxStatus(
                instance_id=packet.header.instance_id,
                dial_frequency=packet.dial_frequency,
                mode=packet.mode,
                dx_call=packet.dx_call,
                tx_enabled=packet.tx_enabled,
                transmitting=packet.transmitting,
                tx_df=packet.tx_df,
                tx_message=packet.tx_message,
                period=period,
                local_grid=packet.de_grid,
            )
            if (self.stop_wait_instance and packet.header.instance_id == self.stop_wait_instance
                    and not packet.transmitting and not packet.tx_enabled
                    and self.control.accepts_endpoint(packet.header.instance_id, endpoint)):
                LOGGER.info("[CONTROL] WSJT-X RX observed after operator stop")
                self.stop_wait_instance = ""
            self.tx_recorder.sample(self, now)
            if (getattr(self.control, "armed", False) and self._on_swr_excluded_band()
                    and self._swr_recovery is None and not (
                        dial and dial.source == "arm" and packet.dial_frequency == dial.origin_hz
                        and not packet.tx_enabled and not packet.transmitting)):
                self.arm_failure = "Bande exclue pour ROS élevé. Vérifie l’antenne ou choisis une autre bande."
                self.operator_stop("swr_excluded_band", "status_guard")
                return None
            if self.config.autocq_enabled and getattr(self.control, "armed", False) and not self._primary_ft8():
                # Allow RX on the old dial only while the explicit start QSY is being confirmed.
                starting = dial and dial.source == "arm" and not packet.tx_enabled and not packet.transmitting
                if not starting:
                    self._stop_off_primary()
                    return None
            self.station_locator_cache.note(packet.dx_call, packet.dx_grid)
            band = BandResolver().resolve(packet.dial_frequency) or "unknown"
            self.history_event("visit", band, self.config.allowed_auto_hop_bands)
            self.opportunities.ensure_context(band, packet.mode or "unknown", now)
            self.engine.invalidate_pending_context(packet.header.instance_id, band, packet.mode or "unknown")
            session = current_logging_session()
            if session is not None:
                session.context.band = band
                session.context.mode = packet.mode or "unknown"
            self._handle_wsjtx_tx_watchdog(packet, now)
            self._observe_finalization_status(packet, now, was_transmitting)
            self._observe_adaptive_status(packet, now)
            self._confirm_dial_frequency(packet, now)
            self._observe_manual_band_change(packet, now)
            self._observe_forced_band_hop_status(now)
            if was_transmitting != packet.transmitting:
                LOGGER.info("[WSJTX] transmitting=%s -> %s", was_transmitting, packet.transmitting)
            LOGGER.info(
                "[STATUS] %d Hz %s DX=%s TX=%s transmitting=%s TX_DF=%d engine_state=%s",
                packet.dial_frequency,
                packet.mode,
                packet.dx_call or "-",
                "on" if packet.tx_enabled else "off",
                "yes" if packet.transmitting else "no",
                packet.tx_df,
                self.engine.state.session.state.name,
            )
            if self._status_confirms_reply(packet):
                if self.engine.state.session.state is QsoState.DIRECT_REPLY_SENT:
                    self.engine.state.confirm_direct_reply(now)
                    self.engine.confirm_direct_reply(packet.dx_call)
                else:
                    self.engine.state.confirm_reply(now)
                LOGGER.info("[ENGINE] QSO active remote=%s", self.engine.state.session.remote_callsign)
        elif isinstance(packet, DecodePacket):
            live_context = self._decode_matches_status(packet, endpoint)
            if not live_context:
                self.decode_feedback = ("Décodage hors du mode ou de la session en cours", "")
            elif self.config.autocq_enabled and getattr(self.control, "armed", False):
                self.cq.listen(packet, now)
            # Keep a credible occupied tone as a veto even when its DT is invalid.
            if live_context and not packet.usable_offsets:
                self.decode_feedback = ("Décalage DT ou DF invalide", "")
                live_context = False
            # Rare replies and direct preemption can send from _handle_decode
            # before the normal decision loop. Drop decodes during the stop.
            if (live_context and not getattr(self.control, "profile_pending", False) and not self.ptt_unconfirmed
                    and not self._on_swr_excluded_band() and not self._swr_recovery
                    and not self._hamlib_swr_fault_latched and not self.manual_swr_active
                    and self._pending_dial_frequency is None and self._pending_atu100_tune is None
                    and self._pending_watchdog_halt is None
                    and (self._watchdog_resume_at is None or now >= self._watchdog_resume_at)):
                self._handle_decode(packet, now, endpoint)
        elif isinstance(packet, ClearPacket):
            self.cq.reset_listening(now)
            instance_id = packet.header.instance_id
            self._clear_epochs[instance_id] = self._clear_epochs.get(instance_id, 0) + 1
            self.engine.invalidate_instance_decodes(instance_id)
            LOGGER.info("[WSJTX] Clear instance=%s window=%s", instance_id, packet.window)
        elif isinstance(packet, QsoLoggedPacket) and packet.has_contact_identity:
            LOGGER.info(
                "[QSO id=%s] QSOLogged station=%s frequency=%d mode=%s instance=%s",
                self.engine.state.session.qso_id or "-",
                packet.dx_call,
                packet.tx_frequency,
                packet.mode,
                packet.header.instance_id,
            )
            if not self.status.instance_id or packet.header.instance_id == self.status.instance_id:
                self.history_event("logged", packet)
                self.session_diagnostics.note_reports(packet)
                logged_call = packet.dx_call.strip().upper()
                if logged_call in self.engine.session_priorities:
                    self.engine.session_priorities.remove(logged_call)
            if self.worked_service is not None:
                self.worked_service.record_qso_logged(packet)
            if BandResolver().resolve(packet.tx_frequency) == self.opportunities.band:
                self.opportunities.mark_worked(packet.dx_call)
            if self._matches_live_log(packet, endpoint, now):
                self._observe_live_log(packet, now)
            else:
                LOGGER.debug("[FINALIZE] QSOLogged outside active exchange remote=%s", packet.dx_call)

        if (self._watchdog_resume_at and self._pending_watchdog_halt is None
                and isinstance(packet, StatusPacket) and (packet.tx_enabled or packet.transmitting)
                and getattr(self.control, "armed", False)):
            self.operator_stop("unexpected_tx_after_watchdog", "watchdog_rx_guard")
            self.last_qso_notice = "SAFETY FAULT - TX restarted after watchdog stop"
            return None
        self._poll_watchdog_halt_confirmation(now, packet)
        if isinstance(packet, StatusPacket) and self._watchdog_dial is not None:
            self._observe_watchdog_dial(packet, now)
        if self._paused_audio is not None:
            self._observe_paused_audio(packet, endpoint, now)

        remote_before_expiry = self.engine.state.session.remote_callsign
        if self.engine.state.expire_direct_reply(
            now,
            self.config.direct_reply_confirmation_timeout_seconds,
        ):
            self.engine.retain_unconfirmed_direct_reply(remote_before_expiry, now)
            self.note_adaptive_failure(remote_before_expiry, AttemptOutcome.NO_RESPONSE, now)
        remote_before_expiry = self.engine.state.session.remote_callsign
        if self.engine.state.expire_reply_confirmation(
            now,
            self.config.direct_reply_confirmation_timeout_seconds,
        ):
            self.note_adaptive_failure(remote_before_expiry, AttemptOutcome.NO_RESPONSE, now)
        self._maintain_qso_lifecycle(now, tx_status=isinstance(packet, StatusPacket) and packet.transmitting)
        if not self.manual_swr_active:
            self._poll_hamlib_meters(now)
        self._run_swr_recovery(now)
        final_state = self.finalization.state
        if self.finalization.expire(now) and final_state is not None and not final_state.tx_completed:
            LOGGER.error(
                "[FINALIZE] local terminal TX missing remote=%s wsjtx_tx_enabled=%s engine_state=%s qso_logged=%s",
                final_state.remote_callsign,
                self.status.tx_enabled,
                self.engine.state.session.state.name,
                final_state.qso_logged,
            )
            self._release_missing_final(final_state, now, "final TX timeout")
        if self._finish_requested_stop():
            self._expire_tx_audio_attenuation_request(now)
            return None
        if self._pending_watchdog_halt:
            return None
        if self._watchdog_resume_at is not None:
            if now < self._watchdog_resume_at:
                return None
            self._watchdog_resume_at = None
        if self.cq.pending_slot:
            check = self.cq.check(now, self.config.local_callsign)
            if check == "idle":
                self.history_event("cq_event", self.status.dial_frequency, self.cq.last_tx_slot)
            if check == "fault":
                self.arm_failure = "CQ non confirmé par AP1. Vérifie le poste avant de réarmer."
                self.fail_safe_disarm("cq_unconfirmed", "cq_watchdog")
                return None
            if check == "hold":
                return None
        self._expire_dial_frequency_request(now)
        self._expire_tx_audio_attenuation_request(now)
        self._query_tx_audio_attenuation_if_needed(self._attenuation_query_instance_id, now)
        self._complete_pending_ftx1_band_change(now)
        if self._learning_skip_deadline:
            self._resume_after_drive_failure(now)
            return None
        if getattr(self.control, "profile_pending", False) or self.ptt_unconfirmed:
            return None
        if self._pending_atu100_tune:
            return None
        if self._outside_rotation_window(now):
            if not self._qso_in_progress():
                if not self._waiting_window:
                    self._waiting_window = True
                    self.engine.clear_candidates()
                    if self.status.instance_id:
                        self.engine.invalidate_instance_decodes(self.status.instance_id)
                self._run_forced_band_hop(now)
            return None
        self._waiting_window = False
        if self._hunt_active:
            self._run_hunt(now)
        elif not self._run_dx_watch(now):
            if not self.engine.dx.active:
                if self._unconfirmed_dxcc_follow_enabled:
                    self._run_unconfirmed_dxcc_watch(now)
                else:
                    self._run_reply_rare_watch(now)
            self._run_forced_band_hop(now)
            if self._pending_watchdog_halt is None and not self._band_transition_pending():
                self._run_adaptive(now)
        if (
            self._pending_watchdog_halt is not None
            or self._band_transition_pending()
            or self.pending_tx_audio_attenuation is not None
            or self._swr_recovery is not None
            or self._on_swr_excluded_band() or self._hamlib_swr_fault_latched or self.manual_swr_active
        ):
            action = None
        elif self._rotation_settling(now) and (
            self._forced_band_hop_pending_band or self.adaptive_state is AdaptiveState.BAND_HOP_PENDING
        ):
            action = None
        elif self.finalization.active:
            LOGGER.debug("[FINALIZE] candidate selection held until final TX and grace complete")
            action = None
        elif self._band_resume_at is not None and now < self._band_resume_at:
            action = None
        else:
            if self._band_resume_band is not None:
                LOGGER.info("[BAND-HOP] Resuming Autopilot on %s", self._band_resume_band)
                self._band_resume_band = None
            self._band_resume_at = None
            mix = self.config.autocq_enabled and self.config.cq_mode == "mix"
            direct_only = self._cq_direct_only or (not mix and self._cq_turn(now))
            action = self.engine.decide(now, direct_only=True) if direct_only else self.engine.decide(now)
            if action is None and (direct_only or mix) and packet is None:
                self._try_cq(now)
        if action is not None:
            self.cq.clear_block()
            LOGGER.info(
                "[RUNTIME] requesting control action station=%s kind=%s implementation=%s armed=%s",
                action.station,
                action.kind.name,
                type(self.control).__name__,
                getattr(self.control, "armed", False),
            )
            self._execute_action(action, now)
        self._update_diagnostic_context(now)
        session = self.engine.state.session
        LOGGER.debug("[ENGINE] state=%s remote=%s", session.state.name, session.remote_callsign or "-")
        return action or handled_action

    def _matches_live_log(self, packet: QsoLoggedPacket, endpoint: Endpoint | None, now: datetime) -> bool:
        """A contact belongs in history even if it cannot complete this exchange."""
        instance = packet.header.instance_id
        if not self.engine.state.matches_remote(packet.dx_call, instance):
            return False
        if self.status.instance_id and self.status.instance_id != instance:
            return False
        if isinstance(self.control, WsjtxUdpControl) and (
            endpoint is None or not self.control.accepts_endpoint(instance, endpoint)
        ):
            return False
        session = self.engine.state.session
        if packet.my_call.strip() and packet.my_call.strip().upper() != session.local_callsign:
            return False
        if session.mode and packet.mode.strip().upper() != session.mode:
            return False
        # QSOLogged includes the TX audio offset, whereas the session stores the dial.
        dial = session.frequency or self.status.dial_frequency
        if dial:
            bands = BandResolver()
            band = bands.resolve(dial)
            if not band or bands.resolve(packet.tx_frequency) != band:
                return False
        # Allow one T/R interval for slot rounding. A delayed log can still be
        # received much later, so compare its end against the exchange start.
        def utc(value: datetime) -> datetime:
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

        tolerance = timedelta(seconds=session.period or self.status.period or 15)
        end = utc(packet.time_off)
        return (end - utc(now) <= tolerance
                and (session.started_at is None or utc(session.started_at) - end <= tolerance))

    def _observe_live_log(self, packet: QsoLoggedPacket, now: datetime) -> None:
        self._adaptive_success()
        if self.finalization.note_qso_logged(packet.dx_call, packet.header.instance_id):
            LOGGER.info(
                "[FINALIZE] QSOLogged retained remote=%s waiting local TX",
                packet.dx_call,
            )
        elif (
            self.status.transmitting
            and self.finalization.begin_qso_logged_hold(
                packet.dx_call,
                packet.header.instance_id,
                self.status.mode or packet.mode,
                self.status.dial_frequency,
                self.status.period or 15,
                now,
            )
        ):
            LOGGER.info(
                "[FINALIZE] QSOLogged retained remote=%s current transmission still active",
                packet.dx_call,
            )
        elif self.engine.complete_qso(packet.dx_call, packet.header.instance_id, "QSOLogged received"):
            self.note_qso_completed(packet.dx_call)
            self._log_ready_for_next_qso()

    def _decode_matches_status(self, packet: DecodePacket, endpoint: Endpoint | None) -> bool:
        if not self.status.instance_id:
            return True
        if packet.header.instance_id != self.status.instance_id or self._automation_mode(packet.mode) != self.status.mode:
            return False
        return not isinstance(self.control, WsjtxUdpControl) or (
            endpoint is not None and self.control.accepts_endpoint(packet.header.instance_id, endpoint)
        )

    def _on_swr_excluded_band(self) -> bool:
        dial = self.status.dial_frequency
        return bool(self._swr_excluded_bands and dial and BandResolver().resolve(dial) in self._swr_excluded_bands)

    def _primary_ft8(self) -> bool:
        return self.status.mode == "FT8" and self.status.dial_frequency in PRIMARY_FT8_DIALS.values()

    def _confirm_cq_dial(self) -> bool:
        """Check the live dial for every CQ-mode transmission, including Reply."""
        if not self.config.autocq_enabled:
            return True
        if not getattr(self.control, "armed", False):
            return False
        read_dial = getattr(getattr(self.ftx1_band_drive, "cat", None), "read_frequency", None)
        try:
            if self._primary_ft8() and (not callable(read_dial) or read_dial() == self.status.dial_frequency):
                return True
        except (OSError, ValueError, OverflowError):
            LOGGER.warning("[CQ] CAT dial unavailable")
        self._stop_off_primary()
        return False

    def _stop_off_primary(self) -> None:
        self.arm_failure = "CQ limité aux fréquences principales FT8. Choisis une bande de départ avant de réarmer."
        self.engine.clear_candidates()
        self.engine.invalidate_instance_decodes(self.status.instance_id)
        self.fail_safe_disarm("cq_not_primary_ft8", "cq_frequency_guard")

    @property
    def _cq_direct_only(self) -> bool:
        """A user-started hunt takes over. Background spots never do."""
        return (self.config.autocq_enabled and self.config.cq_mode == "cq"
                and not self._hunt_active and not self.engine.dx.running)

    def _cq_turn(self, now: datetime) -> bool:
        if (not self.config.autocq_enabled or self.config.cq_mode not in ("cq", "alternate", "mix")
                or self._hunt_active or self.engine.dx.active or self.status.mode != "FT8"):
            return False
        if self.config.cq_mode == "mix":
            return not self.engine.mix_waiting(now)
        if self._cq_direct_only:
            return True
        return not self.engine.dx_local_priority(now) and self.cq.reserves_alternate(now.timestamp())

    def _rotate_busy_cq(self, now: datetime, slot: int) -> None:
        since = self.cq.blocked_since
        if (since is None or self.cq.blocked_last != slot or slot - since < 120
                or not (self._timed_band_hopping_enabled() or self.config.automatic_band_hopping_enabled)
                or self._forced_band_hop_pending_band or not self._forced_band_hop_safe()):
            return
        target = self._next_forced_band_hop_band(now)
        if not target or target == self._blocked_alc_band:
            return
        if not self._confirm_cq_dial():
            return
        frequency = self._band_frequency(target, "FT8")
        if frequency and self._request_band_change(target, frequency, now, "forced"):
            LOGGER.info("[CQ] No usable TX DF for %d s, rotating to %s", slot - since, target)
            self.cq.clear_block()
            self.cq.notice = "CQ · changement de bande"

    def _cq_inhibit(self, now: datetime) -> str:
        """Same instantaneous inhibit reason for the operator and the CQ decision."""
        stamp = now.timestamp()
        if (self._hamlib_tx_active or self._hamlib_swr_fault_latched or self._swr_recovery
                or self._pending_watchdog_halt or self.ptt_unconfirmed or getattr(self.control, "profile_pending", False)):
            return "Protection du poste"
        status = self.cq.status
        if (self._last_heartbeat_at is None or not 0 <= (now - self._last_heartbeat_at).total_seconds() <= 35
                or not status or status.mode != "FT8" or status.tx_mode != "FT8" or status.special_operation_mode
                or status.tx_watchdog or status.tx_enabled or status.transmitting
                or status.de_call.upper() != self.config.local_callsign.upper()
                or status.header.instance_id != self.status.instance_id or status.dial_frequency != self.status.dial_frequency
                or not 0 <= stamp - self.cq.status_at <= 20):
            return "AP1 indisponible ou occupé"
        if status.decoding:
            return "Décodage en cours"
        band = BandResolver().resolve(status.dial_frequency)
        if (not band or band in self._swr_excluded_bands or status.dial_frequency != self._band_frequency(band, "FT8")
                or self._blocked_alc_band == band):
            return "Bande indisponible"
        return ""

    def _try_cq(self, now: datetime) -> None:
        stamp = now.timestamp()
        slot = int(stamp // 15) * 15
        if (not self.cq.on_parity(slot) or slot < self.cq.next_at or self._qso_in_progress()
                or self.stop_after_qso or not isinstance(self.control, WsjtxUdpControl) or not self.control.armed
                or not self.config.autocall_enabled or self._band_transition_pending()
                or self._outside_rotation_window(now) or self.engine.direct_waiting(now)
                or self._rotation_settling(now) or self._hunt_active or self.engine.dx.active):
            return
        if stamp - slot >= 0.8:
            if slot not in self.cq.outcomes and stamp - slot < 2 and self._cq_turn(now):
                self.cq.record(slot, "Décision trop tardive")
            return
        if not self._cq_turn(now):
            if self.config.cq_mode == "mix":
                self.cq.record(slot, "Collecte des décodages")
            return
        if reason := self._cq_inhibit(now):
            self.cq.record(slot, reason)
            return
        status = self.cq.status
        assert status is not None
        audio = self.cq.channel(stamp, self.config.cq_free_audio, alternate=self.config.cq_mode == "alternate")
        if audio is None:
            self.cq.record(slot, self.cq.notice)
            if self.cq.last_wait_slot != slot:
                self.cq.last_wait_slot = slot
                LOGGER.info(
                    "[CQ] wait dial=%d slot=%d periods=%d tones=%d reason=%s",
                    status.dial_frequency, slot, len(self.cq.periods), len(self.cq.heard), self.cq.notice,
                )
                self._rotate_busy_cq(now, slot)
            return
        if not self._confirm_cq_dial():
            return
        sent = self.control.send_cq_once(self.status.instance_id, status.dial_frequency, audio, slot, now)
        self.tx_trace = TxTrace(now, "CQ", self.status.instance_id, status.dial_frequency,
                                ActionOutcome.SENT if sent else ActionOutcome.FAILED)
        self.tx_recorder.start(self.tx_trace, "cq")
        if not sent:
            self.arm_failure = "CQ non confirmé par AP1. Vérifie le poste avant de réarmer."
            self.fail_safe_disarm("cq_send_failed", "cq_once")
            return
        self.engine.clear_candidates()
        self.cq.requested(slot, audio, self.config.cq_mode == "alternate")
        sequence = self.cq.occupancy(stamp)[(slot // 15) % 2] if self.config.cq_free_audio else self.cq.heard
        nearest = min(sequence or self.cq.heard, key=lambda tone: abs(tone - audio))
        LOGGER.info(
            "[CQ] dial=%d previous=%d selected=%d nearest=%d clearance=%d periods=%d parity=%s attempt=%d/%d next_slot=%d",
            status.dial_frequency, status.tx_df, audio, nearest, abs(nearest - audio), len(self.cq.periods),
            "odd" if slot % 30 else "even", self.cq.attempts, self.cq.series_limit, self.cq.next_at,
        )

    def _observe_candidate(self, event: DecodeEvent, now: datetime, **options) -> Candidate | None:
        # Snapshot this decode before the window closes or another station is promoted.
        self.engine.last_observation = None
        candidate = self.engine.observe(event, now, **options)
        decision = self.engine.last_observation
        if candidate is not None:
            self.decode_feedback = ("Candidat · score {} · sélection en attente", str(candidate.score))
        elif decision is not None and decision.station == event.parsed.sender:
            if decision.kind.name == "CANDIDATE_REFUSED":
                self.decode_feedback = ("Écarté · {}", decision.reason)
            elif decision.kind.name == "PENDING_DIRECT_ADDED":
                self.decode_feedback = ("Appel direct en attente", "")
        return candidate

    def _handle_decode(
        self,
        packet: DecodePacket,
        now: datetime,
        endpoint: Endpoint | None,
    ) -> Candidate | None:
        self.decode_feedback = ("Échange en cours ou sans réponse possible", "")
        LOGGER.info(
            "[DECODE] %+d %+.1f %d %s",
            packet.snr,
            packet.delta_time,
            packet.delta_frequency,
            packet.message,
        )
        dx = self.engine.dx
        if dx.running and (packet.header.instance_id != self.status.instance_id or self._band_transition_pending()):
            return None
        mode = self._automation_mode(packet.mode)
        if packet.is_new and mode is not None:
            self.engine.note_decode_arrival(
                (packet.header.instance_id, packet.decode_time, mode),
                now,
            )
        if not packet.is_new:
            self.decode_feedback = ("Décodage rejoué", "")
            LOGGER.info("[ENGINE] type=ignored reason=replayed decode text=%s", packet.message)
            return None
        if packet.low_confidence:
            self.decode_feedback = ("Décodage incertain", "")
            LOGGER.info("[ENGINE] type=ignored reason=low confidence text=%s", packet.message)
            self._log_rejected_direct_packet(packet, "LOW_CONFIDENCE")
            return None
        if packet.off_air:
            self.decode_feedback = ("Enregistrement hors antenne", "")
            LOGGER.info("[ENGINE] type=ignored reason=off-air Decode text=%s", packet.message)
            self._log_rejected_direct_packet(packet, "OFF_AIR")
            return None

        if mode is None:
            self.decode_feedback = ("Mode non pris en charge", "")
            LOGGER.info(
                "[ENGINE] type=ignored reason=unsupported mode decode_mode=%r status_mode=%r text=%s",
                packet.mode,
                self.status.mode,
                packet.message,
            )
            return None
        if packet.header.instance_id == self.status.instance_id and self.status.mode == mode:
            self.last_live_decode = now
        parsed = parse_ft8_message(packet.message)
        if parsed is None:
            self.decode_feedback = ("Message libre ou ambigu", "")
            LOGGER.info("[ENGINE] type=ignored reason=ambiguous/free-text text=%s", packet.message)
            return None

        if packet.is_new and not packet.low_confidence and not packet.off_air and self.status.dial_frequency:
            heard_band = BandResolver().resolve(self.status.dial_frequency)
            if heard_band is not None:
                self.band_activity.note(heard_band, parsed.sender, now)
                self.history_event("heard", heard_band, mode, parsed.sender, now)

        if parsed.kind in {MessageKind.CQ, MessageKind.QRZ}:
            detected_type = parsed.kind.name
        elif parsed.is_addressed_to(self.config.local_callsign):
            detected_type = "direct call"
        else:
            detected_type = "exchange"
        LOGGER.info(
            "[ENGINE] parsed type=%s sender=%s text=%s decode_mode=%r mode=%s",
            detected_type,
            parsed.sender,
            parsed.raw,
            packet.mode,
            mode,
        )
        identity = (
            f"{packet.header.instance_id}|{packet.decode_time.isoformat()}|"
            f"{packet.delta_frequency}|{packet.message}"
        )
        event = DecodeEvent(
            parsed=parsed,
            observed_at=now,
            mode=mode,
            snr=packet.snr,
            frequency=self.status.dial_frequency,
            period=self.status.period,
            unique_id=identity,
            original=OriginalDecode(
                instance_id=packet.header.instance_id,
                schema=packet.header.schema,
                decode_time=packet.decode_time,
                snr=packet.snr,
                delta_time=packet.delta_time,
                delta_frequency=packet.delta_frequency,
                mode=packet.mode,
                message=packet.message,
                low_confidence=packet.low_confidence,
                is_new=packet.is_new,
                source_endpoint=endpoint,
                clear_epoch=self._clear_epochs.get(packet.header.instance_id, 0),
                off_air=packet.off_air,
            ),
        )
        local_callsign = self.config.local_callsign.upper()
        dual_rr73_to_local = (
            parsed.rr73_addressee is not None
            and parsed.terminal_addressed_to(local_callsign)
        )
        # Expiry runs after packet processing. A late terminal decode must not
        # renew the deadline or replace a terminal transmission still in flight.
        final_state = self.finalization.state
        if final_state and parsed.sender == final_state.remote_callsign:
            retry = dual_rr73_to_local or (
                parsed.kind in {MessageKind.RRR, MessageKind.RR73} and parsed.is_addressed_to(local_callsign)
            )
            awaiting_rx = final_state.tx_confirmed and not final_state.tx_completed
            if retry and (now >= final_state.deadline or awaiting_rx):
                return None
            if awaiting_rx and parsed.kind is MessageKind.SEVENTY_THREE and parsed.is_addressed_to(local_callsign):
                return None
        if dual_rr73_to_local:
            session = self.engine.state.session
            if (
                session.state is not QsoState.IDLE
                and session.remote_callsign is not None
                and session.remote_callsign.upper() == parsed.sender.upper()
            ):
                terminal_event = replace(
                    event,
                    parsed=ParsedMessage(
                        parsed.raw,
                        MessageKind.RR73,
                        parsed.sender,
                        local_callsign,
                        grid=parsed.grid,
                        report=parsed.report,
                    ),
                )
                if self.finalization.matches_retry(terminal_event):
                    self.finalization.advance_terminal(terminal_event, now)
                else:
                    self.finalization.begin(terminal_event, now)
                self.engine.observe(terminal_event, now)
                self.last_qso_notice = f"QSO complete - final confirmation {parsed.sender}"
                LOGGER.info(
                    "[FINALIZE] dual RR73 accepted remote=%s other=%s",
                    parsed.sender,
                    parsed.addressee,
                )
                return None
        self.engine.note_station_working_other(event)
        if parsed.kind is MessageKind.SEVENTY_THREE and self.finalization.state is not None:
            if (parsed.sender == self.finalization.state.remote_callsign
                    and parsed.is_addressed_to(self.config.local_callsign)):
                self.finalization.close("remote 73 received")
                self.last_qso_notice = ""
        if parsed.kind in {MessageKind.RRR, MessageKind.RR73} and parsed.is_addressed_to(self.config.local_callsign):
            session = self.engine.state.session
            terminal_progress = (
                final_state is not None
                and final_state.last_terminal_kind is MessageKind.RRR
                and parsed.kind is MessageKind.RR73
                and session.state is not QsoState.IDLE
                and session.remote_callsign == parsed.sender
            )
            if terminal_progress:
                self.finalization.advance_terminal(event, now)
            elif self.finalization.matches_retry(event):
                session = self.engine.state.session
                if self.finalization.same_terminal_period(event):
                    LOGGER.info(
                        "[FINALIZE] duplicate terminal Decode ignored remote=%s type=%s",
                        parsed.sender,
                        parsed.kind.name,
                    )
                    return None
                new_qso_active = (
                    session.state is not QsoState.IDLE
                    and (
                        session.remote_callsign not in {None, parsed.sender}
                        or (
                            final_state is not None
                            and session.reply_sent_at is not None
                            and session.reply_sent_at > final_state.started_at
                        )
                    )
                )
                if new_qso_active:
                    LOGGER.info(
                        "[FINALIZE] old terminal retry ignored remote=%s active_remote=%s state=%s",
                        parsed.sender,
                        session.remote_callsign,
                        session.state.name,
                    )
                    return None
                LOGGER.info(
                    "[FINALIZE] repeated terminal message remote=%s type=%s",
                    parsed.sender,
                    parsed.kind.name,
                )
                if not self.finalization.can_retry():
                    LOGGER.info("[FINALIZE] retry limit reached remote=%s", parsed.sender)
                    # Keep the existing deadline. Dropping the tracker here
                    # stranded WAITING_FINAL_TX forever. Do not extend it.
                    return
                if (self.status.transmitting or self.status.tx_enabled or self.pending_tx_audio_attenuation is not None
                        or (self.status.dx_call and self.status.dx_call.upper() != parsed.sender)):
                    LOGGER.info("[FINALIZE] retry skipped while WSJT-X busy or target changed remote=%s", parsed.sender)
                    return None
                if (event.original is not None and self._confirm_cq_dial()
                        and self.control.retry_final(event.original, "repeated terminal message")):
                    count = self.finalization.record_retry(event, now)
                    self.last_qso_notice = (
                        f"{parsed.sender} repeats {parsed.kind.name}; retransmission 73 "
                        f"{count}/{self.config.max_final_retries}"
                    )
                    if count >= self.config.max_final_retries:
                        LOGGER.info("[FINALIZE] retry limit reached remote=%s", parsed.sender)
                return None
            if not terminal_progress and session.state is not QsoState.IDLE and session.remote_callsign == parsed.sender:
                if self.finalization.begin(event, now):
                    self.last_qso_notice = f"QSO complete - final confirmation {parsed.sender}"
        accepting = not self.stop_after_qso and not self._outside_rotation_window(now)
        if (accepting and not self.engine.dx.active and self.config.cq_mode != "mix" and not self._cq_turn(now)
                and not self.cq.pending_slot and self._try_rare_reply_from_decode(event, now)):
            return None
        remote_cq = self.engine.remote_cq_during_attempt(event, now)
        if remote_cq is not None:
            session = self.engine.state.session
            if remote_cq == "tolerated":
                self.last_qso_notice = (
                    f"Remote CQ {parsed.sender}: {session.remote_cq_count}/"
                    f"{self.config.max_remote_cq_during_attempt}"
                )
                return None
            if remote_cq == "ignored":
                return None
            self.last_qso_notice = f"QSO abandoned - {parsed.sender} returned to CQ; searching candidates"
            halt_failed = False
            if self.status.tx_enabled and self.status.dx_call.upper() == parsed.sender.upper():
                halted = self._halt_tx(event.original.instance_id, "remote returned to CQ")
                if not halted and not isinstance(self.control, DryRunControl):
                    self._disarm_control("halt_tx_failed_remote_cq", "AutopilotRuntime._handle_decode")
                    self.last_qso_notice = f"SAFETY FAULT - HaltTx failed ({parsed.sender})"
                    halt_failed = True
            if not halt_failed:
                self.engine.abort_qso(
                    "remote returned to CQ",
                    now,
                    self.config.remote_returned_to_cq_cooldown_seconds,
                    CooldownKind.REMOTE_RETURNED_TO_CQ,
                    preserve_candidates=True,
                )
                self.opportunities.mark_unavailable(parsed.sender, now, self.config.remote_returned_to_cq_cooldown_seconds)
            return None
        abandoned = self.engine.remote_engaged_other(event, now)
        if abandoned is not None:
            remote, other = abandoned
            self.last_qso_notice = f"QSO abandoned - {remote} is working {other}; searching candidates"
            halt_failed = False
            if self.status.tx_enabled and self.status.dx_call.upper() == remote.upper():
                halt_result = self._request_halt_tx(event.original.instance_id, "remote engaged another station")
                halted = halt_result.radio_ok and halt_result.wsjtx_ok
                if not halted and halt_result.wsjtx_ok and not isinstance(self.control, DryRunControl):
                    self._pending_watchdog_halt = PendingWatchdogHalt(
                        event.original.instance_id,
                        remote,
                        now + _WATCHDOG_HALT_CONFIRM_TIMEOUT,
                        "halt_tx_unconfirmed_remote_busy",
                        "AutopilotRuntime._poll_watchdog_halt_confirmation",
                        "REMOTE-BUSY",
                    )
                    halted = True
                    LOGGER.warning(
                        "[REMOTE-BUSY] HaltTx sent; waiting %.1f s for WSJT-X RX confirmation remote=%s",
                        _WATCHDOG_HALT_CONFIRM_TIMEOUT.total_seconds(),
                        remote,
                    )
                if not halted and not isinstance(self.control, DryRunControl):
                    self._disarm_control("halt_tx_failed_remote_busy", "AutopilotRuntime._handle_decode")
                    self.last_qso_notice = f"SAFETY FAULT - HaltTx failed ({remote})"
                    halt_failed = True
            if halt_failed:
                return None
            self.engine.abort_qso(
                f"working {other}",
                now,
                self.config.remote_busy_cooldown_seconds,
                CooldownKind.REMOTE_BUSY_OTHER_QSO,
                preserve_candidates=True,
            )
            self.opportunities.mark_unavailable(remote, now, self.config.remote_busy_cooldown_seconds)
        direct_to_local = parsed.is_addressed_to(self.config.local_callsign) and parsed.kind in {
            MessageKind.DIRECTED,
            MessageKind.REPORT,
            MessageKind.R_REPORT,
        }
        if self.finalization.active and direct_to_local:
            self.decode_feedback = ("Fin du QSO précédent en cours", "")
            self.engine.queue_pending_direct(event, now, "finalization hold")
            return None
        if not accepting and (self.engine.state.session.state is QsoState.IDLE
                              or parsed.sender != self.engine.state.session.remote_callsign):
            return None
        if accepting and direct_to_local and self._can_preempt_unanswered_cq_attempt(event):
            candidate = self._observe_candidate(event, now, allow_direct_during_attempt=True)
            if candidate is None:
                return None
            previous_remote = self.engine.state.session.remote_callsign or "unknown"
            if not self._halt_tx(self.status.instance_id, "direct caller preempts unanswered CQ attempt"):
                self._disarm_control("halt_tx_failed_direct_preemption", "AutopilotRuntime._handle_decode")
                self.engine.clear_candidates()
                self.engine.queue_pending_direct(event, now, "HaltTx failed during direct preemption")
                self.last_qso_notice = f"SAFETY FAULT - HaltTx failed ({previous_remote})"
                return None
            self.engine.abort_qso(
                f"unanswered CQ attempt preempted by direct caller {parsed.sender}",
                now,
                self.config.stalled_qso_cooldown_seconds,
                preserve_candidates=True,
            )
            self.engine.queue_pending_direct(event, now, "preempted unanswered CQ attempt")
            LOGGER.info("[DIRECT] preempted unanswered CQ attempt remote=%s caller=%s", previous_remote, parsed.sender)
            return candidate
        self.station_locator_cache.note(parsed.sender, parsed.grid)
        if (
            self._hunt_active
            and parsed.kind in {MessageKind.CQ, MessageKind.QRZ}
            and not self._hunt_accepts(parsed.sender)
        ):
            self.decode_feedback = ("Hors des cibles de chasse", "")
            LOGGER.info("[HUNT] CQ ignored station=%s reason=not selected special target", parsed.sender)
            return None
        # Occupancy was sampled before selection. Never advertise general calls
        # as potential contacts in CQ-only traffic, even with a session priority.
        if self._cq_direct_only and parsed.kind in {MessageKind.CQ, MessageKind.QRZ}:
            self.decode_feedback = ("CQ seul · appels généraux ignorés", "")
            return None
        answering = (direct_to_local and mode == "FT8" and packet.header.instance_id == self.status.instance_id
                     and self.cq.is_reply_period(packet, now))
        if answering and packet.is_new and not packet.low_confidence and not packet.off_air:
            self.history_event("cq_event", self.status.dial_frequency, self.cq.last_tx_slot, True)
        candidate = self._observe_candidate(event, now, answering_cq=answering)
        if (candidate and direct_to_local and self.cq.attempts and mode == "FT8"
                and packet.header.instance_id == self.status.instance_id):
            self.cq.answered()
        if candidate and mode == "FT8" and dx.priority(parsed.sender, parsed.grid)[0]:
            dx.local(parsed.sender, now, parsed.grid)
        if parsed.kind in {MessageKind.CQ, MessageKind.QRZ} and packet.header.instance_id == self.status.instance_id:
            worked = bool(
                self.worked_service is not None
                and self.worked_service.check(parsed.sender, self.status.dial_frequency, now).duplicate
            )
            if worked or candidate is not None or self.opportunities.is_unavailable(parsed.sender, now):
                self.opportunities.observe(parsed.sender, now, worked=worked)
                if candidate is not None and self.adaptive_state in {
                    AdaptiveState.PARITY_CHANGE_PENDING, AdaptiveState.BAND_HOP_PENDING,
                }:
                    self.adaptive_state = self._adaptive_pending_origin or AdaptiveState.NORMAL
                    self._adaptive_pending_origin = None
                    LOGGER.info("[ADAPT] New viable CQ %s; pending switch cancelled", parsed.sender)
        return candidate

    def _release_missing_final(self, state, now: datetime, reason: str) -> None:
        session = self.engine.state.session
        # QSOLogged during a local RR73 can create a hold before WAITING_FINAL_TX.
        # A retry can also outlive the session. Both require a confirmed return to RX.
        if (state.tx_confirmed and not state.tx_completed and self.status.transmitting
                and getattr(self.control, "armed", False)):
            self.operator_stop("unconfirmed_final_tx", "finalization")
            return
        if (session.state is not QsoState.WAITING_FINAL_TX
                or not self.engine.state.matches_remote(state.remote_callsign, state.instance_id)
                or (session.reply_sent_at and session.reply_sent_at > state.started_at)):
            return
        if self.status.transmitting or self.status.tx_enabled:
            self.operator_stop("unconfirmed_final_tx", "finalization")
            return
        if state.qso_logged:
            if self.engine.complete_qso(state.remote_callsign, state.instance_id, reason):
                self.note_qso_completed(state.remote_callsign)
        else:
            self.engine.abort_qso(reason, now, self.config.stalled_qso_cooldown_seconds)
            self.note_adaptive_failure(state.remote_callsign, AttemptOutcome.STALLED, now)
        self._log_ready_for_next_qso()

    def _observe_finalization_status(
        self,
        packet: StatusPacket,
        now: datetime,
        was_transmitting: bool,
    ) -> None:
        state = self.finalization.state
        if state is None:
            return
        if packet.mode != state.mode or (
            state.frequency is not None and packet.dial_frequency != state.frequency
        ):
            self.finalization.close("mode or frequency changed")
            self._release_missing_final(state, now, "mode or frequency changed")
            self.last_qso_notice = ""
            return
        outgoing = parse_ft8_message(packet.tx_message)
        terminal_tx = (
            outgoing is not None
            and outgoing.kind is MessageKind.SEVENTY_THREE
            and outgoing.addressee == state.remote_callsign.upper()
            and outgoing.sender == self.config.local_callsign.upper()
            and packet.header.instance_id == state.instance_id
        )
        if terminal_tx and packet.transmitting:
            self.finalization.begin_final_tx(now)
            return
        if state.tx_confirmed and was_transmitting and not packet.transmitting:
            self.finalization.confirm_final_tx()
            if state.qso_logged:
                if self.engine.complete_qso(
                    state.remote_callsign,
                    state.instance_id,
                    "QSOLogged received after final 73 completed",
                ):
                    self.note_qso_completed(state.remote_callsign)
                    self._log_ready_for_next_qso()
            elif self.engine.state.matches_remote(state.remote_callsign):
                self.engine.state.mark_complete("final 73 transmitted")

    def _observe_adaptive_status(self, packet: StatusPacket, now: datetime) -> None:
        if not packet.transmitting:
            return
        phase = now.second % 30 + now.microsecond / 1_000_000
        observed = True if phase <= 3 else False if 12 <= phase <= 18 else None
        if observed is None:
            return
        self.current_tx_first = observed
        if self.requested_tx_period is not None and observed != self.requested_tx_period:
            LOGGER.error("[CONTROL] SetTxPeriod validation failed requested=%s observed=%s", self.requested_tx_period, observed)
            self.requested_tx_period = None

    def _trip_hamlib_swr(self, measured_swr: float, now: datetime) -> None:
        if self._hamlib_swr_fault_latched:
            return
        post_tune_audio = self._interrupted_protected_audio()
        self._ft8_step = None
        self._drive_trial = None
        self._alc_recovery = None
        self._alc_low_run = (None, 0)
        self._hamlib_swr_fault_latched = True
        reason = f"Hamlib SWR {measured_swr:.2f} >= {self.config.ftx1_swr_limit:.2f}"
        halted = self._halt_tx(self.status.instance_id or None, reason)
        band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        if not self.allow_swr_recovery or not _SWR_AUTOMATIC_RECOVERY_ENABLED:
            self._swr_recovery = None
            self.antenna_safety_level = "fault"
            self._antenna_event(
                now,
                f"SWR {measured_swr:.2f} sur {band or 'bande inconnue'} : arrêt TX et désarmement "
                "(accord automatique désactivé)",
            )
            self.last_qso_notice = (
                f"SWR SAFETY {measured_swr:.2f} - AutoPilot disarmed - automatic tune disabled"
            )
            if self.engine.state.session.state is not QsoState.IDLE:
                self.engine.abort_qso("SWR safety trip", now, self.config.stalled_qso_cooldown_seconds)
            self.finalization.close("SWR safety trip")
            self._disarm_control("swr_safety_trip", "AutopilotRuntime._trip_hamlib_swr")
            LOGGER.critical(
                "[HAMLIB] SWR SAFETY TRIP swr=%.2f halted=%s auto_recovery=disabled",
                measured_swr,
                halted,
            )
            return
        self._swr_recovery = SwrRecovery(
            "wait_rx",
            band,
            band,
            rx_deadline=now + _SWR_RX_CONFIRM_TIMEOUT,
            post_tune_audio=post_tune_audio,
        )
        self.antenna_safety_level = "warning"
        self._antenna_event(now, f"SWR {measured_swr:.2f} sur {band or 'bande inconnue'} : arrêt TX demandé")
        self.last_qso_notice = f"SWR RECOVERY {measured_swr:.2f} - automatic tune pending"
        if self.engine.state.session.state is not QsoState.IDLE:
            self.engine.abort_qso("SWR safety recovery", now, self.config.stalled_qso_cooldown_seconds)
        self.finalization.close("SWR safety recovery")
        LOGGER.critical("[HAMLIB] SWR SAFETY TRIP swr=%.2f halted=%s recovery=started", measured_swr, halted)
        if not halted and not isinstance(self.control, DryRunControl):
            LOGGER.warning("[HAMLIB] hardware PTT stop unconfirmed; waiting for WSJT-X RX status")


    def save_ftx1_current_band_profile(self) -> bool:
        controller = self.ftx1_band_drive
        band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        if controller is None or band is None:
            LOGGER.error("[FTX1] Save manual band profile failed: CAT-2 or current band unavailable")
            return False
        if self._band_transition_pending() or self._swr_recovery or self._pending_profile_save:
            LOGGER.error("[BAND-DRIVE] Save refused: band transition, SWR recovery or profile query pending")
            return False
        if self.status.transmitting or self.status.tx_enabled:
            LOGGER.error("[FTX1] Save manual band profile failed: TX active or scheduled")
            return False
        if self.pending_tx_audio_attenuation is not None:
            LOGGER.error("[BAND-DRIVE] Save current band profile refused: TX attenuation is awaiting confirmation")
            return False
        if self.current_tx_audio_attenuation is None:
            if not self.ap1_controls_available or not isinstance(self.control, WsjtxUdpControl):
                LOGGER.error("[FTX1] Save manual band profile failed: WSJT-X attenuation state unavailable")
                return False
            if self.control.query_tx_audio_attenuation(self.status.instance_id):
                start = self._last_runtime_at or datetime.now(timezone.utc)
                self._pending_profile_save = PendingProfileSave(band, start + timedelta(seconds=2))
                LOGGER.info("[FTX1] Save manual band profile awaiting AP1 attenuation confirmation")
                return True
            LOGGER.error("[FTX1] Save manual band profile failed: attenuation query could not be sent")
            return False
        return controller.save_current_profile(band, self.current_tx_audio_attenuation)

    def delete_ftx1_current_band_profile(self) -> bool:
        band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        return bool(self.ftx1_band_drive is not None and band is not None and self.ftx1_band_drive.delete_profile(band))

    def _profiles_editable(self) -> bool:
        return bool(self.ftx1_band_drive and not getattr(self.control, "armed", False)
                    and not self.status.transmitting and not self.status.tx_enabled
                    and not self._band_transition_pending() and self._swr_recovery is None
                    and self.pending_tx_audio_attenuation is None and not self._pending_profile_save)

    def restore_ftx1_profile(self, band: str, expected: int) -> bool:
        if not self._profiles_editable() or not self.ftx1_band_drive.restore_validated(band, expected):
            return False
        if self._blocked_alc_band == band:
            self._blocked_alc_band = None
        return True

    def reset_all_ftx1_band_profiles(self) -> bool:
        if not self._profiles_editable():
            return False
        self.ftx1_band_drive.reset_profiles()
        self._blocked_alc_band = None
        return True

    def _disarm_control(self, reason: str, source: str) -> None:
        self._clear_session_actions()
        if isinstance(self.control, WsjtxUdpControl):
            self.control.disarm(reason, source=source)
        else:
            self.control.disarm(reason)
        self.cancel_swr_recovery()
        self.tx_recorder.finish(self._last_runtime_at, "cq_unconfirmed" if reason == "cq_unconfirmed" else "interrupted")

    def _band_transition_pending(self) -> bool:
        """Whether a requested band change still needs confirmation or operator action."""
        return any(
            pending is not None
            for pending in (
                self._pending_dial_frequency,
                self._pending_ftx1_band_change,
                self._pending_ftx1_profile_apply,
                self._pending_atu100_tune,
                self._blocked_band_drive_change,
            )
        )
