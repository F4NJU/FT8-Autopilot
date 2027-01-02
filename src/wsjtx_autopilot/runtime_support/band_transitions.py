"""Pending dial/band confirmation and FTX1 band-drive settlement."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from wsjtx_autopilot.engine.adaptive import AdaptiveState
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.wsjtx.models import HeartbeatPacket, StatusPacket, TxAudioAttenuationStatePacket

from .constants import _tr_period_seconds  # noqa: F401 - shared helper
from .hamlib_meters import AlcRecovery
from .models import PendingDialFrequency

LOGGER = logging.getLogger(__name__)


class BandTransitionMixin:
    def _start_on_ft8_band(self, band: str) -> bool:
        frequency = self._band_frequency(band, "FT8")
        if not frequency:
            self.arm_failure = "Bande de départ inconnue. Choisis une bande FT8 disponible."
        elif self.status.mode != "FT8":
            self.arm_failure = "Sélectionne le mode FT8 dans WSJT-X avant de choisir la bande de départ."
        elif not self.status.dial_frequency:
            self.arm_failure = "Fréquence inconnue. Vérifie la liaison CAT et attends la fréquence dans WSJT-X."
        elif band in self._swr_excluded_bands:
            self.arm_failure = "Bande exclue pour ROS élevé. Vérifie l’antenne ou choisis une autre bande."
        elif self.status.transmitting or self.status.tx_enabled:
            self.arm_failure = "Émission active ou activée. Coupe Enable Tx dans WSJT-X et attends la réception."
        elif not self._forced_band_hop_safe():
            self.arm_failure = "Station occupée. Attends la fin du QSO ou du changement de bande."
        if self.arm_failure:
            LOGGER.warning("[ARM] Initial FT8 band refused: %s", band)
            return False
        cat = getattr(self.ftx1_band_drive, "cat", None)
        if callable(getattr(cat, "read_ptt", None)) and self._read_stop_ptt() is not False:
            self.arm_failure = "Retour en réception non confirmé. Vérifie le PTT et la liaison CAT."
            LOGGER.warning("[ARM] Initial FT8 band refused: RX not confirmed")
            return False
        if self.status.dial_frequency == frequency:
            # WSJT-X may still show its old dial after a manual move on the radio.
            read_frequency = getattr(cat, "read_frequency", None)
            if not callable(read_frequency) or read_frequency() == frequency:
                return True
        now = self._last_runtime_at or datetime.now(timezone.utc)
        if not self._request_band_change(band, frequency, now, "arm"):
            self.arm_failure = "Fréquence non confirmée. Compare le cadran du poste et WSJT-X avant de réarmer."
            return False
        # The operator can disarm immediately, but no Reply may leave before both acknowledgements.
        self.control.profile_pending = True
        return True

    def _cancel_pending_start(self) -> None:
        pending = self._pending_dial_frequency
        if pending and (pending.source == "arm" or pending.verify_cat):
            self._pending_dial_frequency = None
            self.adaptive_state = AdaptiveState.NORMAL
        profile = self._pending_ftx1_profile_apply
        if profile and profile.source == "arm":
            self._pending_ftx1_profile_apply = None
            self.invalidate_tx_audio_attenuation_state("disarmed while applying profile")

    def _prepare_arm_profile(self) -> bool:
        drive = self.ftx1_band_drive
        if not self.config.ftx1_auto_apply_band_profiles or drive is None:
            return True
        dial = self.status.dial_frequency
        band = BandResolver().resolve(dial) if dial else None
        if (not band or self.status.transmitting or self.status.tx_enabled or self._band_transition_pending()
                or self.pending_tx_audio_attenuation is not None):
            return self._reject_arm_profile("station not idle or frequency unknown")
        if band in self._swr_excluded_bands:
            return self._reject_arm_profile("excluded band")
        if band not in drive.profiles:
            if not self._learning_enabled(band):
                return True
            now = self._last_runtime_at or datetime.now(timezone.utc)
            pending = PendingDialFrequency(self.status.instance_id, dial, band, now, None, "arm")
            return self._start_drive_trial(pending, now) or self._reject_arm_profile("learning unavailable")
        if not self.ap1_controls_available:
            return self._reject_arm_profile("AP1 unavailable")
        target = self._ft8_start_attenuation(band, dial)
        if not drive.apply_profile(band, self.current_tx_audio_attenuation, force_attenuation=True,
                                   target_attenuation=target):
            return self._reject_arm_profile("profile unavailable or out of range")
        now = self._last_runtime_at or datetime.now(timezone.utc)
        self._tx_audio_attenuation_deadline = now + timedelta(seconds=2)
        self._pending_ftx1_profile_apply = PendingDialFrequency(
            self.status.instance_id, dial, band, self._tx_audio_attenuation_deadline, None, "arm",
        )
        self.control.profile_pending = True
        LOGGER.info("[DRIVE] Waiting for AP1 confirmation before first Reply band=%s", band)
        return True

    def _reject_arm_profile(self, reason: str) -> bool:
        LOGGER.error("[DRIVE] ARM cancelled: %s", reason)
        self.arm_failure = {
            "excluded band": "Bande exclue pour ROS élevé. Vérifie l’antenne ou choisis une autre bande.",
            "AP1 unavailable": "AP1 indisponible. Ouvre WSJT-X AP1 et vérifie les requêtes UDP.",
            "AP1 lost": "AP1 indisponible. Ouvre WSJT-X AP1 et vérifie les requêtes UDP.",
            "learning unavailable": "Apprentissage impossible. Vérifie AP1, le PTT et les mesures Hamlib.",
            "profile unavailable or out of range": "Profil TX invalide. Vérifie les valeurs enregistrées pour cette bande.",
            "confirmation timeout": "Profil TX non confirmé. Vérifie l’atténuation dans AP1 avant de réarmer.",
            "post-tune attenuation changed": "Profil TX non confirmé. Vérifie l’atténuation dans AP1 avant de réarmer.",
            "station changed before confirmation": "Fréquence non confirmée. Compare le cadran du poste et WSJT-X avant de réarmer.",
        }.get(reason, "Station occupée. Attends la fin du QSO ou du changement de bande.")
        self.profile_arm_error = True
        self._pending_ftx1_profile_apply = None
        self.invalidate_tx_audio_attenuation_state(reason)
        self._disarm_control("arm_profile_unconfirmed", "arm_profile")
        return False

    def _check_arm_profile(self, packet, now, endpoint) -> bool:
        dial = self._pending_dial_frequency
        waiting_for_dial = dial is not None and dial.source == "arm"
        pending = dial if waiting_for_dial else self._pending_ftx1_profile_apply
        if pending is None or pending.source != "arm":
            return True
        if not self.control.armed:
            self._cancel_pending_start()
            return True
        if now >= pending.deadline:
            if waiting_for_dial:
                self._cancel_pending_start()
                self.arm_failure = "Fréquence non confirmée. Compare le cadran du poste et WSJT-X avant de réarmer."
                self._stop_unconfirmed_rotation("WSJT-X", pending.frequency_hz)
            else:
                self._reject_arm_profile("confirmation timeout")
            return True
        if packet is None:
            return True
        if isinstance(packet, (StatusPacket, TxAudioAttenuationStatePacket, HeartbeatPacket)):
            if packet.header.instance_id != pending.instance_id or not self.control.accepts_endpoint(pending.instance_id, endpoint):
                return False
        if waiting_for_dial:
            if isinstance(packet, StatusPacket):
                if packet.transmitting or packet.tx_enabled:
                    self._request_halt_tx(pending.instance_id, "TX before dial confirmation")
                elif packet.mode == "FT8" and pending.band not in self._swr_excluded_bands:
                    return True  # Old dial reports are harmless until the deadline.
            elif not isinstance(packet, HeartbeatPacket) or "AP1" in packet.revision.upper():
                return True
            self._cancel_pending_start()
            self.arm_failure = "Fréquence non confirmée. Compare le cadran du poste et WSJT-X avant de réarmer."
            self._stop_unconfirmed_rotation("WSJT-X", pending.frequency_hz)
        elif isinstance(packet, StatusPacket) and (
            packet.dial_frequency != pending.frequency_hz or packet.transmitting or packet.tx_enabled
            or packet.mode != self.status.mode or pending.band in self._swr_excluded_bands
        ):
            if packet.transmitting or packet.tx_enabled:
                self._request_halt_tx(pending.instance_id, "TX before profile confirmation")
            self._reject_arm_profile("station changed before confirmation")
        elif isinstance(packet, HeartbeatPacket) and "AP1" not in packet.revision.upper():
            self._reject_arm_profile("AP1 lost")
        elif pending.post_tune_audio and isinstance(packet, TxAudioAttenuationStatePacket):
            cut = pending.post_tune_audio
            if self.ptt_unconfirmed or not self._swr_radio_in_rx_on_target(pending):
                self._request_halt_tx(pending.instance_id, "post-tune radio state unconfirmed")
                self._reject_arm_profile("station changed before confirmation")
                return False
            if (packet.attenuation != cut.expected or self.pending_tx_audio_attenuation != cut.expected
                    or not self._post_tune_audio_matches(pending.band, cut)):
                LOGGER.warning("[DRIVE] Post-tune check failed on %s expected=%d reported=%d",
                               pending.band, cut.expected, packet.attenuation)
                self._reject_arm_profile("post-tune attenuation changed")
                return False
        elif (pending.swr_fallback and isinstance(packet, TxAudioAttenuationStatePacket)
              and packet.attenuation == self.pending_tx_audio_attenuation
              and (self.status.dial_frequency != pending.frequency_hz or self.status.mode != pending.mode
                   or self.status.transmitting or self.status.tx_enabled or self.ptt_unconfirmed
                   or pending.band not in self._swr_recovery_bands(now)
                   or not self._swr_radio_in_rx_on_target(pending))):
            self._request_halt_tx(pending.instance_id, "SWR fallback profile unconfirmed")
            self._reject_arm_profile("station changed before confirmation")
            return False
        return True

    def _guard_auto_transition(self, pending: PendingDialFrequency, packet, now: datetime) -> None:
        """Keep the original destination eligible through the last AP1 acknowledgement."""
        band = pending.band
        waiting_dial = pending is self._pending_dial_frequency
        status = packet if isinstance(packet, StatusPacket) else self.status
        busy = status.tx_enabled or status.transmitting
        if getattr(self.control, "armed", None) is False:
            reason = "DISARM"
        elif band in self._swr_excluded_bands:
            reason = "SWR"
        elif not self._scheduled_band_allowed(band, now):
            reason = "UTC"
        elif not self._window_profile_ready(band):
            reason = "TX"
        elif busy or (pending.mode and status.mode != pending.mode):
            reason = "WSJT-X"
        elif waiting_dial and pending.origin_hz and status.dial_frequency not in (pending.origin_hz, pending.frequency_hz):
            reason = "WSJT-X"
        elif not waiting_dial and status.dial_frequency != pending.frequency_hz:
            reason = "WSJT-X"
        elif not waiting_dial and isinstance(packet, HeartbeatPacket) and "AP1" not in packet.revision.upper():
            reason = "AP1"
        elif pending is self._pending_ftx1_band_change and now > pending.deadline:
            reason = "AP1"
        elif (not waiting_dial and pending.verify_cat and not self._drive_trial
              and isinstance(packet, TxAudioAttenuationStatePacket)
              and self.pending_tx_audio_attenuation in (None, packet.attenuation)):
            # The operator may have moved the dial since the matching Status.
            observed = self._rotation_readback(pending)
            if observed is None or not abs(observed - pending.frequency_hz) <= 5:
                reason = "CAT"
            elif callable(getattr(self.ftx1_band_drive.cat, "read_ptt", None)) and self._read_stop_ptt() is not False:
                reason = "PTT"
            else:
                return
        else:
            return
        LOGGER.warning("[BAND] Cancelled automatic transition band=%s phase=%s reason=%s",
                       band, "dial" if waiting_dial else "profile", reason)
        self._pending_dial_frequency = self._pending_ftx1_band_change = None
        self._pending_ftx1_profile_apply = None
        self.adaptive_state = AdaptiveState.NORMAL
        if not waiting_dial:
            self.invalidate_tx_audio_attenuation_state("automatic band change interrupted")
        if reason == "DISARM":
            return
        if self._drive_trial:
            self._stop_drive_trial("automatic band change interrupted")
            return
        if busy or reason == "PTT":
            self._request_halt_tx(pending.instance_id, "unsafe band transition")
        self._stop_unconfirmed_rotation(reason, pending.frequency_hz)

    def _rotation_rx_safe(self, pending: PendingDialFrequency, now: datetime) -> bool:
        return bool(
            self.control.armed and self.status.instance_id == pending.instance_id
            and self.status.mode == pending.mode and not self.status.transmitting and not self.status.tx_enabled
            and not self._rotation_settling(now) and not self.ptt_unconfirmed
            and pending.band not in self._swr_excluded_bands and self._swr_recovery is None
            and not self._hamlib_swr_fault_latched and self._pending_watchdog_halt is None
            and self.pending_tx_audio_attenuation is None and not self.finalization.active
            and self.engine.state.session.state is QsoState.IDLE
        )

    def _rotation_readback(self, pending: PendingDialFrequency) -> int | None:
        cat = getattr(self.ftx1_band_drive, "cat", None)
        try:
            observed = cat.read_frequency() if callable(getattr(cat, "read_frequency", None)) else None
        except (OSError, ValueError):
            observed = None
        LOGGER.info("[BAND] target=%s WSJT-X=%s CAT=%s retry=%s",
                    pending.frequency_hz, self.status.dial_frequency, observed, pending.retried)
        return observed

    def _retry_rotation(self, pending: PendingDialFrequency, now: datetime) -> bool:
        # A second CAT write alone can leave WSJT-X on its pre-TX dial. AP1 sets
        # the rig and publishes a new Status. Never move an unrelated manual dial.
        if (not pending.verify_cat or pending.retried or not self._rotation_rx_safe(pending, now)
                or not self.ap1_controls_available or self._last_heartbeat_at is None
                or now - self._last_heartbeat_at > timedelta(seconds=30)
                or now - pending.deadline > timedelta(seconds=2)
                or not pending.origin_hz or self.status.dial_frequency not in (pending.origin_hz, pending.frequency_hz)):
            return False
        observed = self._rotation_readback(pending)
        if observed is None or min(abs(observed - pending.origin_hz), abs(observed - pending.frequency_hz)) > 5:
            return False
        if self._read_stop_ptt() is not False:
            return False
        if not self.control.set_dial_frequency(pending.instance_id, pending.frequency_hz):
            return False
        pending.retried = True
        pending.deadline = now + timedelta(seconds=self.config.dial_change_confirmation_timeout_seconds)
        LOGGER.warning("[BAND] Retry 1/1 via AP1, waiting for matching Status and CAT")
        return True

    def _confirm_dial_frequency(self, packet: StatusPacket, now: datetime) -> None:
        pending = self._pending_dial_frequency
        if pending is None or packet.header.instance_id != pending.instance_id:
            return
        if pending.source == "swr_recovery":
            # The fault latch intentionally remains set until both ends agree.
            # A late Status must not release it after a UTC window has closed.
            if not self._swr_transition_safe(pending, packet, now):
                self._pending_dial_frequency = None
                self.adaptive_state = AdaptiveState.NORMAL
                self._halt_tx(pending.instance_id, "swr_fallback_unconfirmed")
                self._finish_swr_recovery_fault(now, f"reprise sur {pending.band} non confirmée")
                return
        elif pending.verify_cat and (
            not self._rotation_rx_safe(pending, now)
            or packet.dial_frequency not in (pending.origin_hz, pending.frequency_hz)
        ):
            self._pending_dial_frequency = None
            self.adaptive_state = AdaptiveState.NORMAL
            self._stop_unconfirmed_rotation("WSJT-X", pending.frequency_hz)
            return
        if packet.dial_frequency != pending.frequency_hz:
            return
        if now > pending.deadline:
            return  # The expiry path decides whether an AP1 retry is safe.
        if pending.verify_cat and pending.source != "swr_recovery":
            observed = self._rotation_readback(pending)
            if observed is None or abs(observed - pending.frequency_hz) > 5:
                return
            cat = getattr(self.ftx1_band_drive, "cat", None)
            if callable(getattr(cat, "read_ptt", None)) and self._read_stop_ptt() is not False:
                self._pending_dial_frequency = None
                self.adaptive_state = AdaptiveState.NORMAL
                self._stop_unconfirmed_rotation("PTT", pending.frequency_hz)
                return
        self._pending_dial_frequency = None
        self._last_reported_band = pending.band
        if pending.source == "arm":
            self.adaptive_state = AdaptiveState.NORMAL
            self._adaptive_pending_origin = None
            self.stagnation.reset()
            self.opportunities.reset(pending.band, packet.mode, now)
            self.last_band_change_at = now
            self.control.profile_pending = False
            if self._prepare_arm_profile() and self._timed_band_hopping_enabled():
                self._start_forced_band_hop_dwell(pending.band, now)
            return
        if pending.source == "forced":
            LOGGER.info("[BAND-HOP] Frequency confirmed: %s / %.3f MHz", pending.band, pending.frequency_hz / 1_000_000)
            if self.ftx1_band_drive is None or not self.config.ftx1_auto_apply_band_profiles:
                self._block_for_unready_band_drive(pending, "automatic per-band drive profiles are unavailable")
                return
        if self._requires_band_drive_restore(pending):
            pending.deadline = now + timedelta(seconds=self.config.dial_change_confirmation_timeout_seconds)
            self._pending_ftx1_band_change = pending
            self._complete_pending_ftx1_band_change(now)
            return
        self._finish_band_change(pending, _tr_period_seconds(packet.tr_period), now)

    def _swr_transition_safe(self, pending: PendingDialFrequency, packet: StatusPacket, now: datetime) -> bool:
        recovery = self._swr_recovery
        if (not self.control.armed or not recovery or recovery.phase != "changing_band"
                or recovery.current_band != pending.band or now > pending.deadline
                or packet.mode != pending.mode or packet.transmitting or packet.tx_enabled or self.ptt_unconfirmed
                or packet.dial_frequency not in (pending.origin_hz, pending.frequency_hz)
                or pending.band not in self._swr_recovery_bands(now)):
            return False
        if packet.dial_frequency != pending.frequency_hz:
            return True  # Wait for the new dial without accepting the old one.
        return self._swr_radio_in_rx_on_target(pending)

    def _swr_radio_in_rx_on_target(self, pending: PendingDialFrequency) -> bool:
        if pending.verify_cat:
            observed = self._rotation_readback(pending)
            if observed is None or not abs(observed - pending.frequency_hz) <= 5:
                return False
        cat = getattr(self.ftx1_band_drive, "cat", None)
        if not callable(getattr(cat, "read_ptt", None)):
            return pending.post_tune_audio is None
        return self._read_stop_ptt() is False

    def _observe_manual_band_change(self, packet: StatusPacket, now: datetime) -> None:
        band = BandResolver().resolve(packet.dial_frequency)
        previous_band = self._last_reported_band
        self._last_reported_band = band
        if (
            band is None
            or previous_band is None
            or band == previous_band
            or self._pending_dial_frequency is not None
            or self.status.transmitting
            or self._swr_recovery is not None
            or band in self._swr_excluded_bands
        ):
            return
        # A manual dial change supersedes a queued hop, even off the scan list.
        self.last_band_change_at = now
        if self._timed_band_hopping_enabled() and getattr(self.control, "armed", False):
            self._forced_band_hop_pending_band = None
            self._start_forced_band_hop_dwell(band, now)
        if (
            self._pending_ftx1_band_change is not None
            or self._pending_ftx1_profile_apply is not None
            or self.ftx1_band_drive is None
            or not getattr(self.control, "armed", False)
            or not self.config.ftx1_auto_apply_band_profiles
        ):
            return
        if band.lower() not in self.ftx1_band_drive.profiles and not self._learning_enabled(band):
            LOGGER.info("[DRIVE] No saved drive profile for manually selected %s", band)
            return
        LOGGER.info("[DRIVE] Manual band change detected: restoring saved drive profile for %s", band)
        self._pending_ftx1_band_change = PendingDialFrequency(
            packet.header.instance_id,
            packet.dial_frequency,
            band,
            now + timedelta(seconds=self.config.dial_change_confirmation_timeout_seconds),
            previous_band,
            "manual",
        )
        self._complete_pending_ftx1_band_change(now)

    def _complete_pending_ftx1_band_change(self, now: datetime) -> None:
        pending = self._pending_ftx1_band_change
        if pending is None or self.status.transmitting:
            return
        assert self.ftx1_band_drive is not None
        if pending.band.lower() not in self.ftx1_band_drive.profiles:
            self._pending_ftx1_band_change = None
            if self._learning_enabled(pending.band):
                if not self._start_drive_trial(pending, now):
                    self._stop_drive_trial("cannot establish initial drive")
                return
            if pending.source in ("forced", "dx"):
                self._block_for_unready_band_drive(pending, "no saved destination drive profile")
                return
            self.ftx1_band_drive.apply_profile(pending.band, self.current_tx_audio_attenuation)
            self._finish_band_change(pending, self.status.period, now)
            return
        if self.current_tx_audio_attenuation is None:
            self._query_tx_audio_attenuation_if_needed(pending.instance_id, now)
            return
        self._pending_ftx1_band_change = None
        target = self._ft8_start_attenuation(pending.band, pending.frequency_hz)
        if pending.source == "forced":
            LOGGER.info("[DRIVE] Restoring saved drive profile for %s", pending.band)
            LOGGER.info("[DRIVE] Requesting TX attenuation: %d",
                        target if target is not None else self.ftx1_band_drive.start_attenuation(pending.band))
        applied = self.ftx1_band_drive.apply_profile(
            pending.band,
            self.current_tx_audio_attenuation,
            force_attenuation=pending.source in ("forced", "dx"),
            target_attenuation=target,
        )
        if not applied:
            self._block_for_unready_band_drive(pending, "destination drive profile could not be applied")
            return
        if self.pending_tx_audio_attenuation is not None:
            self._pending_ftx1_profile_apply = pending
            if pending.source != "manual":
                self._tx_audio_attenuation_deadline = now + timedelta(seconds=2)
            if pending.source == "forced":
                LOGGER.info("[DRIVE] Waiting for attenuation confirmation")
            return
        self._finish_band_change(pending, self.status.period, now)

    def _finish_pending_ftx1_profile_apply(self, now: datetime) -> None:
        pending = self._pending_ftx1_profile_apply
        if pending is None or self.pending_tx_audio_attenuation is not None:
            return
        self._pending_ftx1_profile_apply = None
        drive = self.ftx1_band_drive
        profile = drive.profiles.get(pending.band) if drive else None
        if pending.post_tune_audio:
            cut = pending.post_tune_audio
            self._alc_recovery = AlcRecovery(cut.dial, cut.mode, None, cut.reference, cut.expected,
                                             confirmed=True, restored=cut.restored, after_tune=True)
            self._alc_low_run = (None, 0)
            if self._blocked_alc_band == pending.band:
                self._blocked_alc_band = None
            LOGGER.info("[DRIVE] Restarting protected observations after tune on %s ATT=%d", pending.band, cut.expected)
        elif (profile and profile.validated_attenuation is not None
                and drive.start_attenuation(pending.band) > profile.tx_audio_attenuation
                and self.current_tx_audio_attenuation == drive.start_attenuation(pending.band)
                and self.status.dial_frequency == pending.frequency_hz and self.status.mode == "FT8"
                and self.control.armed and self.ap1_controls_available and not self.status.transmitting):
            self._alc_recovery = AlcRecovery(pending.frequency_hz, self.status.mode, None,
                                             profile.validated_attenuation, self.current_tx_audio_attenuation,
                                             confirmed=True, restored=profile.protective_attenuation == self.current_tx_audio_attenuation)
            # Only the matching AP1 acknowledgement clears a stale blocked
            # increase after an explicit restart. Keep all overload limits.
            if pending.source == "arm" and self._alc_recovery.restored and self._blocked_alc_band == pending.band:
                self._blocked_alc_band = None
        if pending.source == "arm":
            self.control.profile_pending = False
            LOGGER.info("[DRIVE] AP1 profile confirmed on ARM band=%s", pending.band)
            return
        if pending.source == "forced":
            LOGGER.info("[BAND-HOP] Drive state ready")
        self._finish_band_change(pending, self.status.period, now)

    def _finish_band_change(self, pending: PendingDialFrequency, period_seconds: int | None, now: datetime) -> None:
        self.adaptive_state = AdaptiveState.BAND_TRIAL
        self.stagnation.reset()
        self.opportunities.reset(pending.band, self.status.mode or "unknown", now)
        self.last_band_change_at = now
        if pending.source == "swr_recovery":
            if self._swr_recovery is not None:
                self._swr_recovery = None
                self._hamlib_swr_fault_latched = False
                self._hamlib_high_swr_samples = 0
                self.antenna_safety_level = "warning"
                self._antenna_event(
                    now,
                    f"Bande {pending.band} confirmée, reprise sans nouvel accord automatique",
                )
                self.last_qso_notice = f"SWR BAND EXCLUDED - resumed on {pending.band} without tune"
            self._band_resume_at = now + timedelta(seconds=period_seconds or 15)
            self._band_resume_band = pending.band
            # Recovery ends in RX. Gate the next transmission on the same
            # fresh destination profile acknowledgement as a new session.
            if not self._prepare_arm_profile():
                return
            profile = self._pending_ftx1_profile_apply
            if profile is not None:
                # The profile is applied through the ARM path. Keep the QSY
                # checks alive until AP1 acknowledges the new attenuation.
                profile.swr_fallback = True
                profile.mode = pending.mode
                profile.verify_cat = pending.verify_cat
            LOGGER.info("[BAND] SWR recovery confirmed=%s without retune", pending.band)
            return
        if pending.source == "dx":
            self._start_forced_band_hop_dwell(pending.band, now)
            self._band_resume_at = now + timedelta(seconds=period_seconds or 15)
            self._band_resume_band = pending.band
            return
        if not self._drive_trial and self._begin_atu100_tune_after_band_change(pending, now):
            return
        if pending.source == "forced":
            self._start_forced_band_hop_dwell(pending.band, now)
            settle_seconds = self.config.forced_band_hop_settle_seconds
            self._band_resume_at = now + timedelta(seconds=settle_seconds)
            self._band_resume_band = pending.band
            LOGGER.info("[BAND-HOP] Confirmed on %s", pending.band)
            LOGGER.info("[BAND-HOP] Settling for %g s", settle_seconds)
        else:
            self._band_resume_at = now + timedelta(seconds=period_seconds or 15)
            self._band_resume_band = None
        LOGGER.info("[BAND] confirmed=%s", pending.band)


    def _requires_band_drive_restore(self, pending: PendingDialFrequency) -> bool:
        # Finish recovery first, then use the pre-transmission profile gate.
        if pending.source == "swr_recovery":
            return False
        return self.ftx1_band_drive is not None and self.config.ftx1_auto_apply_band_profiles

    def _block_for_unready_band_drive(self, pending: PendingDialFrequency, reason: str) -> None:
        self._blocked_band_drive_change = pending
        LOGGER.warning("[BAND-HOP] Drive state for %s is not ready: %s; automatic TX remains blocked", pending.band, reason)

    def _expire_dial_frequency_request(self, now: datetime) -> None:
        pending = self._pending_dial_frequency
        if pending is None or now <= pending.deadline:
            return
        if pending.source == "swr_recovery":
            self._pending_dial_frequency = None
            self._halt_tx(pending.instance_id, "swr_fallback_timeout")
            self._finish_swr_recovery_fault(now, f"confirmation de la bande {pending.band} expirée")
            return
        if self._retry_rotation(pending, now):
            return
        if pending.source == "forced":
            LOGGER.warning("[BAND-HOP] Request to %s / %.3f MHz timed out waiting for Status", pending.band, pending.frequency_hz / 1_000_000)
        else:
            LOGGER.error("[BAND] requested=%d confirmation timeout", pending.frequency_hz)
        self._pending_dial_frequency = None
        self.adaptive_state = AdaptiveState.NORMAL
        self._stop_unconfirmed_rotation("WSJT-X", pending.frequency_hz)
