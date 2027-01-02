"""Hamlib TX meter sampling and ALC drive regulation."""

from __future__ import annotations

import logging
import math
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta

from wsjtx_autopilot.ftx1 import MAX_ATT_DEVIATION
from wsjtx_autopilot.tx_diagnostics import (
    POWER_HIGH,
    POWER_LOW,
    TxDiagnosis,
    diagnose_tx,
    sustained_high_alc,
    sustained_saturation,
    valid_pairs,
)
from wsjtx_autopilot.worked.bands import BandResolver

from .power_control import PowerControlMixin, PowerStep, minimum_output, whole_watts

LOGGER = logging.getLogger(__name__)
_SWR_TUNE_MIN_RF_WATTS = 0.25


@dataclass(frozen=True, slots=True)
class LowStartFrame:
    ended: datetime
    watts: float
    step: int
    repeatable: bool = True

    def comparable(self, previous: LowStartFrame, target: float) -> bool:
        return (28 <= (self.ended - previous.ended).total_seconds() <= 32
                and abs(self.watts - previous.watts) <= 0.05 * target
                and ((self.repeatable and previous.repeatable)
                     or (self.step == previous.step and max(self.watts, previous.watts) < 0.75 * target)))


@dataclass
class AlcRecovery:
    """A protective AP1 correction, never an arbitrary change of the audio slider."""

    dial: int
    mode: str
    power: float | None
    reference: int
    expected: int
    confirmed: bool = False
    stable: int = 0
    conservative: int = 0
    restored: bool = False
    low_start: LowStartFrame | None = None
    ramp_from_watts: float | None = None
    after_tune: bool = False


def _complete_drive_frame(readings):
    """Only one final zero can be attributed to PTT release."""
    active = readings[:-1] if readings and readings[-1][0] == 0 else readings
    return bool(active) and all(
        p is not None and math.isfinite(p) and p >= 1
        and a is not None and math.isfinite(a) and 0 <= a <= 1
        for p, a in active
    )


def _low_start_frame(ended, power, alc, median, target, max_alc, ramp_from, after_tune) -> LowStartFrame | None:
    """Require a measured gain on each frame after a confirmed increase."""
    if len(power) < 10 or max(alc) > min(0.25, max_alc - 0.04):
        return None
    if ramp_from is not None and not 0.01 * target <= median - ramp_from <= 0.08 * target:
        return None
    low, high = min(power), max(power)
    if not after_tune and high - low <= 0.08 * target:
        if 0.55 * target <= median < 0.65 * target and 0.50 * target <= low and high < 0.70 * target:
            return LowStartFrame(ended, median, 3)
        if 0.65 * target <= median < 0.80 * target and 0.60 * target <= low and high < 0.80 * target:
            return LowStartFrame(ended, median, 2)
    # Keep the original one-off start, including after a successful tune.
    if ramp_from is None and 0.60 * target <= low and high < 0.80 * target and median < 0.75 * target:
        return LowStartFrame(ended, median, 2, repeatable=False)
    return None


