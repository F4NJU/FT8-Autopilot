"""Learn a missing drive profile on ordinary transmissions, never by keying the rig."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.ftx1 import FTX1_BANDS
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.wsjtx.models import HeartbeatPacket, StatusPacket, TxAudioAttenuationStatePacket

from .hamlib_meters import AlcRecovery
from .models import PendingDialFrequency, PostTuneAudio

LOGGER = logging.getLogger(__name__)


@dataclass
class PausedAudio:
    """Keep the origin of an acknowledged cut, never the evidence from previous TXs."""

    band: str
    cut: PostTuneAudio
    power: float | None
    reason: str = "dial"
    idle_since: datetime | None = None
    deadline: datetime | None = None


@dataclass
class DriveTrial:
    band: str
    dial: int
    mode: str
    instance: str
    initial: int
    expected: int
    samples: list[tuple[float, float]] = field(default_factory=list)


class DriveLearningMixin:
    def _learning_enabled(self, band: str) -> bool:
        cat = getattr(self.ftx1_band_drive, "cat", None)
        return bool(
            band in FTX1_BANDS and self.config.ftx1_auto_apply_band_profiles
            and self.config.ftx1_hamlib_enabled and self.config.ftx1_alc_control_enabled
            and self.config.ftx1_swr_protection_enabled and isinstance(self.control, WsjtxUdpControl)
            and all(callable(getattr(cat, method, None)) for method in (
                "read_frequency", "read_ptt", "read_power", "read_alc", "read_swr",
                "read_requested_power_watts", "swr_protection_capability",
            ))
        )

    def _start_drive_trial(self, pending: PendingDialFrequency, now: datetime) -> bool:
        band = pending.band
        current = self.current_tx_audio_attenuation
        if (not self._learning_enabled(band) or not self.control.armed or not self.ap1_controls_available
                or self.status.instance_id != pending.instance_id or self.status.dial_frequency != pending.frequency_hz
                or self.status.mode not in ("FT8", "FT4") or self.status.transmitting or self.status.tx_enabled
                or current is None or self.pending_tx_audio_attenuation is not None
                or self._swr_recovery or self._hamlib_swr_fault_latched or self.ptt_unconfirmed
                or band in self._swr_excluded_bands or band in self._learning_excluded):
            return False
        cat = self.ftx1_band_drive.cat
        try:
            dial = cat.read_frequency()
            if (self._read_stop_ptt() is not False or not dial or abs(dial - pending.frequency_hz) > 5
                    or cat.swr_protection_capability() != "numeric"):
                return False
            power = cat.read_requested_power_watts(dial, self.status.mode)
            if not power or not math.isfinite(power) or power <= 0:
                return False
        except (OSError, ValueError):
            return False
        # Units are tenths of a dB. More attenuation means less drive.
        references = [p.validated_attenuation for p in self.ftx1_band_drive.profiles.values()
                      if p.validated_attenuation is not None]
        initial = min(450, max(60, current, max(references, default=64) + 6))
        if not self.set_tx_audio_attenuation_confirmed(initial):
            return False
        self._drive_trial = DriveTrial(band, pending.frequency_hz, self.status.mode, pending.instance_id, initial, initial)
        self._alc_low_run = (None, 0)
        self._pending_alc_profile_band = None
        self._pending_ftx1_profile_apply = pending
        pending.deadline = self._tx_audio_attenuation_deadline = now + timedelta(seconds=2)
        self.control.profile_pending = True
        LOGGER.info("[DRIVE] Learning %s, waiting for AP1 ATT=%d", band, initial)
        return True

    def _interrupted_protected_audio(self) -> PostTuneAudio | None:
        cut = self._alc_recovery
        if (not cut or not cut.confirmed or self.pending_tx_audio_attenuation is not None
                or self.current_tx_audio_attenuation != cut.expected or not self.ap1_controls_available
                or self.status.dial_frequency != cut.dial or self.status.mode != cut.mode):
            return None
        return PostTuneAudio(self.status.instance_id, cut.dial, cut.mode, cut.reference, cut.expected, cut.restored)

    def _post_tune_audio_matches(self, band: str, cut: PostTuneAudio) -> bool:
        drive = self.ftx1_band_drive
        profile = drive.profiles.get(band) if drive else None
        return bool(
            profile and self.control.armed and self.ap1_controls_available
            and self.config.ftx1_alc_control_enabled and self.config.ftx1_swr_protection_enabled
            and self.status.instance_id == cut.instance_id and self.status.dial_frequency == cut.dial
            and self.status.mode == cut.mode and not self.status.transmitting and not self.status.tx_enabled
            and not self.ptt_unconfirmed and band not in self._swr_excluded_bands
            and self.current_tx_audio_attenuation == cut.expected
            and profile.validated_attenuation == cut.reference and cut.expected > cut.reference
            and not drive.anomalous(band, profile.tx_audio_attenuation)
            and (not cut.restored or profile.protective_attenuation == cut.expected)
        )

    def _pause_protected_audio(self, *, disarmed: bool = False) -> None:
        cut = self._interrupted_protected_audio()
        if cut and cut.mode == "FT8" and cut.expected > cut.reference and self.ftx1_band_drive:
            band = BandResolver().resolve(cut.dial)
            if band:
                self._paused_audio = PausedAudio(band, cut, self._alc_recovery.power)
                LOGGER.info("[DRIVE] Protected ATT=%d paused on %s at %d Hz", cut.expected, band, cut.dial)
        if disarmed and self._paused_audio:
            # Display only. Arming must use the band's usual protected start.
            self._paused_audio.reason = "disarmed"
            self._paused_audio.deadline = None

    def _paused_audio_in_rx(self, paused: PausedAudio) -> bool:
        """Corroborate WSJT-X twice, before and after the read-only AP1 request."""
        cat = self.ftx1_band_drive.cat
        try:
            dial = cat.read_frequency()
            return bool(dial and abs(dial - paused.cut.dial) <= 5 and self._read_stop_ptt() is False
                        and cat.swr_protection_capability() == "numeric"
                        and paused.power and paused.power > 0 and math.isfinite(paused.power)
                        and cat.read_requested_power_watts(paused.cut.dial, paused.cut.mode) == paused.power
                        and not getattr(cat, "last_power_request_invalid", False))
        except (OSError, ValueError):
            return False

    def _observe_paused_audio(self, packet, endpoint, now: datetime) -> None:
        paused = self._paused_audio
        cut = paused.cut
        band = paused.band
        drive = self.ftx1_band_drive
        profile = drive.profiles.get(band) if drive else None
        if (not profile or not self.ap1_controls_available or self.status.instance_id != cut.instance_id
                or self.status.mode != cut.mode or self.current_tx_audio_attenuation != cut.expected
                or not self.status.dial_frequency or BandResolver().resolve(self.status.dial_frequency) != band
                or profile.validated_attenuation != cut.reference or drive.anomalous(band, profile.tx_audio_attenuation)
                or self._swr_recovery or self._hamlib_swr_fault_latched
                or self._alc_recovery or self._drive_trial or self.pending_tx_audio_attenuation is not None):
            self._paused_audio = None
            return
        if paused.reason in ("disarmed", "unverified"):
            return
        # A QSY may time out with CAT and WSJT-X reporting different dials.
        # Retain the origin for the disarmed display, never for a new session.
        if (self._band_transition_pending() or not self._learning_enabled(band)
                or not self.control.armed or band in self._swr_excluded_bands
                or self.ptt_unconfirmed or self.manual_swr_active or self._pending_profile_save
                or (paused.deadline and now >= paused.deadline)):
            paused.reason = "unverified"
            return
        if not isinstance(packet, (StatusPacket, TxAudioAttenuationStatePacket)):
            return
        if (not endpoint or packet.header.instance_id != cut.instance_id
                or not self.control.accepts_endpoint(cut.instance_id, endpoint)):
            return
        if (not self._post_tune_audio_matches(band, cut) or self._qso_in_progress()
                or self._pending_watchdog_halt or self._watchdog_resume_at or self._rotation_settling(now)
                or self._hamlib_tx_active or not self._last_heartbeat_at
                or not 0 <= (now - self._last_heartbeat_at).total_seconds() <= 30):
            paused.idle_since = None
            if paused.deadline:
                paused.reason = "unverified"
            else:
                paused.reason = "dial" if self.status.dial_frequency != cut.dial else "waiting"
            return
        if paused.deadline:
            if not isinstance(packet, TxAudioAttenuationStatePacket):
                return
            if packet.attenuation != cut.expected or not self._paused_audio_in_rx(paused):
                paused.reason = "unverified"
                return
            self._paused_audio = None
            self._alc_low_run = (None, 0)
            # Never grant the two-frame shortcut again after a dial change.
            self._alc_recovery = AlcRecovery(cut.dial, cut.mode, paused.power, cut.reference,
                                             cut.expected, confirmed=True)
            if self._blocked_alc_band == band:
                self._blocked_alc_band = None
            LOGGER.info("[DRIVE] Protected ATT=%d verified back on %d Hz. Starting from zero", cut.expected, cut.dial)
        elif isinstance(packet, StatusPacket):
            paused.reason = "waiting"
            if paused.idle_since is None:
                paused.idle_since = now
            elif now - paused.idle_since >= timedelta(seconds=2):
                if self._paused_audio_in_rx(paused) and self.control.query_tx_audio_attenuation(cut.instance_id):
                    paused.deadline = now + timedelta(seconds=2)
                    LOGGER.info("[DRIVE] Back on %d Hz. Checking AP1 ATT=%d", cut.dial, cut.expected)
                else:
                    paused.reason = "unverified"

    def _learn_after_swr_recovery(self, band: str | None, cut: PostTuneAudio | None, now: datetime) -> None:
        if not band:
            return
        if cut is None:
            if self._learning_enabled(band) and band not in self.ftx1_band_drive.profiles:
                self._prepare_arm_profile()
            return
        # A profile write could raise drive if the slider moved during tuning.
        # Query only, using the normal ARM barrier until the matching AP1 reply.
        if (not self._post_tune_audio_matches(band, cut) or self._band_transition_pending()
                or self.pending_tx_audio_attenuation is not None or self._pending_profile_save is not None):
            self._reject_arm_profile("station changed before confirmation")
            return
        if (not isinstance(self.control, WsjtxUdpControl)
                or not self.control.query_tx_audio_attenuation(cut.instance_id)):
            self._reject_arm_profile("AP1 unavailable")
            return
        self._pending_alc_profile_band = None
        self.pending_tx_audio_attenuation = cut.expected
        self._tx_audio_attenuation_deadline = now + timedelta(seconds=2)
        self._pending_ftx1_profile_apply = PendingDialFrequency(
            cut.instance_id, cut.dial, band, self._tx_audio_attenuation_deadline, None, "arm",
            mode=cut.mode, verify_cat=True, post_tune_audio=cut,
        )
        self.control.profile_pending = True
        LOGGER.info("[DRIVE] After SWR tune on %s, checking AP1 ATT=%d", band, cut.expected)

    def _check_drive_trial(self, packet, now, endpoint) -> bool:
        trial = self._drive_trial
        if trial is None:
            return True
        if self._swr_recovery or self._hamlib_swr_fault_latched:
            self._drive_trial = None
            return True
        if (self.pending_tx_audio_attenuation is not None and self._tx_audio_attenuation_deadline is not None
                and now >= self._tx_audio_attenuation_deadline):
            self._stop_drive_trial("AP1 timeout")
            return False
        if isinstance(packet, (HeartbeatPacket, StatusPacket, TxAudioAttenuationStatePacket)):
            if packet.header.instance_id != trial.instance or not self.control.accepts_endpoint(trial.instance, endpoint):
                return False
        if isinstance(packet, HeartbeatPacket) and "AP1" not in packet.revision.upper():
            self._stop_drive_trial("AP1 unavailable")
            return False
        if isinstance(packet, StatusPacket):
            if (packet.dial_frequency != trial.dial or packet.mode != trial.mode):
                if (self.pending_tx_audio_attenuation is not None or packet.transmitting or packet.tx_enabled
                        or self.status.transmitting):
                    self._stop_drive_trial("station changed")
                    return False
                self._drive_trial = None
            elif self.pending_tx_audio_attenuation is not None and (
                    packet.transmitting or (packet.tx_enabled and self._pending_ftx1_profile_apply)):
                self._stop_drive_trial("TX before confirmation")
                return False
        if isinstance(packet, TxAudioAttenuationStatePacket):
            if packet.attenuation != trial.expected:
                if self.pending_tx_audio_attenuation is None:
                    self._stop_drive_trial("unexpected attenuation")
                return False
            if self.pending_tx_audio_attenuation is not None and self._pending_ftx1_profile_apply:
                dial = self._rotation_readback(self._pending_ftx1_profile_apply)
                if (not dial or abs(dial - trial.dial) > 5 or self._read_stop_ptt() is not False
                        or self.status.tx_enabled or self.status.transmitting):
                    self._stop_drive_trial("RX or dial unconfirmed")
                    return False
                self.control.profile_pending = False
        return True

    def _stop_drive_trial(self, reason: str) -> None:
        LOGGER.warning("[DRIVE] Learning stopped: %s", reason)
        self._learning_failed = True
        self.fail_safe_disarm("drive_learning_unconfirmed", "drive_learning")

    def _skip_drive_trial(self, reason: str) -> None:
        trial = self._drive_trial
        LOGGER.warning("[DRIVE] Learning suspended on %s: %s", trial.band, reason)
        self._drive_trial = None
        self._learning_excluded.add(trial.band)
        self._alc_low_run = (None, 0)
        self.engine.clear_candidates()
        if (not self._halt_tx(trial.instance, "drive_learning_failed") or self._read_stop_ptt() is not False
                or not self._timed_band_hopping_enabled() or self.stop_after_qso):
            self._learning_failed = True
            self._disarm_control("drive_learning_failed", "drive_learning")
            return
        self.engine.abort_qso("drive learning failed")
        self.finalization.close("drive learning failed")
        self.control.profile_pending = True
        self._learning_skip_deadline = self._last_runtime_at + timedelta(seconds=8)

    def _resume_after_drive_failure(self, now: datetime) -> None:
        if now >= self._learning_skip_deadline or self.ptt_unconfirmed or self._swr_recovery:
            self._stop_drive_trial("RX not confirmed after learning")
            return
        if self._rotation_settling(now) or self.status.transmitting or self.status.tx_enabled:
            return
        bands = self._forced_band_hop_bands(now)
        order = list(self.config.forced_band_hop_bands)
        if self.config.forced_band_hopping_enabled and self._forced_band_hop_dwell_band in order:
            index = order.index(self._forced_band_hop_dwell_band) + 1
            bands = tuple(b for b in order[index:] + order[:index] if b in bands)
        self._learning_skip_deadline = None
        self.control.profile_pending = False
        if not bands or self._read_stop_ptt() is not False:
            self._learning_failed = True
            self._disarm_control("drive_learning_no_destination", "drive_learning")
            return
        target = bands[0]
        if not self._request_band_change(target, self._band_frequency(target, self.status.mode), now, "forced"):
            self._learning_failed = True
            self._disarm_control("drive_learning_rotation_failed", "drive_learning")
