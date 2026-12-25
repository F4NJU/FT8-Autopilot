"""FT8 channel planning shared by Hunt, Reply and adaptive scanning."""

from __future__ import annotations

from datetime import datetime, timezone

from wsjtx_autopilot.engine.adaptive import DEFAULT_BAND_PROFILES, PRIMARY_FT8_DIALS
from wsjtx_autopilot.engine.band_policy import split_bands_by_propagation
from wsjtx_autopilot.worked.bands import BandResolver

from .models import HuntRemoteSpot

# The normal FT8 watering holes are defined in DEFAULT_BAND_PROFILES.  These
# additional dial frequencies are the conventional DXpedition / secondary FT8
# channels shipped by WSJT-X.  They are deliberately a receive scan target;
# a normal QSO still has to originate from a local WSJT-X Decode.
_SECONDARY_FT8_DIAL_FREQUENCIES = {
    "80m": 3_567_000,
    "40m": 7_056_000,
    "30m": 10_131_000,
    "20m": 14_090_000,
    "17m": 18_095_000,
    "15m": 21_091_000,
    "12m": 24_911_000,
    "10m": 28_091_000,
    "6m": 50_323_000,
}


class FrequencyPlanMixin:
    def _remote_spot_frequency(self, spot: HuntRemoteSpot | None, band: str) -> int | None:
        """Pick the nearest configured FT8 scan channel for a remote spot.

        PSK Reporter may report any dial offset used by the transmitting
        station.  Remote information is guidance, not authority to retune the
        radio to an arbitrary frequency: Reply and Hunt use only the primary
        or secondary FT8 channels configured for that band.
        """
        channels = self._scan_frequencies(band, "FT8")
        if not channels:
            return None
        if spot is None or spot.frequency_hz is None:
            return channels[0]
        return min(channels, key=lambda frequency: abs(frequency - int(spot.frequency_hz)))

    def _split_bands_by_propagation(self, bands: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return preferred bands and a short probe list of unfavorable bands."""
        if not getattr(self.config, "propagation_band_filter_enabled", False):
            return tuple(bands), ()
        observed_at = getattr(self, "_last_runtime_at", None) or datetime.now(timezone.utc)
        counts = self.band_activity.counts(observed_at) if hasattr(self, "band_activity") else {}
        return split_bands_by_propagation(
            bands,
            observed_at,
            getattr(self.status, "local_grid", "") or "",
            counts,
            getattr(self.config, "propagation_min_decodes_to_keep", 2),
        )

    def _learned_next_band(self, ordered, current):
        history = getattr(self, "station_history", None)
        if (history is None or not self.config.learn_band_activity or not self.config.automatic_band_hopping_enabled
                or self.config.forced_band_hopping_enabled):
            return None
        now = self._last_runtime_at or datetime.now(timezone.utc)
        preferred, _ = self._split_bands_by_propagation(tuple(ordered))
        return history.choose(ordered, current, now, self.status.mode or "FT8", self.band_activity.counts(now), preferred)

    def _next_auto_hop_band(self) -> str | None:
        destination = self._next_auto_hop_destination()
        return destination[0] if destination is not None else None

    def _next_auto_hop_destination(self) -> tuple[str, int] | None:
        """Return the next primary/secondary FT8 scan position.

        Favorable bands are visited first on their normal FT8 frequency, then
        on their secondary DX channel.  Unfavorable bands with too few recent
        decodes stay in a short probe round instead of being discarded.
        SWR-excluded bands are intentionally absent, so the scanner can never
        bring them back into service.
        """
        allowed = tuple(
            band for band in dict.fromkeys(band.lower() for band in self.config.allowed_auto_hop_bands)
            if band not in self._swr_excluded_bands
            and self._scheduled_band_allowed(band, self._last_runtime_at or datetime.now(timezone.utc))
            and self._window_profile_ready(band)
        )
        if not allowed or self.status.dial_frequency is None:
            return None
        preferred, probes = self._split_bands_by_propagation(allowed)
        current = (BandResolver().resolve(self.status.dial_frequency) or "").lower()
        positions = tuple(
            (band, frequency)
            for band in preferred
            for frequency in self._scan_frequencies(band, self.status.mode or "")
        )
        positions += tuple(
            (band, frequency)
            for band in probes
            for frequency in self._scan_frequencies(band, self.status.mode or "")[:1]
        )
        if not positions:
            return None
        for index, position in enumerate(positions):
            if position == (current, self.status.dial_frequency):
                rotated = positions[index + 1:] + positions[:index + 1]
                # Always try the secondary channel before leaving the band.
                if rotated[0][0] != current:
                    order = tuple(dict.fromkeys(band for band, _ in rotated))
                    learned = self._learned_next_band(order, current)
                    if learned:
                        return next(item for item in rotated if item[0] == learned)
                return rotated[0]
        if current in allowed:
            return next((position for position in positions if position[0] == current), positions[0])
        return positions[0]

    def _scan_frequencies(self, band: str, mode: str) -> tuple[int, ...]:
        primary = self._band_frequency(band, mode)
        if primary is None:
            return ()
        if self.config.autocq_enabled:
            return (primary,)
        frequencies = [primary]
        secondary = _SECONDARY_FT8_DIAL_FREQUENCIES.get(band.lower()) if mode.upper() == "FT8" else None
        if secondary is not None and secondary != primary and BandResolver().resolve(secondary) == band.lower():
            frequencies.append(secondary)
        return tuple(frequencies)

    def _band_frequency(self, band: str, mode: str) -> int | None:
        if self.config.autocq_enabled:
            return PRIMARY_FT8_DIALS.get(band.lower()) if mode.upper() == "FT8" else None
        override = self.config.auto_hop_band_frequencies.get(band.lower(), {}).get(mode.upper())
        if override is not None:
            return override if isinstance(override, int) and BandResolver().resolve(override) == band.lower() else None
        profile = next((item for item in DEFAULT_BAND_PROFILES if item.band.lower() == band.lower()), None)
        return profile.frequency_for(mode) if profile is not None else None
