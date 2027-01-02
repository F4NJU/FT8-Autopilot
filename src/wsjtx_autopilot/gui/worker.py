import logging
import time
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from wsjtx_autopilot.config import AppPaths, SettingsStore, UserSettings
from wsjtx_autopilot.config.settings import CQ_TIMING_FIELDS
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.discord_presence import DiscordPresencePublisher
from wsjtx_autopilot.engine.cq import CqEligibility
from wsjtx_autopilot.engine.cq_cycle import CqCycle
from wsjtx_autopilot.engine.decision import DecisionEngine
from wsjtx_autopilot.engine.dxcc import CtyDatResolver, FallbackDxccResolver, PrefixDxccResolver
from wsjtx_autopilot.engine.models import EngineEvent, StationProfile
from wsjtx_autopilot.engine.scoring import CandidateScorer, ScoringPreferences
from wsjtx_autopilot.runtime import AutopilotRuntime, HuntRemoteSpot
from wsjtx_autopilot.station_checks import radio_checks
from wsjtx_autopilot.station_history import StationHistory
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.worked.service import WorkedTodayService
from wsjtx_autopilot.worked.store import WorkedQsoStore
from wsjtx_autopilot.worked.sync import synchronize_adif
from wsjtx_autopilot.wsjtx.listener import UdpListener
from wsjtx_autopilot.wsjtx.models import DecodePacket, HeartbeatPacket, QsoLoggedPacket, StatusPacket
from wsjtx_autopilot.wsjtx.protocol import ProtocolError, serialize_replay
from wsjtx_autopilot.wsjtx_process import WsjtxProcessManager

from .ap1_version import EXPECTED_REVISION
from .mobile_radio import MobileRadio
from .viewmodels import ActivityRow, SessionQsoMapPoint, StatusView

LOGGER = logging.getLogger(__name__)
CONNECTION_TIMEOUT_SECONDS = 45
DECODE_BATCH_SIZE = 16
DECODE_BATCH_SECONDS = 0.008


