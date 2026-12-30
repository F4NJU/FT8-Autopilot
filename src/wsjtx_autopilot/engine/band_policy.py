"""Conservative propagation policy for automatic band scanning.

The policy never authorizes transmission by itself.  It only orders the bands
the operator already allowed for automatic hopping.  Bands considered
unfavorable for the current day/night condition are moved to a short probe
round instead of being removed: real decodes on those bands restore them.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from functools import lru_cache

from .location import grid_to_location

_DAY_UNFAVORABLE = frozenset({"160m", "80m", "60m"})
_NIGHT_UNFAVORABLE = frozenset({"6m", "10m", "12m", "15m"})


def is_local_daylight(now: datetime, local_grid: str = "") -> bool:
    """Approximate local daylight from the station locator, then UTC as fallback."""
    bounds = _daylight_bounds(local_grid, now.date())
    if bounds is None:
        return 7 <= now.hour < 19
    sunrise, sunset = bounds
    minutes = now.hour * 60.0 + now.minute + now.second / 60.0
    if sunrise <= sunset:
        return sunrise <= minutes < sunset
    return minutes >= sunrise or minutes < sunset


@lru_cache(maxsize=32)
def _daylight_bounds(local_grid: str, day: date) -> tuple[float, float] | None:
    """Sunrise and sunset depend on the locator and day, not the queried band."""
    location = grid_to_location(local_grid)
    if location is None:
        return None

    latitude = math.radians(max(-89.0, min(89.0, location.latitude)))
    day_of_year = day.timetuple().tm_yday
    declination = math.radians(23.44 * math.sin(math.radians(360.0 / 365.0 * (day_of_year - 81))))
    cosine_hour_angle = -math.tan(latitude) * math.tan(declination)
    if cosine_hour_angle <= -1:
        return 0.0, 1440.0
    if cosine_hour_angle >= 1:
        return 0.0, 0.0
    hour_angle = math.degrees(math.acos(cosine_hour_angle)) / 15.0

    solar_noon_utc_minutes = 720.0 - 4.0 * location.longitude
    sunrise = (solar_noon_utc_minutes - hour_angle * 60.0) % 1440.0
    sunset = (solar_noon_utc_minutes + hour_angle * 60.0) % 1440.0
    return sunrise, sunset


def favorable_band(band: str, now: datetime, local_grid: str = "") -> bool:
    """Return whether a band is propagation-favorable at this station/time."""
    normalized = band.strip().lower()
    if is_local_daylight(now, local_grid):
        return normalized not in _DAY_UNFAVORABLE
    return normalized not in _NIGHT_UNFAVORABLE


def band_worth_visiting(
    band: str,
    now: datetime,
    local_grid: str = "",
    recent_decodes: int = 0,
    minimum_decodes_to_keep: int = 2,
) -> bool:
    """Unfavorable bands stay in service when recent decodes prove activity."""
    if favorable_band(band, now, local_grid):
        return True
    threshold = max(1, int(minimum_decodes_to_keep))
    return int(recent_decodes) >= threshold


def split_bands_by_propagation(
    bands: tuple[str, ...] | list[str],
    now: datetime,
    local_grid: str = "",
    activity_counts: dict[str, int] | None = None,
    minimum_decodes_to_keep: int = 2,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return ``(preferred, probes)`` while preserving relative band order."""
    counts = activity_counts or {}
    preferred: list[str] = []
    probes: list[str] = []
    for band in dict.fromkeys(value.strip().lower() for value in bands if isinstance(value, str) and value.strip()):
        if band_worth_visiting(
            band,
            now,
            local_grid,
            counts.get(band, 0),
            minimum_decodes_to_keep,
        ):
            preferred.append(band)
        else:
            probes.append(band)
    return tuple(preferred), tuple(probes)
