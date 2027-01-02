"""Adaptive strategy feedback, snapshots and session diagnostics."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from wsjtx_autopilot.engine.adaptive import AdaptiveState, AttemptOutcome, AttemptRecord
from wsjtx_autopilot.engine.band_policy import favorable_band, is_local_daylight
from wsjtx_autopilot.engine.models import ActionOutcome, EngineEvent, EngineEventKind
from wsjtx_autopilot.engine.parser import tx_tokens
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.logging_setup import current_logging_session
from wsjtx_autopilot.tx_diagnostics import POWER_LOW
from wsjtx_autopilot.tx_trace import waiting_reason
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.wsjtx.models import StatusPacket

from .constants import _AUTOMATION_MODES, _DECODE_MODE_MARKERS
from .models import PendingDialFrequency

LOGGER = logging.getLogger(__name__)


class AdaptiveMixin:
    def note_adaptive_failure(
        self,
        callsign: str | None,
        outcome: AttemptOutcome,
        now: datetime,
    ) -> None:
        if not self.config.adaptive_operation_enabled or not callsign:
            return
        band = BandResolver().resolve(self.status.dial_frequency) or "unknown" if self.status.dial_frequency else "unknown"
        self.stagnation.record(
            AttemptRecord(callsign.upper(), band, self.status.mode or "unknown", now, self.current_tx_first, outcome)
        )
        LOGGER.info(
            "[ADAPT] attempts=%d failed=%d unique=%d",
            len(self.stagnation.snapshot()), self.stagnation.failed_attempts, self.stagnation.unique_calls,
        )
        self.opportunities.mark_unavailable(
            callsign, now, max(self.config.stalled_qso_cooldown_seconds, self.opportunities.observation.total_seconds())
        )

    def _adaptive_success(self) -> None:
        self.stagnation.reset()
        self.adaptive_state = AdaptiveState.NORMAL
        self._adaptive_pending_origin = None
        LOGGER.info("[ADAPT] QSO success")
        LOGGER.info("[ADAPT] stagnation reset")

    def reset_adaptive_strategy(self) -> None:
        self.stagnation.reset()
        band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        self.opportunities.reset(band, self.status.mode, self._last_runtime_at or datetime.now(timezone.utc))
        if self._pending_dial_frequency is None:
            self.adaptive_state = AdaptiveState.NORMAL
            self._adaptive_pending_origin = None
        LOGGER.info("[ADAPT] strategy reset")

    def _display_revision(self, now: datetime) -> str | None:
        # Match the heartbeat to the dial on screen. Decodes can keep the
        # listener online long after that instance has stopped reporting.
        active = self.status.instance_id
        if not active and len(self._display_revisions) == 1:
            active = next(iter(self._display_revisions))
        entry = self._display_revisions.get(active)
        if entry is None or now > entry[0]:
            return None
        return entry[1]

    def adaptive_snapshot(self) -> dict[str, object]:
        current_band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        observed_at = self._last_runtime_at or datetime.now(timezone.utc)
        opportunities = self.opportunities.snapshot(observed_at)
        quiet_threshold = max(1.0, float(self.config.adaptive_opportunity_quiet_seconds))
        quiet_anchor = self.opportunities.last_viable_at or self.opportunities.started_at
        quiet_elapsed = max(0.0, (observed_at - quiet_anchor).total_seconds()) if quiet_anchor is not None else 0.0
        opportunities.update(
            {
                "viable_count": len(opportunities["available"]),
                "quiet_elapsed_seconds": min(quiet_threshold, quiet_elapsed),
                "quiet_threshold_seconds": quiet_threshold,
                "quiet_remaining_seconds": max(0.0, quiet_threshold - quiet_elapsed),
                "exhausted": opportunities["heard"] >= 2 and not opportunities["available"],
            }
        )
        destination, rotation = self.rotation_status(observed_at)
        sample = None
        if (destination and self.config.learn_band_activity and self.config.automatic_band_hopping_enabled
                and not self.config.forced_band_hopping_enabled):
            history = getattr(self, "station_history", None)
            sample = getattr(history, "observations", {}).get(destination[0])
        snapshot = {
            "rotation": rotation,
            "watchdog_rx_change": (
                (self._watchdog_dial.original, self._watchdog_dial.observed)
                if self._watchdog_dial and self._watchdog_dial.confirmed else None
            ),
            "session_priority": tuple(self.engine.session_priorities),
            "stop_after_qso": self.stop_after_qso,
            "listening_sample": sample,
            "ap1_available": self.ap1_controls_available,
            "wsjtx_revision": self._display_revision(observed_at),
            "state": self.adaptive_state.name,
            "current_tx_first": self.current_tx_first,
            "requested_tx_period": self.requested_tx_period,
            "current_band": current_band,
            "next_band": destination[0] if destination else None,
            "next_frequency_hz": destination[1] if destination else None,
            "band_changing_to": self._pending_dial_frequency.band if self._pending_dial_frequency else None,
            "opportunities": opportunities,
            "propagation": {
                "filter_enabled": self.config.propagation_band_filter_enabled,
                "local_daylight": is_local_daylight(observed_at, self.status.local_grid),
                "activity": self.band_activity.counts(observed_at),
                "unfavorable": tuple(
                    band
                    for band in self.config.allowed_auto_hop_bands
                    if not favorable_band(band, observed_at, self.status.local_grid)
                ),
            },
            "antenna_safety": {
                "level": self.antenna_safety_level,
                "events": tuple(self.antenna_safety_events),
                "excluded_bands": tuple(sorted(self._swr_excluded_bands)),
                "recovering": self._swr_recovery is not None,
                "phase": self._swr_recovery.phase if self._swr_recovery is not None else None,
            },
        }
        if self.ftx1_band_drive is not None:
            ftx1 = self.ftx1_band_drive.snapshot(current_band, self.current_tx_audio_attenuation)
            fast = self._ft8_control_available()
            if fast:
                self._ft8_profile_snapshot(ftx1, current_band)
            recovery = None if fast else self._alc_recovery
            if recovery and (not recovery.confirmed or recovery.dial != self.status.dial_frequency
                             or recovery.mode != self.status.mode
                             or recovery.expected != self.current_tx_audio_attenuation):
                recovery = None
            # Low-power observations justify a provisional correction only.
            # Never display them as evidence for saving a new band profile.
            low_key, low_progress = self._alc_low_run
            paused = self._paused_audio
            if paused and (paused.cut.reference != ftx1["validated_attenuation"]
                           or paused.cut.expected != ftx1["current_tx_audio_attenuation"]):
                paused = None
            if not recovery or low_key != (recovery.dial, recovery.mode, recovery.power, recovery.expected):
                low_progress = 0
            ftx1.update(
                {
                    "hamlib_enabled": self.config.ftx1_hamlib_enabled,
                    "radio_model": getattr(
                        self.ftx1_band_drive.cat,
                        "detected_radio_model",
                        "Yaesu FTX-1" if not self.config.ftx1_hamlib_enabled else "Hamlib generic",
                    ),
                    "alc": self.last_hamlib_alc,
                    "swr": self.last_hamlib_swr,
                    "swr_protection": self.last_hamlib_swr_protection,
                    "power_watts": self.last_hamlib_power_watts,
                    "requested_power_watts": self.last_hamlib_requested_power_watts,
                    "ptt_unconfirmed": self.ptt_unconfirmed,
                    "arm_pending": getattr(self.control, "profile_pending", False),
                    "arm_failed": self.profile_arm_error,
                    "learning_band": self._drive_trial.band if self._drive_trial else None,
                    "learning_excluded": tuple(sorted(self._learning_excluded)),
                    "learning_failed": self._learning_failed,
                    "protective_progress": recovery.conservative if recovery else 0,
                    "relearning": recovery.stable if recovery else None,
                    "paused_audio": ((paused.reason, paused.cut.expected, paused.cut.dial)
                                     if paused and paused.band == current_band and not recovery else None),
                    "low_progress": low_progress,
                    "low_required": 2 if low_progress == 1 and recovery and recovery.low_start else 3,
                    "alc_target_min_watts": POWER_LOW * recovery.power if recovery and recovery.power else None,
                    "increase_blocked": bool(current_band and self._blocked_alc_band == current_band),
                    "tx_diagnosis": self.last_tx_diagnosis,
                    "zero_watts": self.last_tx_zero_watts,
                    "swr_fault": self._hamlib_swr_fault_latched,
                }
            )
            snapshot["ftx1"] = ftx1
        return snapshot




    def _stop_unconfirmed_rotation(self, origin: str, frequency: int) -> None:
        # The radio may have moved even if its acknowledgement was lost.
        self._rotation_error = f"{origin} · {frequency / 1e6:.6f} MHz"
        self._clear_rotation_clock()
        if getattr(self.control, "armed", False):
            self._disarm_control("band_change_unconfirmed", "band_rotation")

    def _request_band_change(self, target: str, frequency: int, now: datetime, source: str) -> bool:
        if self.config.autocq_enabled and self._band_frequency(target, "FT8") != frequency:
            return False
        if target in self._swr_excluded_bands or not frequency or BandResolver().resolve(frequency) != target:
            return False
        cat = self.ftx1_band_drive.cat if self.ftx1_band_drive is not None else None
        set_frequency = getattr(cat, "set_frequency", None)
        read_frequency = getattr(cat, "read_frequency", None)
        if source == "swr_recovery" and (
            target not in self._swr_recovery_bands(now) or self.status.tx_enabled or self.status.transmitting
            or self.ptt_unconfirmed or (callable(getattr(cat, "read_ptt", None)) and self._read_stop_ptt() is not False)
        ):
            return False
        if source not in ("arm", "swr_recovery") and (
            not self._scheduled_band_allowed(target, now) or not self._window_profile_ready(target)
        ):
            return False
        rotation = source in ("forced", "adaptive")
        if rotation and self._rotation_settling(now):
            return False
        via_cat = callable(set_frequency) and callable(read_frequency)
        if via_cat:
            if rotation and callable(getattr(cat, "read_ptt", None)) and self._read_stop_ptt() is not False:
                LOGGER.warning("[BAND] RX not confirmed before rotation")
                self._stop_unconfirmed_rotation("PTT", frequency)
                return False
            if not set_frequency(frequency):
                LOGGER.error("[HAMLIB] frequency change rejected target=%d", frequency)
                if source != "swr_recovery":
                    self._stop_unconfirmed_rotation("Hamlib", frequency)
                return False
            observed = read_frequency()
            if observed is None or abs(observed - frequency) > 5:
                LOGGER.error("[HAMLIB] frequency confirmation failed requested=%d observed=%s", frequency, observed)
                if source != "swr_recovery":
                    self._stop_unconfirmed_rotation("Hamlib", frequency)
                return False
            LOGGER.info("[HAMLIB] frequency confirmed=%d", observed)
        elif not self.control.set_dial_frequency(self.status.instance_id, frequency):
            # Compatibility path for dry-run/tests and installations where
            # Hamlib radio control is explicitly unavailable.
            if source != "swr_recovery":
                self._stop_unconfirmed_rotation("WSJT-X", frequency)
            return False
        self.engine.clear_candidates()
        self.engine.invalidate_pending_context(self.status.instance_id, target, self.status.mode or "unknown")
        self._pending_dial_frequency = PendingDialFrequency(
            self.status.instance_id,
            frequency,
            target,
            now + timedelta(seconds=self.config.dial_change_confirmation_timeout_seconds),
            BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None,
            source,
            origin_hz=self.status.dial_frequency,
            mode=self.status.mode,
            verify_cat=(rotation or source == "swr_recovery") and via_cat,
        )
        self.adaptive_state = AdaptiveState.BAND_CHANGING
        if source == "forced":
            LOGGER.info("[BAND-HOP] Requesting %s / %.3f MHz", target, frequency / 1_000_000)
        else:
            LOGGER.info("[BAND] current=%s", BandResolver().resolve(self.status.dial_frequency) or "unknown")
            LOGGER.info("[BAND] next=%s", target)
            LOGGER.info("[BAND] waiting confirmation")
        return True

    def _run_adaptive(self, now: datetime) -> None:
        if self._swr_recovery is not None:
            return
        if self.adaptive_state in {AdaptiveState.NORMAL, AdaptiveState.PARITY_TRIAL, AdaptiveState.BAND_TRIAL} and self._adaptive_safe(now):
            exhausted = self.opportunities.exhausted(now)
            quiet = self.opportunities.quiet(now, self.config.adaptive_opportunity_quiet_seconds)
            if exhausted or quiet:
                previous = self.adaptive_state
                self._adaptive_pending_origin = previous
                self.adaptive_state = (
                    AdaptiveState.PARITY_CHANGE_PENDING
                    if previous is AdaptiveState.NORMAL and self.config.adaptive_parity_enabled and self.ap1_controls_available
                    else AdaptiveState.BAND_HOP_PENDING
                )
                LOGGER.info(
                    "[ADAPT] opportunities=%s reason=%s state=%s -> %s",
                    self.opportunities.snapshot(now),
                    "exhausted" if exhausted else "no new viable CQ",
                    previous.name,
                    self.adaptive_state.name,
                )
        if self.adaptive_state is AdaptiveState.PARITY_CHANGE_PENDING:
            if not self.config.adaptive_parity_enabled or not self._adaptive_safe(now):
                return
            if self.current_tx_first is None:
                self.adaptive_state = AdaptiveState.BAND_HOP_PENDING
                LOGGER.warning("[ADAPT] TX period unknown; skipping parity trial and requesting band hop")
            else:
                requested = not self.current_tx_first
                if self.control.set_tx_period(self.status.instance_id, requested):
                    self.requested_tx_period = requested
                    self.adaptive_state = AdaptiveState.PARITY_TRIAL
                    self._adaptive_pending_origin = None
                    self.stagnation.reset()
                    band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
                    self.opportunities.reset(band, self.status.mode or "unknown", now)
                    LOGGER.info("[ADAPT] action=TX_PERIOD_FLIP")
                    LOGGER.info("[ADAPT] %s -> %s", "FIRST" if self.current_tx_first else "SECOND", "FIRST" if requested else "SECOND")
                return
        if self.adaptive_state is AdaptiveState.BAND_HOP_PENDING:
            if not self.config.automatic_band_hopping_enabled or self._rotation_settling(now) or not self._adaptive_safe(now):
                return
            # The timed scheduler owns the return from a manual off-list band.
            band = self._last_reported_band
            if (
                band is not None
                and self._timed_band_hopping_enabled()
                and band == self._forced_band_hop_dwell_band
                and band not in self._swr_excluded_bands
                and band not in self._forced_band_hop_bands()
            ):
                return
            if self.last_band_change_at is not None:
                dwell = now - self.last_band_change_at
                if dwell < timedelta(minutes=self.config.minimum_band_dwell_minutes):
                    return
            destination = self._next_auto_hop_destination()
            if destination is None:
                return
            target, frequency = destination
            self._request_band_change(target, frequency, now, "adaptive")

    def _adaptive_safe(self, now: datetime) -> bool:
        current_band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        has_pending_direct = any(
            entry["band"] == current_band for entry in self.engine.pending_direct_snapshot(now)
        )
        return bool(
            self.config.adaptive_operation_enabled
            and getattr(self.control, "armed", False)
            and self.status.instance_id
            and self.status.mode in ("FT8", "FT4")
            and current_band is not None
            and not self.status.transmitting
            and not self.status.tx_enabled
            and self._swr_recovery is None
            and not self._band_transition_pending()
            and self._forced_band_hop_pending_band is None
            and (self._band_resume_at is None or now >= self._band_resume_at)
            and self.engine.state.session.state is QsoState.IDLE
            and not self.finalization.active
            and self._pending_watchdog_halt is None
            and self.pending_tx_audio_attenuation is None
            and not has_pending_direct
        )


    def clear_finalization(self, reason: str) -> None:
        self.finalization.close(reason)
        self.last_qso_notice = ""

    def _automation_mode(self, decode_mode: str) -> str | None:
        # A Status describes the receiver, not the origin of a queued Decode.
        if decode_mode in _AUTOMATION_MODES:
            return decode_mode
        return _DECODE_MODE_MARKERS.get(decode_mode)

    def _status_confirms_reply(self, packet: StatusPacket) -> bool:
        session = self.engine.state.session
        if session.state not in {QsoState.DIRECT_REPLY_SENT, QsoState.CALLING_STATION}:
            return False
        if session.remote_callsign is None or session.reply_confirmed:
            return False
        remote = session.remote_callsign.upper()
        dx_matches = packet.dx_call.upper() == remote
        tx_message_matches = remote in tx_tokens(packet.tx_message)
        return dx_matches and (packet.transmitting or (packet.tx_enabled and tx_message_matches))


    def note_engine_event(self, event: EngineEvent) -> None:
        """Record a decision outcome without changing the decision itself."""
        if event.kind is EngineEventKind.CANDIDATE_SELECTED:
            self.tx_recorder.note(self._last_runtime_at, "selected")
            self.session_diagnostics.candidates_selected += 1
            self.session_diagnostics.note(f"Sélection : {event.station}")
            return
        if event.kind is not EngineEventKind.CANDIDATE_REFUSED:
            return
        reason = event.reason.strip()
        if reason.lower() in {"exchange not actionable", "duplicate decode", "stale"}:
            return
        self.tx_recorder.decision(self._last_runtime_at, reason)
        self.session_diagnostics.candidates_refused += 1
        refusals = self.session_diagnostics.refusals
        refusals[:] = [(call, why) for call, why in refusals if call != event.station][-2:]
        refusals.append((event.station, reason))
        if "working " in reason.lower():
            self.session_diagnostics.stations_busy += 1
            self.session_diagnostics.note(f"Écartée, déjà occupée : {event.station} ({reason})")

    def note_qso_completed(self, station: str) -> None:
        self.history_event("completed", station, self._last_runtime_at, self.status.dial_frequency, self.status.mode)
        self.session_diagnostics.qso_completed += 1
        self.session_diagnostics.note(f"QSO terminé : {station}")

    def session_diagnostic_snapshot(self) -> dict[str, object]:
        result = self.session_diagnostics.snapshot()
        result["tx_wait"] = waiting_reason(self)
        result["tx_incidents"] = len(self.tx_recorder.incidents)
        result["tx_mode"] = "dx" if self._hunt_active or self.engine.dx.running else self.config.cq_mode
        if self.tx_trace:
            result["tx_trace"] = self.tx_trace.snapshot(self._last_runtime_at)
        if log := current_logging_session():
            trace = self.tx_trace
            log.context.tx_incidents = tuple(self.tx_recorder.incidents)
            log.context.tx_timeline = self.tx_recorder.snapshot()
            log.context.tx_flags = dict(
                armed=bool(getattr(self.control, "armed", False)), cq=self.config.autocq_enabled,
                dx=self.engine.dx.running, fresh_decode=bool(self.last_live_decode and self._last_runtime_at
                    and 0 <= (self._last_runtime_at - self.last_live_decode).total_seconds() < 60),
                profile_pending=bool(getattr(self.control, "profile_pending", False)), band_pending=self._band_transition_pending(),
                ptt_unknown=self.ptt_unconfirmed, requested=bool(trace),
                sent=bool(trace and trace.outcome == ActionOutcome.SENT),
                rejected=bool(trace and trace.outcome == ActionOutcome.REJECTED_LOCAL),
                enable_tx=bool(trace and trace.enabled), tx_seen=bool(trace and trace.transmitting),
                rx_seen=bool(trace and trace.finished), ptt_on=bool(trace and trace.ptt == "ON"),
                ptt_off=bool(trace and trace.ptt == "OFF"))
        if self.config.autocq_enabled and getattr(self.control, "armed", False):
            notice = self.cq.notice
            if self._hunt_active or self.engine.dx.active:
                notice = "CQ suspendu · chasse"
            elif self._qso_in_progress():
                notice = "CQ suspendu · QSO"
            elif self._last_runtime_at and not self.cq.pending_slot:
                now = self._last_runtime_at
                if self._band_transition_pending() or self._rotation_settling(now):
                    notice = "CQ · changement de bande"
                elif self._outside_rotation_window(now):
                    notice = "Bande indisponible"
                else:
                    notice = self._cq_inhibit(now) or notice
            result["cq"] = (notice, self.cq.pending_audio)
            result["cq_limit"] = self.cq.series_limit
            result["cq_series"] = (self.cq.attempts, bool(self.cq.next_at % 30))
            if self._last_runtime_at:
                stats = self.cq.diagnostics(self._last_runtime_at, self.config.cq_free_audio,
                                            alternate=self.config.cq_mode == "alternate")
                if (notice != self.cq.notice or self.cq.pending_slot or self.stop_after_qso
                        or not self.config.autocall_enabled or self._band_transition_pending()
                        or self.engine.direct_waiting(self._last_runtime_at)):
                    stats["opportunity"] = None
                result["cq_stats"] = stats
        if self._last_runtime_at:
            result["waiting"] = tuple(
                (entry["callsign"], int(entry["age_seconds"]), entry["band"], entry["waiting_for_refresh"])
                for entry in self.engine.pending_direct_snapshot(self._last_runtime_at)
            )
        return result

    def _update_diagnostic_context(self, now: datetime) -> None:
        session = current_logging_session()
        if session is not None:
            session.context.pending_direct_calls = self.engine.pending_direct_snapshot(now)
            destination, rotation = self.rotation_status(now)
            session.context.adaptive = {
                "enabled": self.config.adaptive_operation_enabled,
                "state": self.adaptive_state.name,
                "recent_attempts": self.stagnation.snapshot(),
                "failed_attempts": self.stagnation.failed_attempts,
                "unique_calls": self.stagnation.unique_calls,
                "current_tx_period": self.current_tx_first,
                "requested_tx_period": self.requested_tx_period,
                "current_band": BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None,
                "allowed_bands": list(self.config.allowed_auto_hop_bands),
                "last_band_change": self.last_band_change_at.isoformat() if self.last_band_change_at else None,
                "minimum_band_dwell_minutes": self.config.minimum_band_dwell_minutes,
                "rotation": rotation[0].format(rotation[1]),
                "next_band": destination[0] if destination else None,
                "next_frequency_hz": destination[1] if destination else None,
                "opportunities": self.opportunities.snapshot(now),
            }