class BackendWorker(QObject):
    started = Signal()
    stopped = Signal()
    error = Signal(str)
    link_notice = Signal(str)
    connection_changed = Signal(bool)
    armed_changed = Signal(bool)
    swr_safety_triggered = Signal(str)
    activity_received = Signal(object)
    engine_event = Signal(object)
    status_changed = Signal(object)
    adaptive_changed = Signal(object)
    qso_changed = Signal(str, str, str, str, int, int, int, int, str)
    ftx1_band_profiles_changed = Signal(object)
    hunt_changed = Signal(bool, str)
    dx_changed = Signal(object)
    rare_station_worked = Signal(str, str)
    session_qso_logged = Signal(object)
    logbook_qso = Signal(object, str)
    unconfirmed_dxcc_spotted = Signal(object)
    wavelog_lotw_changed = Signal(int, int, bool, str)
    diagnostics_changed = Signal(object)
    station_checked = Signal(object)
    report_ready = Signal(int, object)
    replay_profile = Signal(object)
    profile_result = Signal(bool)
    profile_ready = Signal(bool)
    restore_ready = Signal(bool)
    launch_problem = Signal(bool)

    def __init__(self, settings: UserSettings) -> None:
        super().__init__()
        self._settings = deepcopy(settings)
        self.mobile = MobileRadio()
        self.session_id = uuid4().hex
        self._history = None
        self._paths = AppPaths.from_environment().ensure_directories()
        self._phone_lease = None
        self._timer: QTimer | None = None
        self._listener: UdpListener | None = None
        self._store: WorkedQsoStore | None = None
        self._runtime: AutopilotRuntime | None = None
        self._scorer: CandidateScorer | None = None
        self._last_packet_at: datetime | None = None
        self._connected = False
        self._last_reported_armed = False
        self._last_swr_safety_notice = ""
        self._last_reported_hunt_active = False
        self._last_dx_notice = None
        self._last_diagnostics: dict[str, object] | None = None
        self._discord_presence: DiscordPresencePublisher | None = None
        self._special_calls: set[str] = set()
        self._dxcc_resolver = None
        self._wsjtx_process = WsjtxProcessManager()
        self._init_links()

    @Slot()
    def check_restore_ready(self):
        radio = self._runtime
        busy = radio and (
            getattr(radio.control, "armed", False) or radio.status.transmitting or radio.status.tx_enabled
            or radio._swr_recovery is not None or radio._pending_watchdog_halt is not None
            or radio._pending_atu100_tune is not None or radio.ptt_unconfirmed
            or radio.pending_tx_audio_attenuation is not None or radio._pending_dial_frequency is not None
        )
        self.restore_ready.emit(not busy)

    @Slot()
    def check_profile_ready(self) -> None:
        """Check the worker's current state without probing CAT or changing the station."""
        rt = self._runtime
        busy = bool(self.mobile.active or self._phone_lease is not None)
        # A disconnected station can be reconfigured. Once UDP resumes, wait
        # for a real Status instead of interpreting the initial defaults as RX.
        if self._connected and (self._recovering or rt is None or not rt.status.instance_id or not rt.status.dial_frequency):
            busy = True
        if rt is not None:
            # Rebuilding the backend would discard running operations and SWR lockouts.
            busy = busy or bool(
                rt.control.armed or rt.control.profile_pending or rt.control.stop_requested
                or rt.status.transmitting or rt.status.tx_enabled or rt._hamlib_tx_active
                or rt.ptt_unconfirmed or rt.stop_wait_instance or rt._pending_watchdog_halt is not None
                or rt._watchdog_halt_failed or rt._watchdog_resume_at is not None
                or rt._qso_in_progress() or rt.cq.pending_slot or rt.stop_after_qso
                or rt._band_transition_pending() or rt.pending_tx_audio_attenuation is not None
                or rt._pending_profile_save is not None or rt._pending_alc_profile_band is not None
                or rt._drive_trial is not None or rt._learning_skip_deadline is not None
                or rt.manual_swr_active or rt._swr_recovery is not None or rt._hamlib_swr_fault_latched
                or rt.antenna_safety_level == "fault" or rt._swr_excluded_bands
            )
        self.profile_ready.emit(not busy)

    @Slot()
    def snapshot_replay(self):
        from wsjtx_autopilot.session_replay import ReplayProfile

        profile = None
        if self._runtime and self._scorer:
            profile = ReplayProfile.capture(self._runtime, self._scorer, self._paths.database_path)
        self.replay_profile.emit(profile)

    @Slot(int)
    def station_report(self, days):
        report = None
        try:
            if self._history is not None:
                report = self._history.report(datetime.now(timezone.utc), days)
        except Exception:
            LOGGER.exception("[HISTORY] report unavailable")
        self.report_ready.emit(days, report)

    @Slot()
    def check_station(self):
        self.station_checked.emit(radio_checks(self._runtime, self._connected))

    @Slot()
    def start(self) -> None:
        try:
            self._open_backend()
        except Exception as exc:
            LOGGER.exception("Unable to start GUI backend")
            self._close_backend()
            self._wsjtx_process.stop()
            self.error.emit(str(exc))
            return
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self.started.emit()

    @Slot()
    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        if self._phone_lease:
            self.stop_from_phone()
        self.disarm("application shutdown")
        if self._runtime is not None:
            self._runtime.clear_finalization("application shutdown")
        self._close_backend()
        self._wsjtx_process.stop()
        self.stopped.emit()

    @Slot(object)
    def apply_settings(self, settings: UserSettings) -> None:
        self.disarm("settings changed")
        self._close_backend()
        self._settings = deepcopy(settings)
        try:
            self._open_backend()
        except Exception as exc:
            LOGGER.exception("Unable to apply GUI settings")
            self._close_backend()
            self._wsjtx_process.stop()
            self.error.emit(str(exc))

    @Slot(object)
    def set_cq_timing(self, changes):
        rt = self._runtime
        if self.mobile.active or (rt and rt.control.armed) or set(changes) != set(CQ_TIMING_FIELDS):
            return
        self._settings = replace(self._settings, **changes)
        if rt:
            rt.config = replace(rt.config, **changes)
            rt.engine.config = rt.config
            previous = rt.cq
            rt.cq = CqCycle.from_config(rt.config)
            rt.cq.status, rt.cq.status_at = previous.status, previous.status_at

    @Slot(str, bool)
    def set_traffic(self, mode: str, free_audio: bool) -> None:
        """Switch traffic without reopening CAT or discarding session SWR exclusions."""
        rt = self._runtime
        if mode not in ("off", "cq", "mix", "alternate") or self.mobile.active or (rt and rt.control.armed):
            return
        self._settings = replace(self._settings, cq_mode=mode, cq_free_audio=free_audio)
        if rt:
            rt.config = replace(rt.config, cq_mode=mode, cq_free_audio=free_audio, autocq_enabled=mode != "off")
            rt.engine.config = rt.config
            rt.control.primary_only = rt.config.autocq_enabled
            rt.cq.start_band(datetime.now(timezone.utc))
        LOGGER.info("[WORKER] traffic mode=%s free_audio=%s", mode, free_audio)

    @Slot(str, str, bool)
    def arm_for_tab(self, band: str, mode: str, free_audio: bool) -> None:
        # The confirmed tab and the current backend must still agree after queued signals.
        rt = self._runtime
        if not rt or self.mobile.active or rt.control.armed:
            return
        actual = "hunt" if rt._hunt_active else "dx" if rt.engine.dx.running else rt.config.cq_mode
        cq = mode in ("cq", "mix", "alternate")
        if (mode != actual or rt.config.autocq_enabled != cq or rt.control.primary_only != cq
                or (cq and rt.config.cq_free_audio != free_audio)):
            LOGGER.warning("[WORKER] ARM refused expected=%s actual=%s", mode, actual)
            self.error.emit("Le mode a changé. Vérifiez le mode et réarmez.")
            return
        self.arm(band)

    @Slot(object)
    def rotation_from_phone(self, settings):
        # Only the band plan changes. A full backend restart would lose SWR exclusions.
        fields = ("automatic_band_hopping_enabled", "allowed_auto_hop_bands", "forced_band_hopping_enabled",
                  "forced_band_hop_bands", "forced_band_hop_interval_minutes", "rotation_windows")
        values = {key: deepcopy(getattr(settings, key)) for key in fields}
        self._settings = replace(self._settings, **values)
        if self._runtime:
            for field in ("allowed_auto_hop_bands", "forced_band_hop_bands"):
                values[field] = tuple(values[field])
            self._runtime.config = replace(self._runtime.config, **values)
            self._runtime.engine.config = self._runtime.config
            self._runtime._clear_rotation_clock()

    @Slot(object, str, str, str, float)
    def radio_from_phone(self, lease, action, value, frequency, deadline):
        try:
            rt = self._runtime if self._connected and not self._cat_down and not self._recovering else None
            self.mobile.start(rt, lease, action, value, frequency, deadline)
        except Exception:
            LOGGER.exception("[ANDROID] command failed")
            self.mobile.cancel("failed")

    @Slot(object, str, str, float)
    def arm_from_phone(self, lease, band: str, frequency: str, deadline: float):
        runtime = self._runtime
        if (not runtime or runtime.control.armed or not self._connected or not lease.valid()
                or time.monotonic() >= deadline or not runtime.status.dial_frequency
                or runtime.status.transmitting or runtime.status.tx_enabled or runtime.ptt_unconfirmed
                or runtime.antenna_safety_level == "fault"
                or StatusView.from_status(runtime.status).frequency != frequency
                or runtime._display_revision(datetime.now(timezone.utc)) != EXPECTED_REVISION):
            return
        self.arm(band)
        if runtime.control.armed:
            self._phone_lease = lease
            self._check_phone_lease()

    @Slot()
    def stop_from_phone(self):
        self.mobile.cancel()
        self._phone_lease = None
        if self._runtime:
            try:
                self._runtime.fail_safe_disarm("android_stop", "BackendWorker.stop_from_phone")
            except Exception:
                LOGGER.exception("[ANDROID] halt not confirmed")
            self.disarm("android_stop")

    def _check_phone_lease(self):
        if self._phone_lease is not None and not self._phone_lease.valid():
            self.stop_from_phone()
            self.link_notice.emit("Liaison Android perdue ou révoquée. Arrêt TX demandé, vérifiez le poste.")

    @Slot()
    @Slot(str)
    def arm(self, start_band: str = "") -> None:
        if self.mobile.active:
            return
        LOGGER.info("[WORKER] ARM request received start=%s dial=%s", start_band or "current",
                    self._runtime.status.dial_frequency if self._runtime else None)
        if self._runtime is None or self._listener is None:
            self.error.emit("Backend is not running")
            return
        if self._retry_udp_at:
            self.error.emit("Port UDP indisponible. Nouvelle tentative automatique, AutoPilot reste désarmé.")
            return
        if self._settings.launch_wsjtx_with_autopilot and not self._connected:
            self.error.emit("WSJT-X est en cours de démarrage : attends sa connexion avant d’armer AutoPilot")
            return
        if not self._check_link():
            LOGGER.warning("[WORKER] ARM blocked start=%s connected=%s recovering=%s cat_down=%s dial=%s",
                           start_band or "current", self._connected, self._recovering, self._cat_down,
                           self._runtime.status.dial_frequency)
            return
        control = self._runtime.control
        if not isinstance(control, WsjtxUdpControl):
            self.error.emit("GUI runtime is not using WsjtxUdpControl")
            return
        LOGGER.info(
            "[GUI] ARM runtime=%d control=%d implementation=%s transport=%d",
            id(self._runtime),
            id(control),
            type(control).__name__,
            id(self._listener),
        )
        try:
            armed = self._runtime.arm_control(start_band) if start_band else self._runtime.arm_control()
        except Exception as exc:
            self._handle_runtime_exception(exc)
            return
        if not armed:
            self.error.emit(self._runtime.arm_failure or "Station occupée. Attends la fin du QSO ou du changement de bande.")
        if armed:
            self._last_swr_safety_notice = ""
        self._last_reported_armed = armed
        self.armed_changed.emit(armed)

    @Slot(str)
    def disarm(self, reason: str = "user_request") -> None:
        self.mobile.cancel()
        if self._runtime is None:
            return
        self._phone_lease = None
        rt = self._runtime
        if isinstance(rt, AutopilotRuntime) and (rt.control.armed or reason in {"user_request", "emergency_key"}):
            try:
                result = rt.operator_stop(reason, "BackendWorker.disarm")
                if result.radio_ok and result.wsjtx_ok:
                    self.link_notice.emit("Arrêt TX demandé. Vérifie le retour en réception sur le poste.")
                else:
                    self.link_notice.emit("Arrêt TX non confirmé. Vérifie immédiatement le poste.")
            except Exception:
                LOGGER.exception("[GUI] operator stop failed")
                self.link_notice.emit("Arrêt TX non confirmé. Vérifie immédiatement le poste.")
                self._disarm_control(reason, "BackendWorker.disarm")
        else:
            self._disarm_control(reason, "BackendWorker.disarm")
        self._last_reported_armed = False
        self.armed_changed.emit(False)

    @Slot(str)
    def set_priority(self, call: str) -> None:
        if self._runtime is not None:
            self._runtime.engine.toggle_priority(call)

    @Slot(bool)
    def stop_after_contact(self, enabled: bool) -> None:
        if self._runtime is not None:
            # Reconcile a checkable button even if the request was refused.
            self._last_adaptive_view = None
            self._runtime.request_stop_after_qso(enabled)

    @Slot()
    def reset_swr_safety(self) -> None:
        if self.mobile.active:
            return
        if self._runtime is None:
            self.error.emit("Backend is not running")
            return
        if not self._check_link():
            return
        armed = self._runtime.reset_swr_safety_and_rearm()
        if armed:
            self._last_swr_safety_notice = ""
        else:
            self.error.emit(self._runtime.last_qso_notice or "Impossible de réinitialiser la protection SWR")
        self._last_reported_armed = armed
        self.armed_changed.emit(armed)

    @Slot(str)
    def ignore_station(self, station: str) -> None:
        if self._scorer is not None:
            until = datetime.now(timezone.utc) + timedelta(minutes=self._settings.ignore_minutes)
            self._scorer.ignore_station(station, until)

    @Slot(object)
    def update_special_calls(self, callsigns: object) -> None:
        activities = tuple(callsigns) if isinstance(callsigns, (list, tuple, set, frozenset)) else ()
        self._special_calls = {
            str(getattr(value, "callsign", value)).strip().upper()
            for value in activities
            if str(getattr(value, "callsign", value)).strip()
        }
        if self._scorer is not None:
            self._scorer.update_special_calls(self._special_calls)
        if self._runtime is not None:
            self._runtime.set_reply_rare_targets(activities)
            self._runtime.engine.dx.special = self._special_calls

    @Slot(bool, bool)
    def set_reply_rare_tracking(self, enabled: bool, priority: bool) -> None:
        self._settings.pskreporter_mqtt_enabled = bool(enabled)
        self._settings.prioritize_special_calls_in_reply = priority
        if self._scorer is not None:
            self._scorer.preferences.prioritize_special_calls = priority
        if self._runtime is not None:
            self._runtime.set_remote_hunt_enabled(bool(enabled))
        LOGGER.info("[REPLY] rare priority=%s MQTT tracking=%s", priority, enabled)

    @Slot(bool)
    def set_favorable_path_priority(self, enabled: bool) -> None:
        self._settings.prioritize_favorable_path_in_reply = bool(enabled)
        if self._scorer is not None:
            self._scorer.preferences.prioritize_favorable_path = bool(enabled)
        LOGGER.info("[REPLY] favourable-path priority=%s", bool(enabled))

    @Slot(object)
    def update_space_weather(self, snapshot: object) -> None:
        if self._scorer is not None:
            self._scorer.update_space_weather(
                getattr(snapshot, "solar_flux", None),
                getattr(snapshot, "kp", None),
            )

    @Slot(bool)
    def set_rare_stations_only(self, enabled: bool) -> None:
        self._settings.rare_stations_only = bool(enabled)
        if self._scorer is not None:
            self._scorer.preferences.rare_stations_only = bool(enabled) and not (
                self._runtime and self._runtime.engine.dx.running
            )
        LOGGER.info("[REPLY] rare stations only=%s", bool(enabled))

    @Slot(bool)
    def set_unconfirmed_dxcc_only(self, enabled: bool) -> None:
        self._settings.wavelog_unconfirmed_dxcc_only = bool(enabled)
        if self._scorer is not None:
            self._scorer.preferences.unconfirmed_dxcc_only = bool(enabled)
        if self._runtime is not None:
            self._runtime.set_unconfirmed_dxcc_follow_enabled(bool(enabled))
        LOGGER.info("[REPLY] unconfirmed LoTW DXCC priority=%s", bool(enabled))

    @Slot(bool)
    def set_exclude_worked_history(self, enabled: bool) -> None:
        self._settings.exclude_previously_worked_calls = bool(enabled)
        LOGGER.info("[REPLY] exclude previously worked calls=%s", bool(enabled))

    @Slot(object)
    def update_wavelog_lotw_calls(self, snapshot: object) -> None:
        available = bool(getattr(snapshot, "available", False))
        warning = str(getattr(snapshot, "warning", ""))
        callsigns = getattr(snapshot, "callsigns", ())
        if self._scorer is None or self._dxcc_resolver is None:
            return
        if not available:
            self._scorer.update_lotw_confirmed_dxcc(None)
            self.wavelog_lotw_changed.emit(0, 0, False, warning)
            return
        entities: set[str] = set()
        unresolved = 0
        for callsign in callsigns:
            metadata = self._dxcc_resolver.resolve(str(callsign))
            entity = metadata.primary_prefix.strip().upper()
            if entity:
                entities.add(entity)
            else:
                unresolved += 1
        self._scorer.update_lotw_confirmed_dxcc(entities)
        self.wavelog_lotw_changed.emit(len(entities), unresolved, True, warning)

    @Slot(object)
    def update_hunt_remote_spot(self, spot: object) -> None:
        received = self._remote_spot_from_object(spot)
        if received is None or self._runtime is None:
            return
        self._runtime.note_hunt_remote_spot(received)

    @Slot(object)
    def update_unconfirmed_dxcc_remote_spot(self, spot: object) -> None:
        received = self._remote_spot_from_object(spot)
        if received is None or self._runtime is None or self._scorer is None:
            return
        if self._scorer.is_unconfirmed_lotw_dxcc(received.callsign):
            if self._runtime.note_unconfirmed_dxcc_remote_spot(received):
                # The UI receives only LoTW-eligible, allowed-band spots;
                # never the unbounded raw MQTT discovery feed.
                self.unconfirmed_dxcc_spotted.emit(spot)

    @staticmethod
    def _remote_spot_from_object(spot: object) -> HuntRemoteSpot | None:
        try:
            return HuntRemoteSpot(
                str(getattr(spot, "callsign", "")),
                str(getattr(spot, "band", "")),
                getattr(spot, "observed_at"),
                getattr(spot, "frequency_hz", None),
                getattr(spot, "snr", None),
                str(getattr(spot, "receiver", "")),
                str(getattr(spot, "transmitter_grid", "")),
                str(getattr(spot, "receiver_grid", "")),
            )
        except (TypeError, ValueError):
            return None

    @Slot()
    def reset_adaptive_strategy(self) -> None:
        if self._runtime is not None:
            self._runtime.reset_adaptive_strategy()

    @Slot()
    def save_ftx1_current_band_profile(self) -> None:
        if self._runtime is not None:
            self._runtime.save_ftx1_current_band_profile()

    @Slot()
    def delete_ftx1_current_band_profile(self) -> None:
        if self._runtime is not None:
            self._runtime.delete_ftx1_current_band_profile()

    @Slot(str, int)
    def restore_profile(self, band, expected):
        self.profile_result.emit(bool(self._runtime and self._runtime.restore_ftx1_profile(band, expected)))

    @Slot()
    def reset_all_ftx1_band_profiles(self) -> None:
        self.profile_result.emit(bool(self._runtime and self._runtime.reset_all_ftx1_band_profiles()))

    @Slot(object)
    def dx_spots(self, spots):
        if self._runtime and self._runtime.engine.dx.running:
            now = datetime.now(timezone.utc)
            for spot in spots:
                self._runtime.note_dx_spot(spot, now)

    @Slot(object)
    def dx_log(self, log):
        if self._runtime:
            self._runtime.engine.dx.sync(log)

    @Slot(str, str, str)
    def dx_mode(self, mode, targets, order):
        if not self._runtime:
            return
        dx = self._runtime.engine.dx
        if mode == "start" and self._runtime._hunt_active:
            self.stop_hunt()
        if mode == "pause":
            dx.paused = True
            dx.clear_watch()
        else:
            dx.configure(mode == "start", targets, order)
            dx.special = self._special_calls
        if self._scorer:
            self._scorer.preferences.rare_stations_only = self._settings.rare_stations_only and not dx.running
        self._last_dx_notice = None

    @Slot(object, str)
    def start_hunt(self, activities: object, manual_target: str = "") -> None:
        if self._runtime is None:
            self.error.emit("Backend is not running")
            return
        active = self._runtime.configure_hunt(activities, manual_target)
        self._last_reported_hunt_active = active
        self.hunt_changed.emit(active, manual_target if active else "")
        if not active:
            self.error.emit("Aucune cible Hunt n'utilise une bande FT8 autorisée et disponible")

    @Slot()
    def stop_hunt(self) -> None:
        if self._runtime is not None:
            self._runtime.stop_hunt()
        self._last_reported_hunt_active = False
        self.hunt_changed.emit(False, "")

    def _init_links(self):
        self._last_qso_view = None
        self._last_adaptive_view = None
        self._last_poll_at = None
        self._retry_udp_at = None
        self._next_probe = None
        self._cat_down = False
        self._recovering = False
        self._fresh = {}
        self._status_requested = False

    def _check_link(self):
        if (self._connected and not self._recovering and self._runtime.config.ftx1_cat2_enabled
                and not self._runtime.status.transmitting and not self._runtime.status.tx_enabled):
            self._next_probe = None
            try:
                self._probe_radio(datetime.now(timezone.utc))
            except Exception as exc:
                self._handle_runtime_exception(exc)
                return False
        if self._cat_down:
            self.error.emit("Poste inaccessible. Vérifie le câble USB, le port CAT et le débit.")
        elif self._recovering:
            self.error.emit("En attente des messages Heartbeat et Status de WSJT-X. Vérifie la liaison UDP.")
        elif not self._connected and self._settings.udp_port:
            self.error.emit("WSJT-X déconnecté. Vérifie son adresse et son port UDP avant de réarmer.")
        elif (self._settings.udp_port and self._last_packet_at is not None
              and (not self._runtime.status.instance_id or not self._runtime.status.dial_frequency)):
            self.error.emit("Fréquence inconnue. Vérifie la liaison CAT et attends la fréquence dans WSJT-X.")
        elif self._runtime.status.transmitting or self._runtime.status.tx_enabled:
            self.error.emit("Émission active ou activée. Coupe Enable Tx dans WSJT-X et attends la réception.")
        else:
            return True
        return False

    def _recover_udp(self, now):
        self._set_connected(False)
        self._recovering = True
        self._fresh.clear()
        try:
            self._listener.reopen()
        except OSError:
            if self._retry_udp_at is None:
                self.link_notice.emit("Port UDP indisponible. Nouvelle tentative automatique, AutoPilot reste désarmé.")
            self._retry_udp_at = now + timedelta(seconds=5)
        else:
            self._retry_udp_at = None

    def _request_initial_status(self, received):
        # A settings reload creates a new runtime while WSJT-X may already be
        # running. Its heartbeat contains no dial. Replay is read-only.
        packet = received.packet
        if (self._status_requested or not isinstance(packet, HeartbeatPacket)
                or self._runtime.status.dial_frequency or self._runtime.control.armed):
            return
        try:
            request = serialize_replay(packet.header.schema, packet.header.instance_id)
            self._listener.sendto(request, received.endpoint)
        except (OSError, ProtocolError):
            LOGGER.warning("[WSJTX] Initial Status request failed", exc_info=True)
            return
        self._status_requested = True
        LOGGER.info("[WSJTX] Requested initial Status via Replay")

    def _observe_link(self, received, now):
        if not self._recovering:
            return
        packet = received.packet
        if not isinstance(packet, (HeartbeatPacket, StatusPacket)):
            return
        key = (packet.header.instance_id, received.endpoint)
        self._fresh[type(packet)] = (key, now)
        if all(kind in self._fresh and self._fresh[kind][0] == key
               and (now - self._fresh[kind][1]).total_seconds() <= CONNECTION_TIMEOUT_SECONDS
               for kind in (HeartbeatPacket, StatusPacket)):
            self._recovering = False
            self._fresh.clear()
            self.link_notice.emit("WSJT-X reconnecté. Vérifie la station puis réarme manuellement.")

    def _probe_radio(self, now):
        runtime = self._runtime
        cat = getattr(runtime.ftx1_band_drive, "cat", None)
        if cat is None or not runtime.config.ftx1_cat2_enabled:
            return
        if self.mobile.active:
            return
        busy = (runtime.status.transmitting or runtime.status.tx_enabled or runtime._swr_recovery
                or runtime._pending_atu100_tune or runtime._pending_watchdog_halt)
        if busy:
            if self._cat_down or getattr(cat, "is_ready", True):
                return
            ready = False
        else:
            if self._next_probe and now < self._next_probe:
                return
            self._next_probe = now + timedelta(seconds=5)
            try:
                ready = (cat.read_frequency() or 0) > 0 if hasattr(cat, "read_frequency") else cat.probe_link()
            except OSError:
                ready = False
        if ready:
            if self._cat_down:
                self._cat_down = False
                self.link_notice.emit("Liaison CAT rétablie. Vérifie la fréquence puis réarme manuellement.")
            return
        if not self._cat_down:
            runtime.invalidate_tx_audio_attenuation_state("CAT disconnected")
            self.link_notice.emit("Poste inaccessible. Vérifie le câble USB, le port CAT et le débit.")
        self._cat_down = True
        if runtime.control.armed:
            if busy or runtime.cq.pending_slot or runtime._qso_in_progress():
                self.disarm("cat_offline")
            else:
                self._disarm_control("cat_offline", "BackendWorker._probe_radio")
                self._last_reported_armed = False
                self.armed_changed.emit(False)
        if not busy:
            cat.close()
            self._next_probe = now + timedelta(seconds=10)

    @Slot()
    def _poll(self) -> None:
        # Drain a short run of fresh decodes in order. Never read ahead of a
        # status/ack/log, or delay Qt slots indefinitely under sustained load.
        deadline = time.monotonic() + DECODE_BATCH_SECONDS
        for index in range(DECODE_BATCH_SIZE):
            if not self._poll_one(continuation=index > 0):
                break
            if time.monotonic() >= deadline or getattr(self._listener, "nonblocking", False) is not True:
                break

    def _poll_one(self, *, continuation: bool) -> bool:
        if self._listener is None or self._runtime is None:
            return False
        now = datetime.now(timezone.utc)
        try:
            self._check_phone_lease()
            previous, self._last_poll_at = self._last_poll_at, now
            if (previous and hasattr(self._listener, "reopen")
                    and not 0 <= (now - previous).total_seconds() <= 10):
                self._next_probe = None
                self._recover_udp(now)
                return False
            if self._retry_udp_at:
                if now >= self._retry_udp_at:
                    self._recover_udp(now)
                return False
            # Expire the old session before running timers or handling the first
            # datagram after a long pause (including a Windows sleep/resume).
            if self._last_packet_at is not None and (now - self._last_packet_at).total_seconds() > CONNECTION_TIMEOUT_SECONDS:
                self._set_connected(False)
            try:
                # The nonblocking GUI socket can have hundreds of old decodes
                # ahead of the requested Status. Bound each batch for timers.
                for _ in range(1 if continuation else 64):
                    received = self._listener.receive()
                    if not received or not isinstance(received.packet, DecodePacket) or received.packet.is_new:
                        break
                else:
                    received = None
            except OSError:
                self._recover_udp(now)
                return False
            control = self._runtime.control
            was_armed = getattr(control, "armed", False)
            if (received is not None and isinstance(control, WsjtxUdpControl)
                    and not control.accepts_endpoint(received.packet.header.instance_id, received.endpoint)):
                received = None
            if continuation and received is None:
                return False  # no synthetic idle tick at the end of a burst
            if (self._connected and not self._recovering
                    and not (received and isinstance(received.packet, StatusPacket)
                             and (received.packet.transmitting or received.packet.tx_enabled))):
                self._probe_radio(now)
            if received is None:
                self._runtime.handle(None, now)
            else:
                self._last_packet_at = now
                self._set_connected(True)
                self._runtime.handle(received.packet, now, received.endpoint)
                self._observe_link(received, now)
                self._request_initial_status(received)
            self.mobile.poll(received.packet if received else None)
        except Exception as exc:
            self._handle_runtime_exception(exc)
            return False
        try:
            if self._connected:
                if not self._runtime._qso_in_progress():
                    self._runtime.history_event("abandon")
                self._runtime.history_event("tick", now, self._runtime.status)
            self._publish_runtime_state(received, now)
        except Exception as exc:
            LOGGER.exception("[GUI] presentation_exception; control state unchanged")
            self.error.emit(str(exc))
            return False
        return (received is not None and isinstance(received.packet, DecodePacket)
                and was_armed == getattr(control, "armed", False))

    def _handle_runtime_exception(self, exc: Exception) -> None:
        if self._runtime is None:
            return
        self.mobile.cancel()
        LOGGER.exception("[GUI] backend_exception; requesting fail-safe TX halt and disarm")
        try:
            self._runtime.fail_safe_disarm("backend_exception", "BackendWorker._poll")
        except Exception:
            LOGGER.exception("[GUI] backend_exception fail-safe TX halt also failed")
        finally:
            self._last_reported_armed = False
            self.armed_changed.emit(False)
        self.error.emit(str(exc))

    def _publish_runtime_state(self, received, now: datetime) -> None:
        if self._runtime is None:
            return
        if received is not None:
            packet = received.packet
            if isinstance(packet, DecodePacket):
                row = replace(ActivityRow.from_decode(packet, now),
                              feedback=getattr(self._runtime, "decode_feedback", ("", "")),
                              disarmed=not getattr(self._runtime.control, "armed", False))
                status = self._runtime.status
                if (packet.is_new and packet.usable_offsets and not packet.low_confidence and not packet.off_air
                        and status.dial_frequency
                        and packet.header.instance_id == status.instance_id and status.mode == "FT8"
                        and self._runtime._automation_mode(packet.mode) == "FT8"
                        and not self._runtime._band_transition_pending()):
                    row = replace(row, live_band=BandResolver().resolve(status.dial_frequency) or "")
                self.activity_received.emit(row)
            if isinstance(packet, QsoLoggedPacket):
                band = BandResolver().resolve(packet.tx_frequency) or "—"
                self.session_qso_logged.emit(SessionQsoMapPoint.from_qso_logged(packet, band))
                if not self._runtime.status.instance_id or packet.header.instance_id == self._runtime.status.instance_id:
                    self.logbook_qso.emit(packet, received.endpoint[0])
            if isinstance(packet, QsoLoggedPacket) and packet.dx_call.strip().upper() in self._special_calls:
                band = BandResolver().resolve(packet.tx_frequency) or "—"
                self.rare_station_worked.emit(packet.dx_call.strip().upper(), band)
            if isinstance(packet, (StatusPacket, HeartbeatPacket)):
                if self._scorer is not None:
                    self._scorer.update_local_grid(self._runtime.status.local_grid)
                self.status_changed.emit(StatusView.from_status(self._runtime.status))
        notice = self._runtime.engine.dx.notice
        if notice != self._last_dx_notice:
            self._last_dx_notice = notice
            self.dx_changed.emit(notice)
        safety_notice = self._runtime.last_qso_notice
        if safety_notice.startswith("SWR SAFETY") and safety_notice != self._last_swr_safety_notice:
            self._last_swr_safety_notice = safety_notice
            self.swr_safety_triggered.emit(safety_notice)
        session = self._runtime.engine.state.session
        remote_metadata = (
            self._scorer.dxcc_resolver.resolve(session.remote_callsign)
            if self._scorer is not None and session.remote_callsign
            else None
        )
        remote_detail = (
            f"{remote_metadata.country_name} / {remote_metadata.primary_prefix} / {remote_metadata.continent}"
            if remote_metadata is not None and remote_metadata.country_name != "unknown"
            else "-"
        )
        if remote_metadata is not None and remote_detail != "-":
            location_detail = self._runtime.working_location_detail(session.remote_callsign, remote_metadata)
            if location_detail:
                remote_detail = f"{remote_detail} / {location_detail}"
        qso_view = (
            session.state.name,
            session.remote_callsign or "-",
            remote_detail,
            session.progress_stage.name if session.progress_stage is not None else "-",
            session.no_progress_periods,
            self._runtime.config.max_no_progress_periods,
            session.remote_cq_count,
            self._runtime.config.max_remote_cq_during_attempt,
            self._runtime.last_qso_notice,
        )
        if qso_view != self._last_qso_view:
            self._last_qso_view = qso_view
            self.qso_changed.emit(*qso_view)
        self._publish_discord_presence(session.remote_callsign)
        snapshot = self._runtime.adaptive_snapshot()
        if self.mobile.result:
            snapshot = dict(snapshot, mobile_radio=dict(self.mobile.result))
        # Compare on the panel's clock granularity. Send the original snapshot
        # unchanged, including every new meter reading and protection state.
        opportunities = snapshot.get("opportunities", {})
        view = dict(snapshot, opportunities={
            **opportunities,
            "quiet_elapsed_seconds": int(opportunities.get("quiet_elapsed_seconds", 0)),
            "quiet_remaining_seconds": int(opportunities.get("quiet_remaining_seconds", 0)),
        })
        if view != self._last_adaptive_view:
            self._last_adaptive_view = view
            self.adaptive_changed.emit(snapshot)
        diagnostics = self._runtime.session_diagnostic_snapshot()
        if diagnostics != self._last_diagnostics:
            self._last_diagnostics = diagnostics
            self.diagnostics_changed.emit(diagnostics)
        control = self._runtime.control
        backend_armed = isinstance(control, WsjtxUdpControl) and control.armed
        periodic_state = received is not None and isinstance(received.packet, (StatusPacket, HeartbeatPacket))
        if not backend_armed:
            self._phone_lease = None
        if self._last_reported_armed and not backend_armed and self._runtime.arm_failure:
            self.error.emit(self._runtime.arm_failure)
        if periodic_state or backend_armed != self._last_reported_armed:
            self._last_reported_armed = backend_armed
            if periodic_state:
                LOGGER.info("[WORKER] control state backend_armed=%s", backend_armed)
            self.armed_changed.emit(backend_armed)

    def _publish_discord_presence(self, remote_callsign: str) -> None:
        if self._discord_presence is None or self._runtime is None:
            return
        try:
            band = (
                BandResolver().resolve(self._runtime.status.dial_frequency)
                if self._runtime.status.dial_frequency
                else None
            )
            self._discord_presence.publish(
                self._runtime.status.mode,
                band,
                remote_callsign,
                self._connected,
            )
        except Exception as exc:
            LOGGER.exception("[DISCORD] presence disabled after publication failure")
            failed_publisher = self._discord_presence
            self._discord_presence = None
            close = getattr(failed_publisher, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    LOGGER.exception("[DISCORD] presence close failed after publication failure")
            self.error.emit(str(exc))

    def _open_backend(self, *, exclusive: bool = False) -> None:
        self._settings.normalize()
        self._discord_presence = DiscordPresencePublisher(
            self._settings.discord_presence_enabled,
            self._settings.discord_application_id,
        )
        store_path = self._paths.database_path
        LOGGER.info("[PATHS] database=%s", store_path)
        self._store = WorkedQsoStore(store_path)
        worked = WorkedTodayService(self._store)
        adif_path = self._paths.resolve_adif_path(self._settings.wsjtx_log_path)
        synchronize_adif(adif_path, worked, self._settings.sync_adif_on_startup)
        today = datetime.now(timezone.utc).date()
        worked.bootstrap(today)
        resolver = (
            CtyDatResolver(Path(self._settings.cty_dat_path))
            if self._settings.cty_dat_path
            else PrefixDxccResolver()
        )
        if self._settings.cty_dat_path:
            resolver = FallbackDxccResolver(resolver)
        self._dxcc_resolver = resolver
        preferences = ScoringPreferences(
            preferred_continents=set(self._settings.preferred_continents),
            preferred_dxcc=set(self._settings.preferred_dxcc),
            direct_call_policy=self._settings.direct_call_policy,
            allow_dupes=self._settings.allow_dupes,
            allow_direct_call_dupes=self._settings.allow_direct_call_dupes,
            minimum_snr=self._settings.minimum_snr,
            favor_strong_signals=self._settings.favor_strong_signals,
            direct_call_bonus=self._settings.direct_call_bonus,
            preferred_dxcc_bonus=self._settings.preferred_dxcc_bonus,
            preferred_continent_bonus=self._settings.preferred_continent_bonus,
            signal_bonus_max=self._settings.signal_bonus_max,
            selection_strategy=self._settings.selection_strategy,
            minimum_distance_km=self._settings.minimum_distance_km,
            do_not_call=set(self._settings.do_not_call),
            ignore_incoming=set(self._settings.ignore_incoming),
            blacklist=set(self._settings.blacklist),
            pota_policy=self._settings.pota_policy,
            sota_policy=self._settings.sota_policy,
            qrp_policy=self._settings.qrp_policy,
            activity_priority_bonus=self._settings.activity_priority_bonus,
            prioritize_special_calls=self._settings.prioritize_special_calls_in_reply,
            prioritize_favorable_path=self._settings.prioritize_favorable_path_in_reply,
            rare_stations_only=self._settings.rare_stations_only,
            unconfirmed_dxcc_only=self._settings.wavelog_unconfirmed_dxcc_only,
            special_calls=set(self._special_calls),
        )
        self._scorer = CandidateScorer(preferences, resolver)
        config = self._settings.to_app_config(store_path)
        local_profile = StationProfile(config.local_callsign, resolver.resolve(config.local_callsign))
        cq_eligibility = CqEligibility(local_profile, resolver, config.respond_to_cq_dx)
        def worked_lookup(callsign: str, frequency_hz: int | None, observed_at: datetime):
            return worked.check(
                callsign,
                frequency_hz,
                observed_at,
                exclude_previously_worked=self._settings.exclude_previously_worked_calls,
            )

        engine = DecisionEngine(config, worked_lookup, self._scorer, self._on_engine_event, cq_eligibility)
        self._init_links()
        self._listener = UdpListener(config.bind_address, config.udp_port, timeout=0, deferred=True)
        try:
            self._listener.reopen()
        except OSError:
            if exclusive:
                # Never start another AP1 or CAT controller behind an active desktop.
                raise
            self._recovering = True
            self._retry_udp_at = datetime.now(timezone.utc) + timedelta(seconds=5)
            self.link_notice.emit("Port UDP indisponible. Nouvelle tentative automatique, AutoPilot reste désarmé.")
        wsjtx_launch = self._wsjtx_process.reconcile(
            self._settings.launch_wsjtx_with_autopilot,
            self._settings.wsjtx_executable_path,
        )
        LOGGER.info("[WSJTX] integrated lifecycle state=%s detail=%s", wsjtx_launch.state, wsjtx_launch.message)
        self.launch_problem.emit(wsjtx_launch.state in {"unavailable", "failed"})
        if wsjtx_launch.state in {"unavailable", "failed"}:
            self.error.emit(wsjtx_launch.message)
        control = WsjtxUdpControl(
            self._listener,
            config.stale_decode_seconds,
            kill_switch_file=self._paths.data_dir / "DISARM_AUTOPILOT",
            local_callsign=config.local_callsign,
            direct_reply_patched=config.wsjtx_direct_reply_patched,
            armed=False,
        )
        self._runtime = AutopilotRuntime(
            config,
            engine,
            control,
            worked,
            ftx1_band_profiles_changed=self._persist_ftx1_band_profiles,
        )
        try:
            self._history = StationHistory(self._paths.data_dir / "station-history.sqlite3",
                                           self._settings.local_callsign, self.session_id, resolver)
            self._runtime.station_history = self._history
            if self._settings.sync_adif_on_startup:
                self._history.seed(adif_path, datetime.now(timezone.utc))
        except Exception:
            LOGGER.exception("[HISTORY] failed to load local history")
        self._runtime.initialize_ftx1_cat2()
        self._runtime.set_unconfirmed_dxcc_follow_enabled(self._settings.wavelog_unconfirmed_dxcc_only)
        LOGGER.info(
            "[GUI] backend runtime=%d control=%d runtime_control=%d transport=%d implementation=%s armed=%s",
            id(self._runtime),
            id(control),
            id(self._runtime.control),
            id(self._listener),
            type(control).__name__,
            control.armed,
        )
        self._last_packet_at = None
        self._last_reported_armed = False
        self._last_diagnostics = None
        self._set_connected(False)
        self.armed_changed.emit(False)
        self.adaptive_changed.emit(self._runtime.adaptive_snapshot())

    def _close_backend(self) -> None:
        self.mobile.cancel()
        if self._history is not None:
            try:
                self._history.close()
            except Exception:
                LOGGER.exception("[HISTORY] unable to save final reception samples")
            self._history = None
        if self._discord_presence is not None:
            self._discord_presence.close()
        self._discord_presence = None
        if self._runtime is not None and self._runtime.ftx1_band_drive is not None:
            self._runtime.ftx1_band_drive.close()
        if self._listener is not None:
            self._listener.close()
        if self._store is not None:
            self._store.close()
        self._listener = None
        self._store = None
        self._runtime = None
        self._scorer = None
        self._set_connected(False)

    def _persist_ftx1_band_profiles(self, profiles: dict[str, dict[str, int]]) -> None:
        self._settings.ftx1_band_profiles = deepcopy(profiles)
        # Live logbook changes do not restart this worker. Never overwrite them with its old snapshot.
        store = SettingsStore()
        current = store.load() if store.path.is_file() else deepcopy(self._settings)
        current.ftx1_band_profiles = deepcopy(profiles)
        store.save(current)
        self.ftx1_band_profiles_changed.emit(deepcopy(profiles))

    def _on_engine_event(self, event: EngineEvent) -> None:
        if event.kind.name == "CANDIDATE_SELECTED":
            LOGGER.info("[GUI] candidate selected station=%s", event.station)
        elif event.kind.name == "PENDING_DIRECT_ADDED":
            LOGGER.info("[GUI] next pending Direct Call: %s", event.station)
        self.engine_event.emit(event)

    def _set_connected(self, connected: bool) -> None:
        if not connected:
            self.mobile.cancel()
            self._status_requested = False
        if not connected and self._runtime is not None and (self._connected or self._runtime.control.armed):
            self._phone_lease = None
            self._recovering = True
            self._fresh.clear()
            self.link_notice.emit("WSJT-X déconnecté. Vérifie son adresse et son port UDP avant de réarmer.")
            runtime = self._runtime
            tx_risk = (runtime.status.tx_enabled or runtime.status.transmitting or runtime._pending_atu100_tune is not None
                       or runtime.cq.pending_slot or runtime._qso_in_progress() or runtime._swr_recovery)
            if getattr(runtime.control, "armed", False) and tx_risk:
                # The last endpoint is still available for the stop request.
                try:
                    runtime.fail_safe_disarm("wsjtx_offline", "BackendWorker._set_connected")
                except Exception:
                    LOGGER.exception("[GUI] WSJT-X outage: TX halt could not be confirmed")
            else:
                self._disarm_control("wsjtx_offline", "BackendWorker._set_connected")
            runtime.wsjtx_disconnected()
            self._last_packet_at = None
            self.status_changed.emit(StatusView.from_status(self._runtime.status))
            self.armed_changed.emit(False)
        if connected != self._connected:
            self._last_qso_view = self._last_adaptive_view = None
            self._connected = connected
            self.connection_changed.emit(connected)

    def _disarm_control(self, reason: str, source: str) -> None:
        if self._runtime is None:
            return
        if hasattr(self._runtime, "_clear_session_actions"):
            self._runtime._clear_session_actions()
        control = self._runtime.control
        if isinstance(control, WsjtxUdpControl):
            control.disarm(reason, source=source)
        else:
            control.disarm(reason)
        self._runtime.cancel_swr_recovery()

