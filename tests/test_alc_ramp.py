"""Accelerated FT8 recovery on an AP1-confirmed saved start. No radio I/O."""

from dataclasses import replace

import pytest
from test_alc_recovery import low_frame, restored_station


def start():
    s = restored_station()
    s.cat.rf_power_fraction = 0.50
    return s


def test_replay_low_20m_readings_and_continue_only_with_fresh_evidence():
    s = start()
    first = [(29.33, 0.219, 1.078)] * 4 + [(28.67, 0.203, 1.039)] * 17 + [(28, 0.188, 1.039)] * 2
    second = [(28, 0.219, 1.078)] * 18 + [(27.33, 0.203, 1.039)] * 5
    for frame in (first, second):
        frame.append((0, 0.219, 1.0))
    assert s.tx(readings=first) is None
    assert s.app.adaptive_snapshot()["ftx1"]["low_required"] == 2
    assert s.tx(readings=second) == 59
    assert s.app.current_tx_audio_attenuation == 62
    assert not s.app._alc_recovery.confirmed
    s.ack(59)
    assert s.app._alc_low_run == (None, 0)
    assert s.tx(readings=low_frame(29.33)) is None
    assert s.tx(readings=low_frame(30.0)) == 56
    s.ack(56)
    assert s.tx(readings=low_frame(33.0)) is None
    assert s.tx(readings=low_frame(33.0)) == 54
    s.ack(54)
    for watts, expected in ((35, 52), (37, 50), (39.5, 48)):
        assert s.tx(readings=low_frame(watts)) is None
        assert s.app.adaptive_snapshot()["ftx1"]["low_required"] == 2
        assert s.tx(readings=low_frame(watts)) == expected
        s.ack(expected)
    for count in range(1, 4):
        assert s.tx(readings=low_frame(40)) is None
        view = s.app.adaptive_snapshot()["ftx1"]
        assert view["low_progress"] == 0 and view["protective_progress"] == count
    assert s.app.current_tx_audio_attenuation == 48
    assert s.saved.validated_attenuation == 38 and s.saved.protective_attenuation == 62
    assert not s.cat.gains and not s.cat.frequency_requests and not s.cat.tune_start_count


@pytest.mark.parametrize(("first", "second", "expected"), [
    (32.49, 32.49, 59), (32.5, 32.5, 60), (32, 32.67, 60), (32.67, 32, 60),
    (38, 39.9, 60), (39.9, 40, None), (40, 39.9, None),
])
def test_choose_smaller_qualified_step_across_65_percent_and_stop_at_80(first, second, expected):
    s = start()
    assert s.tx(readings=low_frame(first)) is None
    assert s.tx(readings=low_frame(second)) == expected


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("case", ["alc", "peak", "spread", "swr", "ptt", "missing", "no_gain", "overshoot"])
def test_middle_step_requires_two_fresh_reliable_frames_after_ack(index, case):
    s = start()
    assert s.tx(readings=low_frame(35)) is None
    assert s.tx(readings=low_frame(35)) == 60
    s.ack(60)
    for i in range(2):
        rows = low_frame(37)
        s.cat.read_ptt = lambda: True
        if i == index:
            if case == "alc":
                rows[5] = (37, 0.26, 1.05)
            elif case == "peak":
                rows[5] = (40, 0.23, 1.05)
            elif case == "spread":
                rows[5] = (32, 0.23, 1.05)
            elif case == "swr":
                rows[5] = (37, 0.23, 1.51)
            elif case == "ptt":
                s.cat.read_ptt = lambda: None
            elif case == "missing":
                rows[5] = (37, 0.23, None)
            elif case == "no_gain":
                rows = low_frame(35.4)
            elif case == "overshoot":
                rows = low_frame(39.1)
        assert s.tx(readings=rows) is None
    assert s.app.current_tx_audio_attenuation == 60


