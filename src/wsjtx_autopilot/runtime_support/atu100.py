"""Bounded AP1 Tune carrier used for the optional external ATU-100."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from wsjtx_autopilot.wsjtx.models import HeartbeatPacket, StatusPacket, TuneStatePacket

from .models import PendingAtu100Tune, PendingDialFrequency

LOGGER = logging.getLogger(__name__)
_ATU100_TUNE_ACK_TIMEOUT = timedelta(seconds=3)
_ATU100_TUNE_DURATION = timedelta(seconds=5)


class Atu100Mixin:
    def _begin_atu100_tune_after_band_change(self, pending: PendingDialFrequency, now: datetime) -> bool:
        """Request a short, acknowledged AP1 Tune carrier for an external ATU-100.

        This deliberately controls only the WSJT-X Tune generator: the tuner is
        external and receives no CAT command from AutoPilot.
        """
        if not self.config.atu100_tune_on_band_change or not self.ap1_controls_available:
            return False
        if (self._pending_atu100_tune or not pending.instance_id or self.status.instance_id != pending.instance_id
                or self.status.dial_frequency != pending.frequency_hz
                or (pending.mode and self.status.mode != pending.mode)
                or self.status.transmitting or self.status.tx_enabled or self.ptt_unconfirmed
                or self._swr_recovery or self._hamlib_swr_fault_latched or self._on_swr_excluded_band()
                or self.manual_swr_active or self._outside_rotation_window(now)):
            LOGGER.warning("[ATU-100] Tune skipped: destination not ready on %s", pending.band)
            return False
        if not self.control.set_tune(pending.instance_id, True):
            self.last_qso_notice = f"ATU-100 Tune refused on {pending.band}"
            LOGGER.warning("[ATU-100] Tune request rejected band=%s", pending.band)
            return False
        self._pending_atu100_tune = PendingAtu100Tune(
            pending.instance_id,
            pending.band,
            now + _ATU100_TUNE_ACK_TIMEOUT,
            stop_at=now + _ATU100_TUNE_DURATION,
        )
        # Keep QSO selection paused until the short carrier has finished.
        self._band_resume_at = now + _ATU100_TUNE_ACK_TIMEOUT + _ATU100_TUNE_DURATION
        self._band_resume_band = pending.band
        self.last_qso_notice = f"ATU-100 Tune requested on {pending.band}"
        LOGGER.info("[ATU-100] Tune requested after confirmed band change band=%s", pending.band)
        return True

    def _guard_atu100_tune(self, packet, endpoint, now: datetime) -> bool:
        """Check deadlines before an incoming acknowledgement or any early return."""
        pending = self._pending_atu100_tune
        if pending is None:
            return True
        if (not self.control.armed or self._outside_rotation_window(now)
                or self._on_swr_excluded_band() or self._hamlib_swr_fault_latched):
            self._stop_uncertain_tune("station unavailable", pending)
            return False
        self._run_pending_atu100_tune(now)
        if self._pending_atu100_tune is None:
            return False
        if isinstance(packet, (TuneStatePacket, StatusPacket, HeartbeatPacket)):
            if packet.header.instance_id != pending.instance_id:
                if isinstance(packet, StatusPacket):
                    self._stop_uncertain_tune("station changed", pending)
                return False
            if endpoint is None or not self.control.accepts_endpoint(pending.instance_id, endpoint):
                return False
            if isinstance(packet, HeartbeatPacket) and "AP1" not in packet.revision.upper():
                # The original AP1 session must still be available to request OFF.
                self._stop_uncertain_tune("AP1 lost", pending)
                return True  # Now let the heartbeat revoke AP1 capabilities.
            if isinstance(packet, StatusPacket) and (
                packet.dial_frequency != self.status.dial_frequency or packet.mode != self.status.mode
                or packet.tx_enabled or packet.tx_watchdog
            ):
                self._stop_uncertain_tune("station changed", pending)
                return False
        return True

    def _observe_atu100_tune_state(self, packet: TuneStatePacket, now: datetime) -> None:
        pending = self._pending_atu100_tune
        if pending is None or packet.header.instance_id != pending.instance_id:
            return
        if packet.active:
            if pending.active_confirmed:
                return
            if now >= pending.ack_deadline:
                self._stop_uncertain_tune("late start", pending)
                return
            pending.active_confirmed = True
            self.last_qso_notice = f"ATU-100 Tune active on {pending.band}"
            LOGGER.info("[ATU-100] Tune active confirmed band=%s", pending.band)
            return
        if pending.active_confirmed:
            self._finish_atu100_tune(now, "stopped by AP1")

    def _run_pending_atu100_tune(self, now: datetime) -> None:
        pending = self._pending_atu100_tune
        if pending is None:
            return
        if not pending.active_confirmed:
            if now >= pending.ack_deadline:
                self._stop_uncertain_tune("start timeout", pending)
            return
        if pending.stop_at is not None and now >= pending.stop_at:
            if pending.stop_requested or now >= pending.stop_at + _ATU100_TUNE_ACK_TIMEOUT:
                self._stop_uncertain_tune("stop timeout", pending)
            elif not self.control.set_tune(pending.instance_id, False):
                self._stop_uncertain_tune("stop refused", pending)
            else:
                pending.stop_requested = True
                # Neither a delayed ON nor a stalled event loop buys extra time.
                pending.stop_at += _ATU100_TUNE_ACK_TIMEOUT

    def _stop_uncertain_tune(self, reason: str, pending: PendingAtu100Tune) -> None:
        LOGGER.error("[ATU-100] %s band=%s", reason, pending.band)
        self.operator_stop("atu100_unconfirmed", "ATU-100")
        self.last_qso_notice = f"ATU-100 Tune unconfirmed on {pending.band} ({reason})"

    def _finish_atu100_tune(self, now: datetime, detail: str) -> None:
        pending = self._pending_atu100_tune
        if pending is None:
            return
        self._pending_atu100_tune = None
        self._band_resume_at = now + timedelta(seconds=self.status.period or 15)
        self._band_resume_band = pending.band
        self.last_qso_notice = f"ATU-100 Tune complete on {pending.band} ({detail})"
        LOGGER.info("[ATU-100] Tune complete band=%s detail=%s", pending.band, detail)
