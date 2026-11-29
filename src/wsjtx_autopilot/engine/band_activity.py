"""Recent distinct-station activity per band, used by the propagation policy."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime


class BandActivityTracker:
    """Count distinct callsigns heard on each band inside a rolling window."""

    def __init__(self, window_seconds: float = 600.0) -> None:
        self.window_seconds = max(1.0, float(window_seconds))
        self._observations: dict[str, dict[str, datetime]] = defaultdict(dict)

    def note(self, band: str, callsign: str, now: datetime) -> None:
        normalized = band.strip().lower()
        if not normalized or not callsign.strip():
            return
        self._prune(normalized, now)
        self._observations[normalized][callsign.strip().upper()] = now

    def count(self, band: str, now: datetime) -> int:
        normalized = band.strip().lower()
        self._prune(normalized, now)
        return len(self._observations.get(normalized, {}))

    def counts(self, now: datetime) -> dict[str, int]:
        for band in list(self._observations):
            self._prune(band, now)
        return {band: len(stations) for band, stations in self._observations.items()}

    def reset(self, band: str | None = None) -> None:
        if band is None:
            self._observations.clear()
        else:
            self._observations.pop(band.strip().lower(), None)

    def _prune(self, band: str, now: datetime) -> None:
        stations = self._observations.get(band)
        if not stations:
            return
        cutoff = now.timestamp() - self.window_seconds
        expired = [callsign for callsign, observed in stations.items() if observed.timestamp() < cutoff]
        for callsign in expired:
            stations.pop(callsign, None)
        if not stations:
            self._observations.pop(band, None)
