"""Recent distinct-station activity per band, used by the propagation policy."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime


class BandActivityTracker:
    """Count distinct callsigns heard on each band inside a rolling window."""

    def __init__(self, window_seconds: float = 600.0) -> None:
        self.window_seconds = max(1.0, float(window_seconds))
        self._observations: dict[str, dict[str, float]] = defaultdict(dict)
        # A refreshed station may leave this lower bound behind. At worst
        # that causes one early scan, never a late expiry.
        self._oldest: dict[str, float] = {}

    def note(self, band: str, callsign: str, now: datetime) -> None:
        normalized = band.strip().lower()
        if not normalized or not callsign.strip():
            return
        stamp = now.timestamp()
        self._prune(normalized, stamp)
        self._observations[normalized][callsign.strip().upper()] = stamp
        self._oldest[normalized] = min(self._oldest.get(normalized, stamp), stamp)

    def count(self, band: str, now: datetime) -> int:
        normalized = band.strip().lower()
        self._prune(normalized, now.timestamp())
        return len(self._observations.get(normalized, {}))

    def counts(self, now: datetime) -> dict[str, int]:
        stamp = now.timestamp()
        for band in list(self._observations):
            self._prune(band, stamp)
        return {band: len(stations) for band, stations in self._observations.items()}

    def reset(self, band: str | None = None) -> None:
        if band is None:
            self._observations.clear()
            self._oldest.clear()
        else:
            normalized = band.strip().lower()
            self._observations.pop(normalized, None)
            self._oldest.pop(normalized, None)

    def _prune(self, band: str, stamp: float) -> None:
        stations = self._observations.get(band)
        cutoff = stamp - self.window_seconds
        if not stations or self._oldest[band] >= cutoff:
            return
        expired = [callsign for callsign, observed in stations.items() if observed < cutoff]
        for callsign in expired:
            stations.pop(callsign, None)
        if stations:
            self._oldest[band] = min(stations.values())
        else:
            self.reset(band)
