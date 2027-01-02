"""Confirmed TX audio attenuation and band-profile application."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.worked.bands import BandResolver

LOGGER = logging.getLogger(__name__)
_ATTENUATION_QUERY_INTERVAL = timedelta(seconds=2)


@dataclass(frozen=True)
class PendingProfileSave:
    band: str
    deadline: datetime


class AttenuationMixin:
    def set_tx_audio_attenuation_confirmed(self, attenuation: int, timeout_seconds: float = 2.0) -> bool:
        if not 0 <= attenuation <= 450:
            LOGGER.info("[DRIVE] action skipped reason=OUT_OF_BOUNDS")
            return False
        if self.status.transmitting:
            LOGGER.info("[DRIVE] action skipped reason=TX_ACTIVE")
            return False
        if not self.status.instance_id:
            LOGGER.info("[DRIVE] action skipped reason=ATTENUATION_UNKNOWN")
            return False
        if self.pending_tx_audio_attenuation is not None:
            LOGGER.info("[DRIVE] action skipped reason=PENDING_CONFIRMATION")
            return False
        if not isinstance(self.control, WsjtxUdpControl) or not self.control.set_tx_audio_attenuation(self.status.instance_id, attenuation):
            LOGGER.info("[DRIVE] action skipped reason=AP1_SEND_FAILED")
            return False
        LOGGER.info("[DRIVE] applying attenuation %s -> %d", self.current_tx_audio_attenuation, attenuation)
        self._paused_audio = None
        self.pending_tx_audio_attenuation = attenuation
        self._tx_audio_attenuation_deadline = datetime.now(timezone.utc) + timedelta(seconds=timeout_seconds)
        LOGGER.info("[WSJTX] Request TX attenuation=%d", attenuation)
        return True

    def _request_ftx1_profile_attenuation(self, attenuation: int) -> bool:
        """Apply a user-saved attenuation only while WSJT-X is confirmed in RX."""
        return not self.status.transmitting and self.set_tx_audio_attenuation_confirmed(attenuation)

    def _observe_tx_audio_attenuation(self, attenuation: int, now: datetime) -> None:
        previous = self.current_tx_audio_attenuation
        requested = self.pending_tx_audio_attenuation
        LOGGER.info("[WSJTX] AP1 attenuation state packet received value=%d", attenuation)
        if previous != attenuation:
            self._paused_audio = None
            self._alc_low_run = (None, 0)
            if self._hamlib_tx_active:
                # Even a manual round trip back to the original ATT mixes levels.
                self._tx_initial_att = None
            step = self._ft8_step
            if (step and requested == attenuation == step.expected and previous == step.before
                    and self._tx_audio_attenuation_deadline and now <= self._tx_audio_attenuation_deadline
                    and self.control.armed and self.ap1_controls_available and not self.status.transmitting
                    and not self._band_transition_pending() and self.status.dial_frequency == step.dial
                    and self.status.mode == "FT8"):
                step.confirmed = True
            else:
                self._ft8_step = None
        recovery = self._alc_recovery
        if recovery and requested == attenuation == recovery.expected and not recovery.confirmed:
            if (self._tx_audio_attenuation_deadline and now <= self._tx_audio_attenuation_deadline
                    and getattr(self.control, "armed", False) and not self.status.transmitting
                    and self.status.dial_frequency == recovery.dial and self.status.mode == recovery.mode
                    and not self._band_transition_pending() and self.ap1_controls_available):
                recovery.confirmed = True
                band = BandResolver().resolve(recovery.dial)
                if self.ftx1_band_drive and band and previous is not None and attenuation > previous:
                    self.ftx1_band_drive.remember_cut(band, attenuation)
            else:
                self._alc_recovery = None
        elif recovery and previous != attenuation:
            self._alc_recovery = None
        self.current_tx_audio_attenuation = attenuation
        self.tx_audio_attenuation_last_update = now
        LOGGER.info("[WSJTX] current_tx_audio_attenuation=%d", self.current_tx_audio_attenuation)
        if requested == attenuation:
            self.pending_tx_audio_attenuation = None
            self._tx_audio_attenuation_deadline = None
            LOGGER.info("[WSJTX] TX attenuation confirmed=%d", attenuation)
            band, self._pending_alc_profile_band = self._pending_alc_profile_band, None
            if (band and self.ftx1_band_drive is not None and getattr(self.control, "armed", False)
                    and self.config.ftx1_alc_control_enabled and not self.status.transmitting
                    and not self._band_transition_pending() and self.status.dial_frequency
                    and BandResolver().resolve(self.status.dial_frequency) == band):
                stored = self.ftx1_band_drive.profiles.get(band)
                if stored is None or attenuation >= stored.tx_audio_attenuation:
                    self.ftx1_band_drive.update_profile_attenuation(band, attenuation)
        elif previous is not None and previous != attenuation:
            LOGGER.info("[WSJTX] Manual TX attenuation change %d -> %d", previous, attenuation)
        else:
            LOGGER.info("[WSJTX] TX attenuation state=%d", attenuation)
        pending_save, self._pending_profile_save = self._pending_profile_save, None
        if pending_save is not None and self.ftx1_band_drive is not None:
            if (now >= pending_save.deadline or self._band_transition_pending()
                    or self.status.transmitting or self.status.tx_enabled or self._swr_recovery
                    or not self.ap1_controls_available or requested is not None
                    or BandResolver().resolve(self.status.dial_frequency or 0) != pending_save.band):
                LOGGER.warning("[BAND-DRIVE] Profile save cancelled: station changed or query expired")
                return
            self.ftx1_band_drive.save_current_profile(pending_save.band, attenuation)

    def _query_tx_audio_attenuation_if_needed(self, instance_id: str, now: datetime) -> None:
        if (
            not instance_id
            or not self.ap1_controls_available
            or self.current_tx_audio_attenuation is not None
            or not isinstance(self.control, WsjtxUdpControl)
        ):
            return
        if (
            self._attenuation_query_instance_id == instance_id
            and self._last_attenuation_query_at is not None
            and now - self._last_attenuation_query_at < _ATTENUATION_QUERY_INTERVAL
        ):
            return
        self._attenuation_query_instance_id = instance_id
        self._last_attenuation_query_at = now
        if self.control.query_tx_audio_attenuation(instance_id):
            LOGGER.info("[WSJTX] AP1 attenuation query sent")

    def invalidate_tx_audio_attenuation_state(self, reason: str) -> None:
        self._ft8_step = None
        self._paused_audio = None
        if self.current_tx_audio_attenuation is not None:
            LOGGER.info("[WSJTX] current_tx_audio_attenuation invalidated: %s", reason)
        self._alc_low_run = (None, 0)
        self._alc_recovery = None
        self.current_tx_audio_attenuation = None
        self.tx_audio_attenuation_last_update = None
        self.pending_tx_audio_attenuation = None
        self._tx_audio_attenuation_deadline = None
        self._attenuation_query_instance_id = ""
        self._last_attenuation_query_at = None
        self._pending_profile_save = None
        self._pending_alc_profile_band = None
