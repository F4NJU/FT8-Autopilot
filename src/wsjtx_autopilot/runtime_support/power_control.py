"""One RX decision per complete FT8 transmission on an identified FTX-1."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from math import ceil, isfinite
from statistics import median

from wsjtx_autopilot.config.settings import FTX1_POWER_WATTS
from wsjtx_autopilot.ftx1 import MAX_ATT_DEVIATION
from wsjtx_autopilot.tx_diagnostics import POWER_HIGH, TxDiagnosis

LOGGER = logging.getLogger(__name__)


def whole_watts(target: float | None) -> int | None:
    """Hamlib's power2mW sometimes truncates an integer setpoint by one mW."""
    if target is None or not isfinite(target):
        return None
    watts = round(target)
    return watts if watts in FTX1_POWER_WATTS and target in (watts, watts - 0.001) else None


@dataclass(slots=True)
class PowerStep:
    dial: int
    watts: int
    before: int
    expected: int
    output: float
    confirmed: bool = False


@dataclass(frozen=True, slots=True)
class Decision:
    attenuation: int
    reason: str
    settled: bool = False


def minimum_output(target: int) -> float:
    return max(0.80 * target, target - 10)


def regulate(current: int, target: int, power: tuple[float, ...], alc: tuple[float, ...],
             max_alc: float, step: int, floor: int, previous: PowerStep | None) -> Decision:
    """A lower ATT increases audio. Never probe a known bad level twice."""
    output = median(power)
    ratio = output / target
    quiet = max(alc) <= min(0.25, max_alc)
    minimum = minimum_output(target)
    aim = max(0.90 * target, target - 5)
    spread = max(power) - min(power)
    steady = spread <= max(1.0, 0.10 * target)
    falling = len(power) >= 9 and median(power[:3]) - median(power[-3:]) > max(0.5, 0.04 * target)
    high_alc = median(alc) > max_alc or (len(alc) >= 9 and min(alc[-3:]) > max_alc)
    clean = steady and max(alc) <= max_alc and max(power) <= POWER_HIGH * target
    if previous:
        # Meter quantisation alone is not a reversal. A large step with no
        # response, falling PO or rising ALC is a reason to stop pushing.
        change = output - previous.output
        flat = (previous.before - current >= 4 or previous.output >= minimum) and change <= 0.005 * target
        if (clean and (falling or change < -0.02 * target or flat)) or high_alc or output > target:
            return Decision(previous.before, "back to last clean ATT")
    if output > target or high_alc:
        return Decision(min(450, current + 1), "trim drive")
    if not clean or falling:
        return Decision(current, "unstable frame")
    if output >= aim or (output >= minimum and (not quiet or current <= floor)):
        return Decision(current, "settled", settled=True)
    if current <= floor:
        return Decision(current, "limit reached")
    # Default step 3 gives up to 0.6 dB, then 0.4, 0.2 and 0.1 dB.
    delta = 6 if ratio < 0.65 else 4 if ratio < 0.75 else 2 if ratio < 0.80 else 1
    delta = min(delta, 2 * step) if quiet else 1
    if floor:
        delta = min(delta, max(1, (current - floor + 1) // 2))
    return Decision(max(floor, current - delta), "increase drive")


class PowerControlMixin:
    def _ft8_control_available(self) -> bool:
        cat = getattr(self.ftx1_band_drive, "cat", None)
        return bool(self.config.ftx1_hamlib_enabled and self.config.ftx1_alc_control_enabled
                    and self.config.ftx1_swr_protection_enabled and self.status.mode == "FT8"
                    and getattr(cat, "is_ftx1", False) is True)

    def _drive_floor(self, band: str, target: float | None) -> int:
        floor = self._alc_floor.get((band, self.status.mode, target), 0)
        if target is not None and isfinite(target) and target in (ceil(target), ceil(target) - 0.001):
            watts = ceil(target)
            for value in (watts, watts - 0.001):
                floor = max(floor, self._alc_floor.get((band, self.status.mode, value), 0))
        return floor

    def _ft8_start_attenuation(self, band: str, dial: int) -> int | None:
        """If the requested watts cannot be verified, keep every session cut."""
        if self.status.mode != "FT8":
            return None
        watts = self._ft8_setpoint = self._ft8_rx_watts(band, dial)
        drive = self.ftx1_band_drive
        if watts is None:
            fallback = drive.start_attenuation(band)
            for (cut_band, _), cut in self._ft8_cuts.items():
                if cut_band == band:
                    fallback = max(fallback, cut)
            for (cut_band, mode, _), limit in self._alc_floor.items():
                if cut_band == band and mode == "FT8":
                    fallback = max(fallback, limit)
            return fallback
        profile = drive.profiles[band]
        reference = profile.validated_attenuation
        start = drive.power_level(band, watts)
        if start is None:
            start = profile.tx_audio_attenuation
            if profile.protective_attenuation:
                start = min(profile.protective_attenuation, max(start, reference + 2))
        start = max(start, self._drive_floor(band, watts), self._ft8_cuts.get((band, watts), 0))
        LOGGER.info("[DRIVE] FT8 start %s %dW ATT=%d reference=%d generic=%d",
                    band, watts, start, reference, drive.start_attenuation(band))
        return start

    def _ft8_profile_snapshot(self, snapshot, band):
        """Report the selected power profile without polling CAT from the UI."""
        drive = self.ftx1_band_drive
        watts = self._ft8_setpoint
        if not watts or band not in drive.profiles:
            return
        learned = drive.power_level(band, watts)
        if learned is not None:
            snapshot["saved_tx_audio_attenuation"] = learned
        cut = self._ft8_cuts.get((band, watts))
        snapshot["protective_start"] = cut
        step = self._ft8_step
        current = self.current_tx_audio_attenuation
        if (self._alc_recovery and self._alc_recovery.confirmed and self._alc_recovery.expected == current):
            snapshot["protective_start"] = current
        if (current is not None and (current == cut or (step and step.confirmed and step.expected == current))
                and not drive.anomalous(band, drive.profiles[band].tx_audio_attenuation)):
            snapshot["profile_warning"] = False

    def _ft8_rx_watts(self, band: str, dial: int) -> int | None:
        drive = self.ftx1_band_drive
        if (not self._ft8_control_available() or not self.config.ftx1_auto_apply_band_profiles
                or self.status.transmitting or self.status.tx_enabled or self.ptt_unconfirmed
                or self._swr_recovery or self._hamlib_swr_fault_latched or band in self._swr_excluded_bands
                or self.status.dial_frequency != dial or not self.ap1_controls_available):
            return None
        profile = drive.profiles[band]
        reference = profile.validated_attenuation
        if reference is None or drive.anomalous(band, profile.tx_audio_attenuation):
            return None
        cat = drive.cat
        try:
            actual = cat.read_frequency()
            if (not actual or abs(actual - dial) > 5 or self._read_stop_ptt() is not False
                    or cat.swr_protection_capability() != "numeric"):
                return None
            watts = whole_watts(cat.read_requested_power_watts(dial, "FT8"))
            if not watts or getattr(cat, "last_power_request_invalid", False) or cat.read_configured_power() != watts:
                return None
        except (OSError, ValueError, OverflowError):
            return None
        return watts

    def _ft8_frame_verified(self, band, watts, count):
        start = self._hamlib_tx_started_at
        last = self.last_tx_measurement
        if (not watts or not start or not last or not self._last_runtime_at
                or not self.ap1_controls_available or self.ptt_unconfirmed or self.status.transmitting
                or self._band_transition_pending() or band in self._swr_excluded_bands
                or self._tx_ptt != [True, True, True] or self._tx_swr_unverified
                or not 12 <= (self._last_runtime_at - start).total_seconds() <= 15
                or (last[0] - start).total_seconds() < 10 or last[1] != self._tx_dial
                or count < 5 or self._recovery_samples != count):
            return False
        try:
            return self.ftx1_band_drive.cat.read_configured_power() == watts
        except (OSError, ValueError):
            return False

    def _ft8_correction(self, band, watts, current, power_samples, samples, previous) -> Decision | None:
        drive = self.ftx1_band_drive
        profile = drive.profiles.get(band)
        reference = profile.validated_attenuation if profile else None
        trial = self._drive_trial
        recovery = self._alc_recovery
        if not self._ft8_frame_verified(band, watts, len(power_samples)):
            self.last_tx_diagnosis = TxDiagnosis(
                "Trame ou consigne non vérifiée · niveau maintenu · {}", self.last_tx_diagnosis.details, True,
            )
            LOGGER.info("[DRIVE] FT8 held: frame or setpoint not verified")
            if trial:
                self._skip_drive_trial("incomplete FT8 frame or setpoint")
            return
        floor = self._drive_floor(band, watts)
        decision = regulate(current, watts, power_samples, samples, self.config.ftx1_alc_maximum,
                            self.config.ftx1_alc_attenuation_step, floor, previous)
        requested, direction = decision.attenuation, decision.reason
        if requested < current:
            # Sparse meter polls or elevated but permitted SWR only
            # justify fine adjustments. Never cross the reference guard.
            if len(power_samples) < 10 or self.last_tx_measurement[3] > 1.5:
                requested = max(requested, current - 1)
            if reference is not None:
                requested = max(requested, reference - MAX_ATT_DEVIATION + 1)
                if requested >= current:
                    self._blocked_alc_band = band
                    return
        if requested == current:
            LOGGER.info("[DRIVE] FT8 ATT=%d %s at %.1f/%d W", current, direction, median(power_samples), watts)
            if decision.settled:
                if trial or reference is None:
                    drive.update_profile_attenuation(band, current, validated=True)
                    self._drive_trial = None
                drive.remember_power_level(band, watts, current)
                if drive.power_level(band, watts) == current:
                    self._ft8_cuts.pop((band, watts), None)
                elif recovery or previous or self._ft8_cuts.get((band, watts)) == current:
                    # A safe level outside the persistent reference guard
                    # remains usable for this band and power this session.
                    self._ft8_cuts[band, watts] = current
                self._ft8_step = None
                self._alc_recovery = None
                if self._blocked_alc_band == band:
                    self._blocked_alc_band = None
                self.last_tx_diagnosis = TxDiagnosis(
                    "Niveau stable · {}", self.last_tx_diagnosis.details, False,
                )
            elif direction == "limit reached":
                self.last_tx_diagnosis = TxDiagnosis(
                    "Niveau maintenu · surcharge au cran supérieur · {}", self.last_tx_diagnosis.details, False,
                )
            return
        if requested < current:
            # Only a known protective start or a confirmed step from it may
            # move back towards the reference from outside its normal span.
            protected = recovery or previous or self._ft8_cuts.get((band, watts)) == current
            if drive.unsafe_increase(band, current, requested) and not (
                    protected and reference is not None and requested >= reference
                    and not drive.anomalous(band, profile.tx_audio_attenuation)):
                self._blocked_alc_band = band
                LOGGER.warning("[DRIVE] Unverified outlying FT8 ATT on %s", band)
                return
            if trial and trial.initial - requested >= MAX_ATT_DEVIATION:
                self._skip_drive_trial("learning drive limit")
                return
        return Decision(requested, direction)