def test_truncated_middle_step_cannot_continue_the_ramp():
    s = start()
    s.app.config = replace(s.app.config, ftx1_alc_attenuation_step=1)
    assert s.tx(readings=low_frame(36)) is None
    assert s.tx(readings=low_frame(36)) == 61
    s.ack(61)
    assert s.tx(readings=low_frame(37)) is None
    assert s.tx(readings=low_frame(37)) is None
    assert s.tx(readings=low_frame(37)) == 60


def test_one_off_start_cannot_borrow_the_higher_ceiling_or_repeat():
    for watts, expected in ((36.5, 60), (38, None)):
        s = start()
        wide = low_frame(36)
        wide[6] = (31, 0.23, 1.05)
        assert s.tx(readings=wide) is None
        assert s.tx(readings=low_frame(watts)) == expected
        if expected is not None:
            s.ack(expected)
            for _ in range(2):
                assert s.tx(readings=low_frame(38)) is None


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("case", ["alc", "peak", "dip", "scatter", "mixed", "swr", "ptt",
                                   "missing", "dropout", "too_low", "too_short", "drift"])
def test_both_far_below_target_periods_must_qualify(index, case):
    s = start()
    for i in range(2):
        frame = low_frame(28)
        s.cat.read_ptt = lambda: True
        if index == i:
            if case == "alc":
                frame[9] = (28, 0.266, 1.1)
            elif case == "peak":
                frame[9] = (35, 0.21, 1.1)
            elif case == "dip":
                frame[9] = (24.9, 0.21, 1.1)
            elif case == "scatter":
                frame[3], frame[8] = (26, 0.21, 1.1), (31, 0.21, 1.1)
            elif case == "mixed":
                frame = low_frame(33)
            elif case == "swr":
                frame[9] = (28, 0.21, 1.51)
            elif case == "ptt":
                s.cat.read_ptt = lambda: None
            elif case == "missing":
                frame[9] = (28, 0.21, None)
            elif case == "dropout":
                frame[9] = (0, 0.21, 1.1)
            elif case == "too_low":
                frame = low_frame(27.4)
            elif case == "too_short":
                frame = frame[:12]
            elif case == "drift":
                frame = low_frame(31)
        assert s.tx(readings=frame) is None
    assert s.app.current_tx_audio_attenuation == 62


@pytest.mark.parametrize(("step", "floor", "att"), [(1, 0, 61), (50, 0, 59), (3, 60, 60), (3, 62, None)])
def test_fast_step_never_crosses_configured_step_or_overload_floor(step, floor, att):
    s = start()
    s.app.config = replace(s.app.config, ftx1_alc_attenuation_step=step)
    s.app._alc_floor[("20m", "FT8", 49.999)] = floor
    assert s.tx(readings=low_frame(28)) is None
    assert s.tx(readings=low_frame(28)) == att
    if att is not None and att > 59:
        s.ack(att)
        for _ in range(2):
            assert s.tx(readings=low_frame(30)) is None


@pytest.mark.parametrize(("first", "second"), [(28, 29), (29, 28), (32.2, 30), (30, 32.2), (28, 28)])
def test_unresponsive_or_disproportionate_gain_returns_to_normal_cadence(first, second):
    s = start()
    assert s.tx(readings=low_frame(28)) is None
    assert s.tx(readings=low_frame(28)) == 59
    s.ack(59)
    assert s.tx(readings=low_frame(first)) is None
    assert s.tx(readings=low_frame(second)) is None
    assert s.tx(readings=low_frame(29)) == 58


def test_overload_after_fast_increase_immediately_cuts_and_ends_ramp():
    s = start()
    assert s.tx(readings=low_frame(28)) is None
    assert s.tx(readings=low_frame(28)) == 59
    s.ack(59)
    cut = s.tx(30, 1.0)
    assert cut > 59
    s.ack(cut)
    for _ in range(2):
        assert s.tx(readings=low_frame(28)) is None