def _settled_after_cut(samples, ceiling):
    """Allow only a brief declining onset when saving a *lower* drive setting."""
    if max(samples) <= ceiling:
        return True
    # At most the first three readings and at most one fifth of the period.
    # This never permits a gain increase or suppresses an ALC warning.
    if max(samples) >= 0.5:
        return False
    start = next((i for i, level in enumerate(samples) if level <= ceiling), len(samples))
    return (0 < start <= min(3, len(samples) // 5)
            and all(a >= b for a, b in zip(samples[:start], samples[1:start + 1]))
            and max(samples[start:]) <= ceiling)


class HamlibMetersMixin(PowerControlMixin):
    def _poll_hamlib_meters(self, now: datetime) -> None:
        controller = self.ftx1_band_drive
        if controller is None or not self.config.ftx1_hamlib_enabled:
            return
        if self._hamlib_tx_active and (
            self._tx_dial != self.status.dial_frequency or self._swr_recovery is not None
            or self._band_transition_pending()
        ):
            self._tx_dial = None
            self._tx_readings.clear()
        if not self.status.transmitting:
            if self._hamlib_tx_active:
                self.last_tx_measurement = None
                if len(self._tx_readings) >= 3 and self._tx_dial and self._swr_recovery is None:
                    times, ratios, watts = zip(*self._tx_readings)
                    self.last_tx_measurement = (
                        times[-1], self._tx_dial, statistics.median(ratios), max(ratios), statistics.median(watts),
                    )
                self._tx_readings.clear()
                self._finish_hamlib_alc_period()
            self._hamlib_tx_active = False
            self._hamlib_tx_started_at = None
            self._hamlib_next_meter_at = None
            self._hamlib_high_swr_samples = 0
            return
        if not self._hamlib_tx_active:
            self._hamlib_tx_active = True
            self._tx_swr_unverified = False
            self._tx_dial = None if self._swr_recovery or self._band_transition_pending() else self.status.dial_frequency
            self._tx_readings.clear()
            self._hamlib_tx_started_at = now
            self._hamlib_next_meter_at = now + timedelta(seconds=1.5)
            self._hamlib_drive_samples.clear()
            self._tx_ptt.clear()
            self._tx_initial_att = self.current_tx_audio_attenuation
            self._recovery_samples = 0
            if self._drive_trial:
                self._drive_trial.samples.clear()
            self._next_ptt_sample = self._hamlib_next_meter_at
            self._hamlib_high_swr_samples = 0
            read_requested_power = getattr(controller.cat, "read_requested_power_watts", None)
            self.last_hamlib_requested_power_watts = (
                read_requested_power(self.status.dial_frequency, self.status.mode or "USB")
                if callable(read_requested_power) and self.status.dial_frequency
                else None
            )
            target = self.last_hamlib_requested_power_watts
            self._tx_target_invalid = (
                getattr(controller.cat, "last_power_request_invalid", False) is True
                or (target is not None and (not math.isfinite(target) or target <= 0))
            )
            if self._tx_target_invalid:
                self.last_hamlib_requested_power_watts = None
            self._ft8_setpoint = whole_watts(self.last_hamlib_requested_power_watts) if self._ft8_control_available() else None
            if self._ft8_step and self._ft8_step.watts != self._ft8_setpoint:
                self._ft8_step = None
            # A restored cut has a fresh AP1 ACK but no power sample yet.
            if self._alc_recovery and self._alc_recovery.power is None:
                if self.last_hamlib_requested_power_watts and self.last_hamlib_requested_power_watts > 0:
                    self._alc_recovery.power = self.last_hamlib_requested_power_watts
                else:
                    self._alc_recovery = None
            LOGGER.info("[HAMLIB] TX meter sampling armed")
            return
        if self._hamlib_next_meter_at is not None and now < self._hamlib_next_meter_at:
            return
        self._hamlib_next_meter_at = now + timedelta(seconds=self.config.ftx1_meter_poll_seconds)
        cat = controller.cat
        read_power = getattr(cat, "read_power", None)
        read_alc = getattr(cat, "read_alc", None)
        read_swr = getattr(cat, "read_swr", None)
        swr_capability = getattr(cat, "swr_protection_capability", None)
        power = read_power() if callable(read_power) else None
        alc = read_alc() if callable(read_alc) else None
        self.last_hamlib_swr_protection = (
            str(swr_capability()) if callable(swr_capability) else "numeric" if callable(read_swr) else "uncertain"
        )
        swr = read_swr() if callable(read_swr) else None
        self.last_hamlib_power_watts = float(power) if power is not None else None
        self.last_hamlib_alc = float(alc) if alc is not None else None
        self.last_hamlib_swr = float(swr) if swr is not None else None
        LOGGER.info("[HAMLIB] meters ALC=%s SWR=%s PWR_W=%s", alc, swr, power)
        self._hamlib_drive_samples.append((self.last_hamlib_power_watts, self.last_hamlib_alc))
        rf_valid_for_swr = power is not None and float(power) >= _SWR_TUNE_MIN_RF_WATTS
        # A median of the remaining samples would hide a missing SWR reading.
        # Only count actual RF, never the trailing zero as the PTT releases.
        if (self.config.ftx1_swr_protection_enabled and power is not None and power >= 1
                and (self.last_hamlib_swr_protection != "numeric" or swr is None
                     or not math.isfinite(swr) or not 1 <= swr < self.config.ftx1_swr_limit)):
            self._tx_swr_unverified = True
        if (self._tx_dial and rf_valid_for_swr and math.isfinite(float(power)) and swr is not None
                and math.isfinite(float(swr)) and float(swr) >= 1 and self.last_hamlib_swr_protection == "numeric"):
            self._tx_readings.append((now, float(swr), float(power)))
            if (float(swr) < self.config.ftx1_swr_limit and float(power) >= 1
                    and alc is not None and math.isfinite(float(alc)) and 0 <= float(alc) <= 1):
                self._recovery_samples += 1
                if self._drive_trial:
                    self._drive_trial.samples.append((float(power), float(alc)))
        if (
            self.config.ftx1_swr_protection_enabled
            and rf_valid_for_swr
            and swr is not None
            and float(swr) >= self.config.ftx1_swr_limit
        ):
            self._hamlib_high_swr_samples += 1
        else:
            self._hamlib_high_swr_samples = 0
        if self._hamlib_high_swr_samples >= self.config.ftx1_swr_trip_samples:
            self._trip_hamlib_swr(float(swr), now)
            return
        # Probe after SWR protection, away from PTT edges and at most three times.
        read_ptt = getattr(cat, "read_ptt", None)
        if (self._tx_dial and callable(read_ptt) and len(self._tx_ptt) < 3
                and self._next_ptt_sample and now >= self._next_ptt_sample):
            self._next_ptt_sample = now + timedelta(seconds=2)
            try:
                self._tx_ptt.append(read_ptt())
            except (OSError, ValueError):
                self._tx_ptt.append(None)
            trace = self.tx_trace
            if trace and trace.transmitting and not trace.finished and trace.dial == self._tx_dial:
                trace.ptt = "ON" if True in self._tx_ptt else "OFF" if self._tx_ptt.count(False) >= 2 else "—"

    def _finish_hamlib_alc_period(self) -> None:
        previous = self._ft8_step
        recovery = self._alc_recovery
        next_ramp_from = None
        if recovery:
            low_start, recovery.low_start = recovery.low_start, None
            ramp_from, recovery.ramp_from_watts = recovery.ramp_from_watts, None
            stable, recovery.stable = recovery.stable, 0
            conservative, recovery.conservative = recovery.conservative, 0
            if (self._tx_dial != recovery.dial or self.status.mode != recovery.mode
                    or self.last_hamlib_requested_power_watts != recovery.power
                    or self._tx_initial_att != recovery.expected or not recovery.confirmed):
                recovery = self._alc_recovery = None
        previous_key, previous_count = self._alc_low_run
        self._alc_low_run = (None, 0)
        readings, self._hamlib_drive_samples = self._hamlib_drive_samples, []
        self.last_tx_zero_watts = False
        self.last_tx_diagnosis = None
        if not self._tx_dial or self._swr_recovery is not None or self._hamlib_swr_fault_latched:
            return
        self.last_tx_diagnosis = diagnose_tx(
            self._tx_dial, readings, self._tx_ptt, self.last_hamlib_requested_power_watts,
            max(0.32, self.config.ftx1_alc_maximum),
        )
        LOGGER.info("[HAMLIB] TX measurements %s ATT=%s→%s", self.last_tx_diagnosis.details,
                    self._tx_initial_att, self.current_tx_audio_attenuation)
        self.last_tx_zero_watts = len(readings) >= 3 and all(power == 0 for power, _ in readings)
        if not self.config.ftx1_alc_control_enabled or not getattr(self.control, "armed", False):
            return
        if self.last_tx_zero_watts:
            LOGGER.warning("[HAMLIB] All %d TX readings report 0 W. Holding drive and disarming", len(readings))
            self.fail_safe_disarm("zero_power_readings", "HamlibMetersMixin._finish_hamlib_alc_period")
            return
        trial = self._drive_trial
        if trial:
            target = self.last_hamlib_requested_power_watts
            if (self._tx_dial != trial.dial or self._tx_initial_att != trial.expected
                    or self.current_tx_audio_attenuation != trial.expected or self.status.mode != trial.mode):
                self._stop_drive_trial("TX context changed")
                return
            coherent = len(trial.samples)
            if (not target or not math.isfinite(target) or target <= 0 or True not in self._tx_ptt
                    or self.last_tx_diagnosis.contradictory or coherent < 3 or coherent * 2 <= len(readings)
                    or not self.last_tx_measurement or self.last_tx_measurement[3] >= self.config.ftx1_swr_limit
                    or any(a is not None and (not math.isfinite(a) or not 0 <= a <= 1) for _, a in readings)):
                self._skip_drive_trial("inconsistent TX measurements")
                return
        # A PTT edge can give an isolated zero. Require a majority of usable, simultaneous readings.
        if self.last_tx_diagnosis.contradictory:
            LOGGER.warning("[HAMLIB] Holding drive: inconsistent PTT and power readings")
            return
        if self.last_tx_measurement and self.last_tx_measurement[3] >= self.config.ftx1_swr_limit:
            LOGGER.warning("[HAMLIB] Holding drive: SWR peak above limit")
            return
        valid = trial.samples if trial else valid_pairs(readings)
        if len(valid) < 2 or len(valid) * 2 <= len(readings):
            LOGGER.info("[HAMLIB] Holding drive: usable TX samples=%d/%d", len(valid), len(readings))
            return
        if self.pending_tx_audio_attenuation is not None:
            return
        power_samples, samples = zip(*valid)
        current = self.current_tx_audio_attenuation
        if self._hamlib_tx_active and current != self._tx_initial_att:
            LOGGER.warning("[HAMLIB] Holding drive: attenuation changed during TX")
            return
        if current is None:
            LOGGER.warning("[HAMLIB] ALC correction skipped: WSJT-X attenuation is unknown")
            return
        band = BandResolver().resolve(self._tx_dial)
        drive = self.ftx1_band_drive
        if not band or drive is None:
            return
        step = self.config.ftx1_alc_attenuation_step
        measured_power = statistics.median(power_samples)
        measured = statistics.median(samples)
        requested_power = self.last_hamlib_requested_power_watts
        if requested_power is not None and (not math.isfinite(requested_power) or requested_power <= 0):
            return
        power_ratio = measured_power / requested_power if requested_power is not None else None
        LOGGER.info("[HAMLIB] TX summary ATT=%d samples=%d median_W=%.1f range_W=%.1f..%.1f peak_ALC=%.3f",
                    current, len(valid), measured_power, min(power_samples), max(power_samples), max(samples))
        ceiling = max(0.32, self.config.ftx1_alc_maximum)
        # One AP1 slider unit is 0.1 dB. Reserve coarse moves for large errors.
        near = power_ratio is not None and 0.75 <= power_ratio <= 1.10
        adjustment = 1 if near else step
        context = (band, self.status.mode, requested_power)
        fast = self._ft8_control_available()
        watts = whole_watts(requested_power) if fast else None
        if not (previous and previous.confirmed and self._tx_dial == previous.dial
                and previous.watts == watts and previous.expected == current):
            previous = self._ft8_step = None
        profile = drive.profiles.get(band)
        reference = profile.validated_attenuation if profile else None
        if recovery and (reference != recovery.reference or current != recovery.expected
                         or drive.anomalous(band, profile.tx_audio_attenuation)):
            recovery = self._alc_recovery = None
        # A large cut may be re-learned only with corroborated RF measurements.
        # Missing evidence must never prevent an immediate protective reduction.
        reliable = bool(
            recovery and self.ap1_controls_available and not self.ptt_unconfirmed
            and True in self._tx_ptt and False not in self._tx_ptt
            and self.last_tx_measurement and self.last_tx_measurement[1] == self._tx_dial
            and self._recovery_samples == len(valid) and len(valid) >= 3
            and not self._band_transition_pending() and band not in self._swr_excluded_bands
            and not self.status.transmitting and measured <= self.config.ftx1_alc_maximum
            and all(p is not None and math.isfinite(p) and p >= 0 and a is not None
                    and math.isfinite(a) and 0 <= a <= 1 for p, a in readings)
        )
        if sustained_high_alc(samples, ceiling):
            saturated = sustained_saturation(samples)
            reduction = adjustment if measured < 0.5 else step
            if saturated:
                reduction = max(step, min(12, 4 * step))
            requested = min(450, current + reduction)
            direction = "reduce drive (ALC saturation)" if saturated else "reduce drive (ALC ceiling)"
        elif power_ratio is not None and power_ratio > POWER_HIGH:
            requested = min(450, current + adjustment)
            direction = "reduce drive (PO above requested power)"
        elif self._tx_swr_unverified:
            LOGGER.warning("[HAMLIB] Holding drive: unverified SWR during RF")
            self.last_tx_diagnosis = TxDiagnosis(
                "ROS non validé pendant l’émission · niveau maintenu · {}", self.last_tx_diagnosis.details, True,
            )
            if trial:
                self._skip_drive_trial("inconsistent TX measurements")
            return
        elif self._tx_target_invalid or not _complete_drive_frame(readings):
            # Never average away a dropout or treat a corrupt setpoint as an
            # unsupported watt conversion. Protective cuts still take priority.
            message = ("Consigne de puissance invalide · niveau maintenu · {}" if self._tx_target_invalid
                       else "Mesures de puissance ou d’ALC insuffisantes · {}")
            self.last_tx_diagnosis = TxDiagnosis(message, self.last_tx_diagnosis.details, True)
            LOGGER.warning("[HAMLIB] Holding drive: incomplete TX data or invalid power request")
            if trial:
                self._skip_drive_trial("inconsistent TX measurements")
            return
        elif self._paused_audio and self._paused_audio.band == band:
            # A provisional correction may already be within 1.2 dB of
            # the reference. Never promote it on a different dial.
            if power_ratio is not None and power_ratio < POWER_LOW and drive.anomalous(band, current):
                self._blocked_alc_band = band
            LOGGER.info("[HAMLIB] Holding provisional ATT=%d on %s: %s, original dial=%d",
                        current, band, self._paused_audio.reason, self._paused_audio.cut.dial)
            return
        elif fast:
            decision = self._ft8_correction(band, watts, current, power_samples, samples, previous)
            if decision is None:
                return
            requested, direction = decision.attenuation, decision.reason
        elif power_ratio is not None and power_ratio >= POWER_LOW:
            LOGGER.info(
                "[HAMLIB] drive in target requested=%.1fW PO=%.1fW ratio=%.1f%% ALC=%.3f attenuation=%d",
                requested_power, measured_power, power_ratio * 100.0, measured, current,
            )
            # Save a proven level, not a trial increase. A single marginal wattmeter
            # sample should not discard a clean period with a majority in range.
            in_range = sum(POWER_LOW <= power / requested_power <= POWER_HIGH for power in power_samples)
            if recovery:
                can_save = reliable and _settled_after_cut(samples, ceiling)
            else:
                can_save = (max(samples) <= ceiling and measured <= self.config.ftx1_alc_maximum
                            and not self.last_tx_diagnosis.warning and not drive.anomalous(band, current))
            if len(valid) >= 3 and in_range * 2 > len(valid) and can_save:
                if recovery:
                    recovery.stable = stable + 1
                    LOGGER.info("[DRIVE] Revalidating %s ATT=%d stable=%d/3", band, current, recovery.stable)
                    if recovery.stable < 3:
                        return
                    if not drive.confirm_protective_cut(band, recovery.reference, current):
                        return
                    self._alc_recovery = None
                else:
                    drive.update_profile_attenuation(band, current, validated=True)
                if trial:
                    self._drive_trial = None
                    LOGGER.info("[DRIVE] Validated automatic profile %s ATT=%d", band, current)
                if self._blocked_alc_band == band:
                    self._blocked_alc_band = None
                if current < self._alc_floor.get(context, -1):
                    self._alc_floor.pop(context, None)
            return
        else:
            if measured > self.config.ftx1_alc_maximum or max(samples) > ceiling:
                LOGGER.info("[HAMLIB] Holding drive: ALC peak %.3f", max(samples))
                return
            if power_ratio is None and measured >= self.config.ftx1_alc_minimum:
                return
            # Three clean periods near the target after a large cut can support
            # a safer starting point, never a new validated reference below 85%.
            if (recovery and reliable and power_ratio is not None and power_ratio >= 0.80
                    and measured >= self.config.ftx1_alc_minimum
                    and min(power_samples) >= 0.75 * requested_power
                    and max(power_samples) <= POWER_HIGH * requested_power):
                recovery.conservative = min(3, conservative + 1)
                if recovery.conservative == 3:
                    drive.remember_cut(band, current, persist=True)
                return
            # Do not let a low sample at a different dial, power or attenuation
            # contribute to this run. Every earlier return has already reset it.
            key = (self._tx_dial, self.status.mode, requested_power, current)
            count = previous_count + 1 if previous_key == key else 1
            required = 3
            repeat_step = None
            if recovery:
                if not reliable or sum(w / requested_power < POWER_LOW for w in power_samples) * 2 <= len(valid):
                    return
                # Only a confirmed protective restart or a full, acknowledged step
                # qualifies. A fresh overload or a dial change ends the ramp.
                delta = 1
                protected_start = recovery.restored and profile.protective_attenuation == current
                if ((protected_start or ramp_from is not None)
                        and self.status.mode == "FT8" and self.config.ftx1_swr_protection_enabled
                        and self._tx_ptt == [True, True, True] and self.last_tx_measurement[3] <= 1.5
                        and self._hamlib_tx_started_at and self._last_runtime_at
                        and 12 <= (self._last_runtime_at - self._hamlib_tx_started_at).total_seconds() <= 15
                        and (self.last_tx_measurement[0] - self._hamlib_tx_started_at).total_seconds() >= 10
                        and len(valid) == len(readings) - int(readings[-1][0] == 0)):
                    frame = _low_start_frame(self._last_runtime_at, power_samples, samples, measured_power,
                                             requested_power, self.config.ftx1_alc_maximum, ramp_from,
                                             recovery.after_tune)
                    if frame and count == 1:
                        recovery.low_start = frame
                        recovery.ramp_from_watts = ramp_from
                    elif frame and count == 2 and low_start and frame.comparable(low_start, requested_power):
                        # At the 65% boundary use the smaller of the two qualified steps.
                        fast_step = min(frame.step, low_start.step)
                        required, delta = 2, min(fast_step, step)
                        if frame.repeatable and low_start.repeatable:
                            repeat_step = fast_step
                requested = max(current - delta, recovery.reference + 1, profile.tx_audio_attenuation + 1)
            else:
                requested = max(0, current - adjustment)
            if requested >= current:
                return
            if not recovery and drive.unsafe_increase(band, current, requested):
                self._blocked_alc_band = band
                LOGGER.warning("[HAMLIB] Drive increase blocked by validated %s profile", band)
                return
            floor = self._drive_floor(band, requested_power)
            if requested < floor:
                requested = floor
                if requested >= current:
                    self.last_tx_diagnosis = TxDiagnosis(
                        "Niveau maintenu · surcharge au cran supérieur · {}", self.last_tx_diagnosis.details, False,
                    )
                    return
            if count < required:
                self._alc_low_run = (key, count)
                if recovery and recovery.low_start:
                    LOGGER.info("[HAMLIB] Protected start: first clean low FT8 frame on %s ATT=%d", band, current)
                    self.last_tx_diagnosis = TxDiagnosis(
                        "Départ protégé · nouvelle mesure attendue · {}", self.last_tx_diagnosis.details, False,
                    )
                    return
                LOGGER.info("[HAMLIB] Holding drive: low TX %d/3 on %s ATT=%d", count, band, current)
                if power_ratio is not None:
                    self.last_tx_diagnosis = TxDiagnosis(
                        "Puissance basse · observation 1/3 · {}" if count == 1 else "Puissance basse · observation 2/3 · {}",
                        self.last_tx_diagnosis.details, False,
                    )
                return
            if required == 2:
                LOGGER.info("[HAMLIB] Protected start: two clean low FT8 frames, ATT=%d -> %d", current, requested)
                if current - requested == repeat_step:
                    next_ramp_from = measured_power
            if trial and trial.initial - requested >= MAX_ATT_DEVIATION:
                self._skip_drive_trial("learning drive limit")
                return
            direction = "increase drive (ALC fallback)" if power_ratio is None else "increase drive (PO below requested power)"
        if requested > current:
            # Do not walk straight back to a known overloaded setting on this band.
            if previous:
                # Near the target, keep the last clean level. Otherwise
                # allow a smaller step between the two tested positions.
                requested = max(requested, previous.before)
                if previous.output >= minimum_output(watts):
                    self._alc_floor[context] = max(previous.before, self._alc_floor.get(context, 0))
            self._alc_floor[context] = max(current + 1, self._alc_floor.get(context, 0))
            if watts:
                self._ft8_cuts[band, watts] = requested
            self._ft8_step = None
        if requested == current:
            if trial:
                self._skip_drive_trial("attenuation limit")
            LOGGER.warning("[HAMLIB] ALC correction reached attenuation limit value=%d", current)
            return
        LOGGER.info(
            "[HAMLIB] drive correction ALC=%.3f target=%.3f..%.3f requested_W=%s PO_W=%s ratio=%s attenuation=%d->%d action=%s",
            measured,
            self.config.ftx1_alc_minimum,
            self.config.ftx1_alc_maximum,
            f"{requested_power:.1f}" if requested_power is not None else "unknown",
            f"{measured_power:.1f}",
            f"{power_ratio * 100.0:.1f}%" if power_ratio is not None else "unknown",
            current,
            requested,
            direction,
        )
        # Persist protective cuts on ACK. A gain increase must first prove itself on air.
        if self.set_tx_audio_attenuation_confirmed(requested):
            # Use the same event clock for ordinary corrections, recovery and replay.
            if self._last_runtime_at is not None:
                self._tx_audio_attenuation_deadline = self._last_runtime_at + timedelta(seconds=2)
            self._alc_recovery = None
            if watts:
                self._pending_alc_profile_band = None
                if self._blocked_alc_band == band:
                    self._blocked_alc_band = None
                if requested < current:
                    self._ft8_step = PowerStep(self._tx_dial, watts, current, requested, measured_power)
                    self.last_tx_diagnosis = TxDiagnosis(
                        "Hausse audio demandée · {}", self.last_tx_diagnosis.details, False,
                    )
                elif not self.last_tx_diagnosis.warning:
                    self.last_tx_diagnosis = TxDiagnosis(
                        "Baisse audio demandée · {}", self.last_tx_diagnosis.details, False,
                    )
                if trial:
                    trial.expected = requested
                return
            self._pending_alc_profile_band = band if requested > current and not trial and not recovery else None
            crossed_limit = (requested > current and not drive.anomalous(band, current)
                             and drive.anomalous(band, requested))
            if (not trial and reference is not None and requested_power and requested > reference
                    and (recovery or crossed_limit) and not drive.anomalous(band, profile.tx_audio_attenuation)):
                self._alc_recovery = AlcRecovery(self._tx_dial, self.status.mode, requested_power, reference, requested,
                                                 ramp_from_watts=next_ramp_from)
            if trial:
                trial.expected = requested
        elif trial:
            self._stop_drive_trial("AP1 correction unavailable")
