from datetime import datetime, timedelta, timezone

from wsjtx_autopilot.engine.band_activity import BandActivityTracker
from wsjtx_autopilot.engine.band_policy import (
    band_worth_visiting,
    is_local_daylight,
    split_bands_by_propagation,
)

DAY = datetime(2026, 6, 29, 12, tzinfo=timezone.utc)
NIGHT = datetime(2026, 6, 29, 23, tzinfo=timezone.utc)
LOCAL_GRID = "JN18AA"


def test_local_daylight_uses_station_locator() -> None:
    assert is_local_daylight(DAY, LOCAL_GRID)
    assert not is_local_daylight(NIGHT, LOCAL_GRID)


def test_polar_day_and_night_change_with_date_and_hemisphere():
    winter = DAY.replace(month=12)
    for hour in (0, 12, 23):
        assert is_local_daylight(DAY.replace(hour=hour), "JR08")
        assert not is_local_daylight(winter.replace(hour=hour), "JR08")
        assert not is_local_daylight(DAY.replace(hour=hour), "JA01")
        assert is_local_daylight(winter.replace(hour=hour), "JA01")
    assert not is_local_daylight(DAY.replace(hour=6), "")
    assert is_local_daylight(DAY.replace(hour=7), "")


def test_activity_refresh_clock_rollback_and_inclusive_boundary():
    tracker = BandActivityTracker(10)
    tracker.note("20m", "F1ABC", DAY)
    tracker.note("20M", "f1abc", DAY + timedelta(seconds=8))
    tracker.note("20m", "F2ABC", DAY - timedelta(seconds=3))
    tracker.note("15m", "F2ABC", DAY)
    assert tracker.counts(DAY + timedelta(seconds=7)) == {"20m": 2, "15m": 1}
    assert tracker.counts(DAY + timedelta(seconds=7, microseconds=1)) == {"20m": 1, "15m": 1}
    assert tracker.counts(DAY + timedelta(seconds=18)) == {"20m": 1}
    tracker.reset("20M")
    assert not tracker.counts(DAY)
    tracker.note("15m", "F2ABC", DAY)
    tracker.reset()
    assert not tracker.counts(DAY)


def test_unfavorable_day_bands_are_moved_to_probe_round() -> None:
    preferred, probes = split_bands_by_propagation(
        ("160m", "80m", "60m", "40m", "20m"), DAY, LOCAL_GRID
    )

    assert preferred == ("40m", "20m")
    assert probes == ("160m", "80m", "60m")


def test_unfavorable_night_bands_are_moved_to_probe_round() -> None:
    preferred, probes = split_bands_by_propagation(
        ("40m", "20m", "15m", "10m", "6m"), NIGHT, LOCAL_GRID
    )

    assert preferred == ("40m", "20m")
    assert probes == ("15m", "10m", "6m")


def test_recent_decodes_restore_an_unfavorable_band() -> None:
    tracker = BandActivityTracker(window_seconds=600.0)
    tracker.note("15m", "F1ABC", NIGHT)
    tracker.note("15m", "F2ABC", NIGHT)
    tracker.note("15m", "F1ABC", NIGHT)

    counts = tracker.counts(NIGHT)
    assert counts["15m"] == 2

    assert not band_worth_visiting("15m", NIGHT, LOCAL_GRID, 1, 2)
    assert band_worth_visiting("15m", NIGHT, LOCAL_GRID, counts["15m"], 2)
    preferred, probes = split_bands_by_propagation(
        ("40m", "15m", "10m"), NIGHT, LOCAL_GRID, counts, 2
    )
    assert preferred == ("40m", "15m")
    assert probes == ("10m",)


def test_expired_activity_is_forgotten() -> None:
    tracker = BandActivityTracker(window_seconds=10.0)
    tracker.note("160m", "F1ABC", DAY)
    assert tracker.count("160m", DAY) == 1

    assert tracker.count("160m", DAY.replace(second=11)) == 0
    assert tracker.counts(DAY.replace(second=11)) == {}
