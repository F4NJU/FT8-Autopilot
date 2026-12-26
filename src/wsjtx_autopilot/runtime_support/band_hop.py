"""Forced and timed band-hopping scheduler."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from math import ceil

from wsjtx_autopilot.config.windows import in_window, valid_window
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.worked.bands import BandResolver

LOGGER = logging.getLogger(__name__)


class BandHopMixin:
    def _windows_active(self) -> bool:
        return self.config.forced_band_hopping_enabled and bool(self.config.rotation_windows)

    def _scheduled_band_allowed(self, band: str, now: datetime) -> bool:
        if not self._windows_active():
            return True
        if band not in self.config.forced_band_hop_bands or band in self._swr_excluded_bands:
            return False
        window = self.config.rotation_windows.get(band)
        return window is None or in_window(window, now)

    def _window_profile_ready(self, band: str) -> bool:
        if band in self._learning_excluded:
            return False
        if not self._windows_active() or self.ftx1_band_drive is None:
            return True
        return self.config.ftx1_auto_apply_band_profiles and (
            band in self.ftx1_band_drive.profiles or self._learning_enabled(band)
        )

    def _outside_rotation_window(self, now: datetime) -> bool:
        if not self._windows_active():
            return False
        band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        return not band or not self._scheduled_band_allowed(band, now) or not self._window_profile_ready(band)

    def _next_opening(self, now: datetime, current: str | None):
        clock = now.astimezone(timezone.utc).strftime("%H:%M")
        choices = []
        for order, band in enumerate(self.config.forced_band_hop_bands):
            window = self.config.rotation_windows.get(band)
            if (band == current or band in self._swr_excluded_bands or not valid_window(window)
                    or not self._window_profile_ready(band)):
                continue
            frequency = self._band_frequency(band, self.status.mode or "FT8")
            if frequency and not in_window(window, now):
                choices.append((window[:5] <= clock, window[:5], order, band, frequency))
        if not choices:
            if current is not None:
                return None, ("Aucune autre fréquence disponible", "")
            return None, ("Hors créneau · réception seule", "")
        _, start, _, band, frequency = min(choices)
        return (band, frequency), ("Prochain créneau · {} UTC", start)

    def _forced_band_hop_bands(self, now: datetime | None = None) -> tuple[str, ...]:
        now = now or self._last_runtime_at or datetime.now(timezone.utc)
        mode = self.status.mode or "FT8"
        configured = (
            self.config.forced_band_hop_bands
            if self.config.forced_band_hopping_enabled
            else self.config.allowed_auto_hop_bands
        )
        bands = tuple(
            dict.fromkeys(
                band.strip().lower()
                for band in configured
                if isinstance(band, str)
                and band.strip()
                and band.strip().lower() not in self._swr_excluded_bands
                and self._scheduled_band_allowed(band.strip().lower(), now)
                and self._window_profile_ready(band.strip().lower())
                and self._band_frequency(band.strip(), mode) is not None
            )
        )
        if self.config.forced_band_hopping_enabled:
            return bands
        preferred, probes = self._split_bands_by_propagation(bands)
        return preferred + probes

    def _timed_band_hopping_enabled(self) -> bool:
        if self.config.forced_band_hopping_enabled:
            return self.config.forced_band_hop_interval_minutes > 0
        return self.config.automatic_band_hopping_enabled and self.config.maximum_band_dwell_minutes > 0

    def _timed_band_hop_interval_minutes(self) -> float:
        if self.config.forced_band_hopping_enabled:
            return self.config.forced_band_hop_interval_minutes
        return self.config.maximum_band_dwell_minutes

    def _clear_rotation_clock(self) -> None:
        self._forced_band_hop_dwell_band = None
        self._forced_band_hop_dwell_started_at = None
        self._forced_band_hop_pending_band = None

    def _observe_forced_band_hop_status(self, now: datetime) -> None:
        if not getattr(self.control, "armed", False) or not self.status.dial_frequency:
            return
        if self.status.mode not in ("FT8", "FT4"):
            self._clear_rotation_clock()
            return
        if not self._timed_band_hopping_enabled() or self._pending_dial_frequency is not None:
            return
        bands = self._forced_band_hop_bands()
        if not bands:
            if self._windows_active():
                return
            self._warn_forced_band_hop_configuration()
            return
        current_band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        if current_band is None:
            self._clear_rotation_clock()
            return
        if current_band in bands and self._forced_band_hop_dwell_band != current_band:
            self._forced_band_hop_pending_band = None
            self._start_forced_band_hop_dwell(current_band, now)
        elif (
            current_band not in bands
            and self._forced_band_hop_pending_band is None
            and (current_band != self._forced_band_hop_dwell_band or current_band in self._swr_excluded_bands)
        ):
            self._forced_band_hop_pending_band = bands[0]
            LOGGER.info("[BAND-HOP] Current band is outside the configured sequence; pending %s", bands[0])

    def _run_forced_band_hop(self, now: datetime) -> None:
        if (self._swr_recovery is not None or not self._timed_band_hopping_enabled()
                or not getattr(self.control, "armed", False) or self._band_transition_pending()
                or not self.status.dial_frequency or self.status.mode not in ("FT8", "FT4")):
            return
        bands = self._forced_band_hop_bands()
        # A QSO can defer a rotation past an SWR exclusion or a mode change.
        if self._forced_band_hop_pending_band and self._forced_band_hop_pending_band not in bands:
            self._forced_band_hop_pending_band = None
        if not bands:
            if self._windows_active():
                return
            self._warn_forced_band_hop_configuration()
            return
        if self._outside_rotation_window(now):
            self._forced_band_hop_pending_band = bands[0]
        if self._forced_band_hop_pending_band is None:
            started_at = self._forced_band_hop_dwell_started_at
            current_band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
            if started_at is None or not current_band or current_band != self._forced_band_hop_dwell_band:
                return
            if now - started_at < timedelta(minutes=self._timed_band_hop_interval_minutes()):
                return
            target = self._next_forced_band_hop_band()
            if target is None:
                LOGGER.warning("[BAND-HOP] No alternate configured band is available; restarting dwell")
                self._start_forced_band_hop_dwell(current_band, now)
                return
            self._forced_band_hop_pending_band = target
            LOGGER.info("[BAND-HOP] Dwell expired on %s", current_band)
            if self.engine.state.session.state is not QsoState.IDLE or self.finalization.active:
                LOGGER.info("[BAND-HOP] QSO active, deferring hop to %s", target)
        target = self._forced_band_hop_pending_band
        if target is None or self._rotation_settling(now) or not self._forced_band_hop_safe():
            return
        frequency = self._band_frequency(target, self.status.mode or "FT8")
        if frequency is None:
            LOGGER.warning("[BAND-HOP] No frequency is configured for %s in %s; remaining on the current band", target, self.status.mode or "unknown")
            self._forced_band_hop_pending_band = None
            return
        if self._request_band_change(target, frequency, now, "forced"):
            self._forced_band_hop_pending_band = None

    def _start_forced_band_hop_dwell(self, band: str, now: datetime) -> None:
        self._forced_band_hop_pending_band = None
        self._forced_band_hop_dwell_band = band
        self._forced_band_hop_dwell_started_at = now
        LOGGER.info(
            "[BAND-HOP] Started dwell on %s for %g min",
            band,
            self._timed_band_hop_interval_minutes(),
        )

    def _next_forced_band_hop_band(self, now: datetime | None = None) -> str | None:
        bands = self._forced_band_hop_bands(now)
        current_band = BandResolver().resolve(self.status.dial_frequency) if self.status.dial_frequency else None
        if current_band not in bands:
            return bands[0] if bands else None
        if len(bands) < 2:
            return None
        start = bands.index(current_band)
        if not self.config.forced_band_hopping_enabled:
            ordered = bands[start + 1:] + bands[:start]
            candidates = [b for b in ordered if self._band_frequency(b, self.status.mode or "FT8") is not None]
            learned = self._learned_next_band(candidates, current_band)
            if learned:
                return learned
        for offset in range(1, len(bands)):
            candidate = bands[(start + offset) % len(bands)]
            if self._band_frequency(candidate, self.status.mode or "FT8") is not None:
                return candidate
        return None

    def _rotation_settling(self, now: datetime) -> bool:
        return self._rotation_rx_ready_at is not None and now < self._rotation_rx_ready_at

    def _forced_band_hop_safe(self) -> bool:
        return bool(
            getattr(self.control, "armed", False)
            and self.status.instance_id
            and not self.status.transmitting
            and not self.status.tx_enabled
            and self._swr_recovery is None
            and (self._band_resume_at is None or (self._last_runtime_at or datetime.now(timezone.utc)) >= self._band_resume_at)
            and self.pending_tx_audio_attenuation is None
            and self.engine.state.session.state is QsoState.IDLE
            and not self.finalization.active
            and self._pending_watchdog_halt is None
            and not self._band_transition_pending()
            and not self.engine.pending_direct_snapshot(self._last_runtime_at or datetime.now(timezone.utc))
        )

    def rotation_status(self, now: datetime):
        """One snapshot for the main window and station checks. Never issue a command."""
        if self._rotation_error:
            return None, ("Fréquence non confirmée · {}", self._rotation_error)
        if self._swr_recovery is not None or self._hamlib_swr_fault_latched:
            return None, ("Rotation suspendue · protection SWR", "")
        if self._blocked_band_drive_change is not None:
            return None, ("Profil TX à vérifier · {}", self._blocked_band_drive_change.band)
        if self._pending_dial_frequency and getattr(self.control, "armed", False):
            p = self._pending_dial_frequency
            label = "Nouvel essai AP1 · {}" if p.retried else "Confirmation WSJT-X · {}"
            return (p.band, p.frequency_hz), (label, f"{p.frequency_hz / 1e6:.6f} MHz")
        if not self.status.instance_id or not self.status.dial_frequency or not BandResolver().resolve(self.status.dial_frequency):
            return None, ("En attente de la fréquence WSJT-X", "")
        if not getattr(self.control, "armed", False):
            return None, ("Rotation en pause · désarmé", "")
        if self._band_transition_pending() or self.pending_tx_audio_attenuation is not None:
            return None, ("Réglage du poste en cours", "")
        if self.stop_after_qso:
            return None, ("Arrêt après le QSO", "")
        if self._windows_active() and not self._forced_band_hop_bands(now):
            return self._next_opening(now, None)
        if self._hunt_active:
            return None, ("Rotation suspendue · Hunt", "")
        dx = self.engine.dx
        if dx.running and dx.listening and dx.started:
            left = max(0, ceil(60 - (now - dx.started).total_seconds()))
            return None, ("Écoute DX · {}", f"{dx.listening.callsign} · {left} s")
        timed = self._timed_band_hopping_enabled()
        activity = self.config.automatic_band_hopping_enabled and self.config.adaptive_operation_enabled
        if not timed and not activity:
            return None, ("Manuel", "")
        if self.status.mode not in ("FT8", "FT4"):
            return None, ("Mode hors rotation", "")
        if self._band_resume_at and now < self._band_resume_at:
            return None, ("Stabilisation · {} s", str(ceil((self._band_resume_at - now).total_seconds())))
        if self.status.transmitting or self.status.tx_enabled:
            return None, ("En attente de la fin du TX", "")
        if self._rotation_settling(now):
            return None, ("Stabilisation · {} s", str(ceil((self._rotation_rx_ready_at - now).total_seconds())))
        if self.engine.state.session.state is not QsoState.IDLE or self.finalization.active:
            return None, ("En attente de la fin du QSO", "")
        if self._pending_watchdog_halt is not None or self.engine.pending_direct_snapshot(now):
            return None, ("Rotation en attente", "")
        target = self._forced_band_hop_pending_band
        if target and not self._scheduled_band_allowed(target, now):
            target = None
        if timed and not target:
            target = self._next_forced_band_hop_band(now)
        scheduled = (target, self._band_frequency(target, self.status.mode)) if target else None
        destination = scheduled
        manual_hold = (timed and self._forced_band_hop_dwell_band is not None
                       and self._forced_band_hop_dwell_band not in self._forced_band_hop_bands())
        if activity and not self._forced_band_hop_pending_band and not manual_hold:
            destination = self._next_auto_hop_destination() or scheduled
        if destination is None:
            if self._windows_active():
                return self._next_opening(now, BandResolver().resolve(self.status.dial_frequency))
            return None, ("Aucune autre fréquence disponible", "")
        if self._outside_rotation_window(now):
            return scheduled, ("Rotation en attente", "")
        if scheduled and self._forced_band_hop_dwell_started_at:
            end = self._forced_band_hop_dwell_started_at + timedelta(minutes=self._timed_band_hop_interval_minutes())
            minutes, seconds = divmod(max(0, ceil((end - now).total_seconds())), 60)
            label = "Durée restante max. · {}" if activity else "Rotation dans {}"
            return destination, (label, f"{minutes:02d}:{seconds:02d}")
        return destination, ("Selon l’activité" if activity else "Rotation en attente", "")

    def _warn_forced_band_hop_configuration(self) -> None:
        if not self._forced_band_hop_config_warning_logged:
            LOGGER.warning("[BAND-HOP] Forced hopping is enabled but no configured bands are available")
            self._forced_band_hop_config_warning_logged = True
