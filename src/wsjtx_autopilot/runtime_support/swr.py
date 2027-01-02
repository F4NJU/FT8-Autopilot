"""Antenna SWR recovery: RX wait, tune carrier, verification and fallback."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from time import monotonic

from wsjtx_autopilot.worked.bands import BandResolver

from .hamlib_meters import _SWR_TUNE_MIN_RF_WATTS
from .models import PostTuneAudio

LOGGER = logging.getLogger(__name__)
_SWR_RX_CONFIRM_TIMEOUT = timedelta(seconds=5)
_SWR_TUNE_TIMEOUT = timedelta(seconds=15)
_SWR_TUNE_RF_START_TIMEOUT = timedelta(seconds=3)
_SWR_TUNE_POLL_INTERVAL = timedelta(seconds=0.5)
_SWR_TUNE_MIN_ACTIVE_TIME = timedelta(seconds=2)
# Reads are synchronous. Leave headroom for CAT and GUI timer jitter; never
# queue catch-up reads if the serial link takes longer than one interval.
_FTX1_SWEEP_INTERVAL = timedelta(milliseconds=200)
_FTX1_MAX_SAMPLE_GAP = 2 * _FTX1_SWEEP_INTERVAL
_FTX1_READY_CONFIRMATION = timedelta(milliseconds=500)
_MAX_RF_SAMPLE_GAP = timedelta(seconds=1)


@dataclass(slots=True)
class SwrRecovery:
    phase: str
    origin_band: str | None
    current_band: str | None
    rx_deadline: datetime | None = None
    original_power_fraction: float | None = None
    tune_started_at: datetime | None = None
    tune_command_returned_at: float | None = None
    next_poll_at: datetime | None = None
    seen_rf: bool = False
    tuner_prefix: str | None = None
    tuner_state_supported: bool = False
    seen_tuning_state: bool = False
    rf_observations: int = 0
    swr_samples: list[float] = field(default_factory=list)
    last_rf_at: datetime | None = None
    awaiting_tuner_ready: bool = False
    ready_since: datetime | None = None
    tune_attempts: int = 0
    post_tune_audio: PostTuneAudio | None = None

    def discard_stale_samples(self, measured_at: datetime) -> None:
        """Distinguish a missing RF sample from a delayed tuner-ready flag."""
        if not self.tuner_state_supported or self.last_rf_at is None or not self.swr_samples:
            return
        gap = measured_at - self.last_rf_at
        # The first zero-watt sample closes the RF window. Only after we have
        # seen that edge may the tuner take longer to report ready.
        limit = _MAX_RF_SAMPLE_GAP if self.awaiting_tuner_ready else _FTX1_MAX_SAMPLE_GAP
        if not timedelta(0) <= gap <= limit:
            LOGGER.warning("[HAMLIB] Discarding stale tune SWR band=%s gap_ms=%.0f waiting_ready=%s",
                           self.current_band, gap.total_seconds() * 1000, self.awaiting_tuner_ready)
            self.swr_samples.clear()


class SwrRecoveryMixin:
    def _run_swr_recovery(self, now: datetime) -> None:
        recovery = self._swr_recovery
        controller = self.ftx1_band_drive
        if recovery is None or controller is None:
            return
        if not getattr(self.control, "armed", False):
            self.cancel_swr_recovery()
            return
        cat = controller.cat
        if recovery.phase == "changing_band":
            return
        dial = self.status.dial_frequency
        if not dial or not recovery.current_band or BandResolver().resolve(dial) != recovery.current_band:
            self._finish_swr_recovery_fault(now, "bande modifiée ou inconnue pendant la récupération SWR")
            return
        if recovery.phase == "wait_rx":
            if self.status.transmitting or self.status.tx_enabled:
                if recovery.rx_deadline is not None and now >= recovery.rx_deadline:
                    self._halt_tx(self.status.instance_id, "swr_rx_timeout")
                    self._finish_swr_recovery_fault(now, "émission toujours active ou programmée après 5 secondes")
                return
            if recovery.next_poll_at and now < recovery.next_poll_at:
                return
            if (getattr(cat, "is_ftx1", False) or self.ptt_unconfirmed) and self._read_stop_ptt() is not False:
                if recovery.rx_deadline is None or now >= recovery.rx_deadline:
                    self._finish_swr_recovery_fault(now, "état de réception du poste non confirmé")
                else:
                    recovery.next_poll_at = now + _SWR_TUNE_POLL_INTERVAL
                return
            self.ptt_unconfirmed = False
            recovery.rx_deadline = None
            self._antenna_event(now, "Réception confirmée, lancement de l'accord automatique")
            read_power = getattr(cat, "read_rf_power_fraction", None)
            set_tuner = getattr(cat, "set_tuner_enabled", None)
            start_tune = getattr(cat, "start_tune", None)
            if not callable(read_power) or not callable(set_tuner) or not callable(start_tune):
                self._finish_swr_recovery_fault(now, "commandes Hamlib d'accord indisponibles")
                return
            recovery.original_power_fraction = read_power()
            if recovery.original_power_fraction is None or not 0 < recovery.original_power_fraction <= 1:
                self._finish_swr_recovery_fault(now, "puissance RF initiale illisible")
                return
            recovery.swr_samples.clear()
            recovery.rf_observations = 0
            recovery.last_rf_at = recovery.ready_since = None
            recovery.awaiting_tuner_ready = False
            recovery.seen_rf = False
            recovery.tuner_state_supported = bool(getattr(cat, "tuner_reports_active_state", False))
            recovery.seen_tuning_state = False
            self._antenna_event(
                now,
                f"Accord automatique {recovery.current_band or 'bande inconnue'} "
                f"(puissance mémorisée {recovery.original_power_fraction * 100:.0f} W)",
            )
            path = self.config.ftx1_tuner_path
            if getattr(cat, "is_ftx1", False) or path != "auto":
                prepare = getattr(cat, "prepare_ftx1_tuner", None)
                if not callable(prepare) or not prepare(path):
                    self._finish_swr_recovery_fault(now, "accordeur FTX-1 non confirmé, bande conservée")
                    return
                recovery.tuner_prefix = cat.ftx1_tuner_prefix
            elif not set_tuner(True):
                self._finish_swr_recovery_fault(now, "commande d'accord refusée")
                return
            recovery.phase = "tuning"
            if not start_tune():
                self._finish_swr_recovery_fault(now, "commande d'accord refusée")
                return
            # Time the observations from the end of the CAT command, separately
            # from the safety deadline which includes preparation of the tuner.
            recovery.tune_command_returned_at = monotonic()
            recovery.tune_attempts += 1
            recovery.tune_started_at = now
            recovery.next_poll_at = now + timedelta(seconds=0.2)
            LOGGER.warning("[HAMLIB] SWR recovery tune started band=%s", recovery.current_band)
            return
        if recovery.phase != "tuning" or recovery.tune_started_at is None:
            return
        if now - recovery.tune_started_at >= _SWR_TUNE_TIMEOUT:
            self._finish_swr_recovery_fault(now, "délai d'accord dépassé")
            return
        if recovery.next_poll_at is not None and now < recovery.next_poll_at:
            return
        interval = _FTX1_SWEEP_INTERVAL if recovery.tuner_state_supported else _SWR_TUNE_POLL_INTERVAL
        recovery.next_poll_at = now + interval
        read_power_meter = getattr(cat, "read_power", None)
        read_swr = getattr(cat, "read_swr", None)
        read_tuner_state = getattr(cat, "read_tuner_state", None)
        started = monotonic()
        tuner_state = read_tuner_state() if recovery.tuner_state_supported and callable(read_tuner_state) else None
        if recovery.tuner_prefix and cat.ftx1_tuner_prefix != recovery.tuner_prefix:
            self._finish_swr_recovery_fault(now, "accordeur FTX-1 non confirmé, bande conservée")
            return
        power = read_power_meter() if callable(read_power_meter) else None
        swr = read_swr() if callable(read_swr) else None
        self.last_hamlib_power_watts = float(power) if power is not None else None
        self.last_hamlib_swr = float(swr) if swr is not None else None
        # now is the worker tick before the synchronous CAT requests. A slow
        # first RX read must not make an old RF pair appear fresh.
        finished = monotonic()
        cat_ms = int((finished - started) * 1000)
        since_command_ms = (round((finished - recovery.tune_command_returned_at) * 1000)
                            if recovery.tune_command_returned_at is not None else None)
        read_time = timedelta(milliseconds=cat_ms) if recovery.tuner_state_supported else timedelta(0)
        measured_at = now + read_time
        elapsed = measured_at - recovery.tune_started_at
        if elapsed >= _SWR_TUNE_TIMEOUT:
            self._finish_swr_recovery_fault(measured_at, "délai d'accord dépassé")
            return
        valid_power = power is not None and math.isfinite(power) and power >= 0
        rf_stopped = valid_power and power < _SWR_TUNE_MIN_RF_WATTS
        recovery.discard_stale_samples(measured_at)
        recent_rf = recovery.last_rf_at is not None and measured_at - recovery.last_rf_at <= _MAX_RF_SAMPLE_GAP
        if valid_power and not rf_stopped:
            # Keep the cycle count even when a gap invalidates the final pair.
            recovery.rf_observations += 1
            recovery.seen_rf = True
            if recovery.awaiting_tuner_ready or not recent_rf:
                recovery.swr_samples.clear()
            recovery.awaiting_tuner_ready = False
            recovery.last_rf_at = measured_at
            active = not recovery.tuner_state_supported or tuner_state == 3
            if (active and read_time <= _FTX1_MAX_SAMPLE_GAP
                    and swr is not None and math.isfinite(swr) and swr >= 1):
                recovery.swr_samples.append(float(swr))
            else:
                recovery.swr_samples.clear()
            LOGGER.info("[HAMLIB] tune meters band=%s SWR=%s PWR_W=%s", recovery.current_band, swr, power)
        elif rf_stopped and recovery.tuner_state_supported and tuner_state == 3 and recent_rf:
            # RF can drop one poll before AC changes from tuning to ready. Keep
            # the last RF pair only until its original deadline. A new burst
            # starts a new pair, and RX SWR never enters the sample list.
            recovery.awaiting_tuner_ready = True
        else:
            invalid_state = recovery.tuner_state_supported and tuner_state != 1
            if not valid_power or invalid_state or (recovery.last_rf_at is not None and not recent_rf):
                recovery.swr_samples.clear()
            recovery.awaiting_tuner_ready = False
            recovery.last_rf_at = None
        if tuner_state == 3:
            recovery.seen_tuning_state = True
        LOGGER.info(
            "[HAMLIB] tune poll band=%s elapsed=%.2fs tuner_state=%s power_w=%s swr=%s "
            "seen_active=%s seen_rf=%s samples=%d cat_ms=%d since_command_ms=%s",
            recovery.current_band,
            elapsed.total_seconds(),
            tuner_state,
            power,
            swr,
            recovery.seen_tuning_state,
            recovery.seen_rf,
            len(recovery.swr_samples),
            cat_ms,
            since_command_ms,
        )
        if recovery.seen_rf and rf_stopped and not recovery.tuner_state_supported:
            self._evaluate_swr_tune(now)
            return
        ready = (
            rf_stopped and recovery.tuner_state_supported and recovery.seen_tuning_state
            and recovery.seen_rf and tuner_state == 1 and not self.status.transmitting
        )
        if not ready:
            recovery.ready_since = None
        elif recovery.ready_since is None:
            recovery.ready_since = measured_at
        elif elapsed >= _SWR_TUNE_MIN_ACTIVE_TIME and measured_at - recovery.ready_since >= _FTX1_READY_CONFIRMATION:
            if self._read_stop_ptt() is False:
                self._evaluate_swr_tune(measured_at)
            else:
                recovery.ready_since = None
            return
        # AC..3 alone is not sufficient proof that the FTX-1 really emitted a
        # tuning carrier: rigctld can briefly return a stale state immediately
        # after the start command. Require RF too before accepting AC..1 as the
        # end of the sweep.
        tune_confirmed = (
            recovery.seen_tuning_state and recovery.seen_rf
            if recovery.tuner_state_supported
            else recovery.seen_rf
        )
        if not tune_confirmed and now - recovery.tune_started_at >= _SWR_TUNE_RF_START_TIMEOUT:
            self._finish_swr_recovery_fault(
                now,
                "accord automatique non démarré (état tuner/RF non confirmé, bande conservée)",
            )
            return

    def _evaluate_swr_tune(self, now: datetime) -> None:
        recovery = self._swr_recovery
        if recovery is None:
            return
        # A peak during the sweep is not a final SWR. Both readings must agree
        # on which side of the limit the match ended, in chronological order.
        pair = recovery.swr_samples[-2:]
        limit = self.config.ftx1_swr_limit
        LOGGER.info("[HAMLIB] tune end band=%s RF SWR=%s limit=%s rf_observations=%d",
                    recovery.current_band, pair, limit, recovery.rf_observations)
        if (len(pair) == 1 and pair[0] >= limit and recovery.rf_observations == 1
                and recovery.tuner_state_supported and recovery.ready_since is not None
                and not self.status.tx_enabled and not self.ptt_unconfirmed):
            # After a traffic SWR trip, a single high reading is enough to avoid
            # this band, never to validate a match. Ready and PTT off were
            # confirmed above. Do not send AC..0 and bypass the idle tuner.
            recovery.phase = "stopped"
            self._complete_swr_tune(
                now, success=False,
                detail=f"accord non confirmé, exclusion préventive (1 sur 2 sous porteuse, ROS {pair[0]:.2f})",
            )
        elif len(pair) == 1:
            self._complete_swr_tune(
                now, success=None,
                detail="mesures SWR insuffisantes (1 sur 2 sous porteuse), bande conservée",
            )
        elif not pair:
            self._complete_swr_tune(now, success=None, detail="mesures SWR insuffisantes après accord, bande conservée")
        elif (pair[0] < limit) != (pair[1] < limit):
            self._complete_swr_tune(now, success=None, detail="mesures SWR contradictoires après accord, bande conservée")
        else:
            self._complete_swr_tune(
                now, success=pair[1] < limit, detail=f"SWR RF {pair[0]:.2f} → {pair[1]:.2f}",
            )

    def _complete_swr_tune(self, now: datetime, *, success: bool | None, detail: str) -> None:
        recovery = self._swr_recovery
        controller = self.ftx1_band_drive
        if recovery is None or controller is None:
            return
        cat = controller.cat
        # A confirmed, idle FTX-1 needs no abort command on an ambiguous result.
        # AC..0 would bypass the tuner and discard the operator's active match.
        if success is None and recovery.tuner_state_supported:
            recovery.phase = "stopped"
        restored = True
        if recovery.original_power_fraction is not None:
            read_power = getattr(cat, "read_rf_power_fraction", None)
            current_power = read_power() if callable(read_power) else None
            radio_restores_power = bool(getattr(cat, "tuner_reports_active_state", False))
            if radio_restores_power:
                restored = current_power is not None and abs(float(current_power) - recovery.original_power_fraction) <= 0.011
            else:
                set_power = getattr(cat, "set_rf_power_fraction", None)
                restored = bool(callable(set_power) and set_power(recovery.original_power_fraction))
            self._antenna_event(
                now,
                f"Puissance radio restaurée automatiquement à {recovery.original_power_fraction * 100:.0f} W"
                if restored and radio_restores_power
                else f"Puissance restaurée à {recovery.original_power_fraction * 100:.0f} W"
                if restored
                else "Échec de restauration de la puissance RF",
            )
        if not restored:
            self._finish_swr_recovery_fault(now, "puissance RF non restaurée")
            return
        if success is None:
            self._finish_swr_recovery_fault(now, detail)
            return
        if success:
            band = recovery.current_band
            self._hamlib_swr_fault_latched = False
            self._hamlib_high_swr_samples = 0
            self.antenna_safety_level = "warning"
            self._antenna_event(now, f"Accord réussi sur {band or 'bande inconnue'} : {detail}")
            self.last_qso_notice = f"SWR RECOVERED {band or ''} - {detail}"
            self._swr_recovery = None
            self._band_resume_at = now + timedelta(seconds=self.status.period or 15)
            self._band_resume_band = band
            self._learn_after_swr_recovery(band, recovery.post_tune_audio, now)
            return
        self._fail_current_swr_band(now, detail)

    def _fail_current_swr_band(self, now: datetime, detail: str) -> None:
        recovery = self._swr_recovery
        if recovery is None:
            return
        stopped = self._stop_swr_tune()
        recovery.phase = "stopped"
        if not stopped:
            self._finish_swr_recovery_fault(now, "accord automatique impossible à arrêter")
            return
        band = (recovery.current_band or "").lower()
        if band:
            self._swr_excluded_bands.add(band)
            self._antenna_event(now, f"Bande {band} exclue pour la session : {detail}")
        target = next(iter(self._swr_recovery_bands(now)), None)
        if target is None:
            self._finish_swr_recovery_fault(now, "aucune bande autorisée utilisable")
            return
        frequency = self._band_frequency(target, self.status.mode or "FT8")
        if frequency is None or not self._request_band_change(target, frequency, now, "swr_recovery"):
            self._halt_tx(self.status.instance_id, "swr_fallback_failed")
            self._finish_swr_recovery_fault(now, f"changement vers {target} impossible")
            return
        recovery.phase = "changing_band"
        recovery.post_tune_audio = None
        recovery.current_band = target
        recovery.original_power_fraction = None
        recovery.tune_started_at = None
        recovery.tune_command_returned_at = None
        recovery.next_poll_at = None
        recovery.seen_rf = False
        recovery.tuner_state_supported = False
        recovery.seen_tuning_state = False
        recovery.rf_observations = 0
        recovery.swr_samples.clear()
        recovery.last_rf_at = recovery.ready_since = None
        recovery.awaiting_tuner_ready = False
        recovery.tune_attempts = 0
        self._antenna_event(now, f"Essai de la bande {target}")

    def _swr_recovery_bands(self, now: datetime) -> tuple[str, ...]:
        # A safety fallback may narrow the configured antenna list, never expand it.
        order = tuple(dict.fromkeys(b.strip().lower() for b in self.config.allowed_auto_hop_bands if isinstance(b, str)))
        allowed = set(order)
        if self.config.forced_band_hopping_enabled:
            order = tuple(dict.fromkeys(b.strip().lower() for b in self.config.forced_band_hop_bands
                                        if isinstance(b, str)))
            allowed.intersection_update(self._forced_band_hop_bands(now))
        # The failed band is already excluded. Locate it in the unfiltered
        # rotation so a mid-list failure continues with the next entry.
        origin = self._swr_recovery.origin_band if self._swr_recovery else None
        if origin in order:
            index = order.index(origin)
            order = order[index + 1:] + order[:index]
        drive = self.ftx1_band_drive
        return tuple(b for b in order if b in allowed and b not in self._swr_excluded_bands
                     and b not in self._learning_excluded and self._band_frequency(b, self.status.mode or "FT8")
                     and (not self.config.ftx1_auto_apply_band_profiles
                          or (drive and (b in drive.profiles or self._learning_enabled(b)))))

    def _stop_swr_tune(self) -> bool:
        recovery = self._swr_recovery
        if recovery is None or recovery.phase != "tuning":
            return True
        if self.ftx1_band_drive is None:
            return False
        cat = self.ftx1_band_drive.cat
        if recovery.tuner_prefix and cat.ftx1_tuner_prefix != recovery.tuner_prefix:
            # Never address a different tuner or an ATAS antenna on abort.
            cat.stop_transmit()
            return False
        stop = getattr(cat, "set_tuner_enabled", None)
        if callable(stop) and stop(False):
            if not recovery.tuner_prefix:
                return True
            if cat.read_tuner_state() == 0 and cat.ftx1_tuner_prefix == recovery.tuner_prefix:
                return True
        halt = getattr(cat, "stop_transmit", None)
        if callable(halt):
            halt()
        return False

    def cancel_swr_recovery(self) -> None:
        """Cancel pending or active recovery without clearing the session exclusions."""
        if self._swr_recovery is None:
            return
        stopped = self._stop_swr_tune()
        self._swr_recovery = None
        for pending_field in ("_pending_dial_frequency", "_pending_ftx1_band_change", "_pending_ftx1_profile_apply"):
            if getattr(getattr(self, pending_field), "source", None) == "swr_recovery":
                setattr(self, pending_field, None)
        self._band_resume_at = self._band_resume_band = None
        now = self._last_runtime_at or datetime.now().astimezone()
        detail = "accord interrompu par désarmement" if stopped else "accord automatique impossible à arrêter"
        self.antenna_safety_level = "fault"
        self._antenna_event(now, detail)
        self.last_qso_notice = f"SWR SAFETY FINAL - {detail} - AutoPilot disarmed"

    def _finish_swr_recovery_fault(self, now: datetime, detail: str) -> None:
        if not self._stop_swr_tune():
            LOGGER.critical("[HAMLIB] SWR recovery tuner stop unconfirmed: %s", detail)
            detail = "accord automatique impossible à arrêter"
        self.antenna_safety_level = "fault"
        self._antenna_event(now, f"ARRÊT DÉFINITIF : {detail}")
        self._swr_recovery = None
        self._disarm_control("swr_safety_unrecoverable", "AutopilotRuntime._finish_swr_recovery_fault")
        self.last_qso_notice = f"SWR SAFETY FINAL - {detail} - AutoPilot disarmed"
        LOGGER.critical("[HAMLIB] SWR recovery failed: %s", detail)

    def _antenna_event(self, now: datetime, message: str) -> None:
        entry = f"{now.astimezone().strftime('%H:%M:%S')}  {message}"
        self.antenna_safety_events.append(entry)
        del self.antenna_safety_events[:-12]
        LOGGER.warning("[ANTENNA-SAFETY] %s", message)

    def _expire_tx_audio_attenuation_request(self, now: datetime) -> None:
        if self.pending_tx_audio_attenuation is not None and self._tx_audio_attenuation_deadline is not None and now > self._tx_audio_attenuation_deadline:
            requested = self.pending_tx_audio_attenuation
            pending_band_change = self._pending_ftx1_profile_apply
            LOGGER.error("[WSJTX] TX attenuation confirmation timeout requested=%d current=%s", requested, self.current_tx_audio_attenuation)
            if pending_band_change is None and self._ft8_control_available():
                # AP1 might have moved its slider even if the ACK was lost.
                # Re-read it before using any further RF measurements.
                self.invalidate_tx_audio_attenuation_state("unconfirmed FT8 correction")
                if not self.status.transmitting:
                    self._query_tx_audio_attenuation_if_needed(self.status.instance_id, now)
                return
            self.pending_tx_audio_attenuation = None
            self._tx_audio_attenuation_deadline = None
            self._pending_alc_profile_band = None
            self._ft8_step = None
            self._alc_recovery = None
            if pending_band_change is not None:
                self._pending_ftx1_profile_apply = None
                self._block_for_unready_band_drive(pending_band_change, f"TX attenuation {requested} was not confirmed")
                return
            self._finish_pending_ftx1_profile_apply(now)
