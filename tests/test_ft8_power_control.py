"""Only simulated WSJT-X, PTT and power meters, including the AP1 return path."""
from dataclasses import replace
from datetime import timedelta

import pytest
from test_alc_recovery import Station
from test_ftx1 import ENDPOINT, heartbeat, status

from wsjtx_autopilot.runtime_support.power_control import whole_watts


def station():
    s = Station()
    s.app.config = replace(s.app.config, ftx1_auto_apply_band_profiles=True)
    s.drive.remember_cut(s.band, 62, persist=True)
    s.cat.is_ftx1 = True
    s.cat.read_ptt = lambda: s.app.status.transmitting
    s.cat.swr_protection_capability = lambda: "numeric"
    s.cat.rf_power_fraction = 0.50
    s.cat.read_configured_power = lambda: round(s.cat.rf_power_fraction * 100)
    s.app.current_tx_audio_attenuation = 37
    return s


def arm(s, expected):
    s.app.control.disarm("start")
    s.app.handle(heartbeat(), s.now, ENDPOINT)
    s.app.handle(status(s.cat.frequency), s.now, ENDPOINT)
    assert s.app.arm_control()
    assert s.app.pending_tx_audio_attenuation == expected
    assert s.app.control.profile_pending
    s.end = s.now
    s.ack(expected)
    assert not s.app.control.profile_pending
    s.now += timedelta(seconds=5)


def frame(power, alc=0.234375):
    return [(power, alc, 1.48)] * 23 + [(0, alc, 1.0)]


def test_start_by_band_and_power_learns_only_after_clean_frame():
    s = station()
    arm(s, 40)
    assert s.app.adaptive_snapshot()["ftx1"]["protective_start"] is None
    assert s.drive.power_level("20m", 50) is None
    assert s.tx(readings=frame(43)) == 39
    s.ack(39)
    assert s.drive.power_level("20m", 50) is None
    assert s.tx(readings=frame(48)) is None
    assert s.drive.power_level("20m", 50) == 39
    assert s.app.adaptive_snapshot()["ftx1"]["saved_tx_audio_attenuation"] == 39
    assert s.saved.validated_attenuation == 38 and s.saved.protective_attenuation == 62
    arm(s, 39)
    s.cat.rf_power_fraction = 0.65
    arm(s, 40)
    assert s.tx(readings=frame(57, 0.266)) is None
    assert s.drive.power_level("20m", 65) == 40
    assert s.drive.power_level("20m", 50) == 39


def test_first_clean_frame_moves_even_below_55_percent_then_tapers():
    s = station()
    s.cat.read_configured_power = lambda: None
    arm(s, 62)
    s.cat.read_configured_power = lambda: 50
    for power, expected in [(26, 56), (32, 50), (36, 46), (39, 44), (42, 43)]:
        assert s.tx(readings=frame(power)) == expected
        assert s.app._alc_low_run == (None, 0)
        s.ack(expected)
        assert s.drive.power_level("20m", 50) is None
    assert s.tx(readings=frame(45)) is None
    assert s.drive.power_level("20m", 50) == 43
    assert not s.cat.frequency_requests and not s.cat.gains and not s.cat.tune_start_count


@pytest.mark.parametrize("watts,alc", [(38, 0.23), (40, 0.23), (44, 0.35), (51, 0.23), (52, 0.23)])
def test_bad_gain_step_returns_to_40w_without_oscillating(watts, alc):
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(40)) == 39
    s.ack(39)
    assert s.tx(readings=frame(watts, alc)) == 40
    s.ack(40)
    for _ in range(3):
        assert s.tx(readings=frame(40)) is None
        assert not s.app.last_tx_diagnosis.warning
    assert s.drive.power_level("20m", 50) == 40
    arm(s, 40)


def test_persistent_saturation_still_cuts_and_restart_respects_it():
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(48, 1.0)) == 52
    s.ack(52)
    arm(s, 52)
    assert s.tx(readings=frame(29)) == 46
    assert s.saved.tx_audio_attenuation == 38
    assert s.drive.power_level("20m", 50) is None


@pytest.mark.parametrize("case", ["missing_ptt", "missing_swr", "swr", "short", "power", "alc",
                                  "peak", "spread", "target", "unreadable", "missing_telemetry"])
def test_failed_measurement_cannot_raise_or_save(case):
    s = station()
    arm(s, 40)
    rows = frame(27)
    if case == "missing_ptt":
        s.cat.read_ptt = lambda: None
    elif case == "missing_swr":
        rows[3] = (27, 0.23, None)
    elif case == "swr":
        rows[5] = (27, 0.23, s.app.config.ftx1_swr_limit)
    elif case == "short":
        rows = rows[:16]
    elif case == "power":
        rows[1] = (0, 0.23, 1.2)
    elif case == "alc":
        rows[5] = (27, None, 1.2)
    elif case == "peak":
        rows[4] = (27, 0.70, 1.2)
    elif case == "spread":
        rows[4] = (36, 0.23, 1.2)
    elif case == "target":
        s.cat.read_configured_power = lambda: 65
    elif case == "unreadable":
        s.cat.read_configured_power = lambda: None
    elif case == "missing_telemetry":
        s.cat.read_requested_power_watts = lambda *_: None
    assert s.tx(readings=rows) is None
    assert s.drive.power_level("20m", 50) is None


def test_manual_change_and_foreign_ack_are_not_evidence_for_reversal():
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(26)) == 34
    s.ack(34, endpoint=("127.0.0.1", 9999))
    assert s.app.pending_tx_audio_attenuation == 34 and not s.app._ft8_step.confirmed
    s.ack(34)
    assert s.app._ft8_step.confirmed
    s.ack(37, delay=1)
    assert s.app._ft8_step is None
    assert s.tx(readings=frame(47)) is None
    assert s.drive.power_level("20m", 50) == 37


def test_ft8_setpoint_rounding_and_qsy():
    assert whole_watts(49.999) == 50
    assert whole_watts(49.99) is None
    s = station()
    s.drive.update_profile_attenuation("15m", 54, validated=True)
    s.drive.remember_power_level("15m", 50, 56)
    s.cat.read_requested_power_watts = lambda *_: 49.999
    s.app.control.disarm("start")
    s.app.handle(heartbeat(), s.now, ENDPOINT)
    s.app.handle(status(s.cat.frequency), s.now, ENDPOINT)
    assert s.app.arm_control("15m")
    s.app.handle(status(21_074_000), s.now, ENDPOINT)
    assert s.app.pending_tx_audio_attenuation == 56
    s.end = s.now
    s.ack(56)
    assert s.app.control.armed and not s.app.control.profile_pending


def test_short_frame_preserves_confirmed_provenance_after_a_large_cut():
    s = station()
    s.cat.read_configured_power = lambda: None
    arm(s, 62)
    s.cat.read_configured_power = lambda: 50
    assert s.tx(readings=frame(26)) == 56
    s.ack(56)
    assert s.tx(readings=frame(28)[:13]) is None
    assert not s.app.adaptive_snapshot()["ftx1"]["profile_warning"]
    assert s.tx(readings=frame(32)) == 50
    s.ack(50)
    assert s.tx(readings=frame(46)) is None
    assert s.drive.power_level("20m", 50) is None  # outside the persistent reference guard
    arm(s, 50)
    assert s.tx(readings=frame(34)) == 46


def test_unreadable_power_at_arm_preserves_session_cut():
    s = station()
    s.drive.update_profile_attenuation("20m", 38, validated=True)
    arm(s, 38)
    assert s.tx(readings=frame(51, 1.0)) == 50
    s.ack(50)
    s.cat.read_configured_power = lambda: None
    arm(s, 50)


def test_flat_response_far_below_target_retries_with_a_smaller_step():
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(28)) == 34
    s.ack(34)
    assert s.tx(readings=frame(28)) == 40
    s.ack(40)
    assert s.tx(readings=frame(28)) == 37


def test_clips_fast_gain_at_profile_limit_and_uses_fine_step_for_elevated_swr():
    s = station()
    arm(s, 40)
    s.ack(28, delay=1)
    assert s.tx(readings=frame(36)) == 27
    s.ack(27)
    assert s.tx(readings=frame(36)) is None
    assert s.app.adaptive_snapshot()["ftx1"]["increase_blocked"]
    s.ack(40, delay=1)
    assert s.tx(readings=[(26, 0.23, 1.65)] * 23) == 39
    assert not s.app.adaptive_snapshot()["ftx1"]["increase_blocked"]


def test_no_comparison_after_setpoint_change():
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(30)) == 34
    s.ack(34)
    s.cat.rf_power_fraction = 0.65
    assert s.tx(readings=frame(26)) == 28
    assert s.drive.power_level("20m", 50) is None


@pytest.mark.parametrize("tail", [(38, 0.23, 1.4), (43, 0.35, 1.4)])
def test_falling_output_or_rising_alc_at_end_of_frame_reverses_last_increase(tail):
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(40)) == 39
    s.ack(39)
    assert s.tx(readings=frame(42)[:20] + [tail] * 3) == 40
    s.ack(40)
    assert s.tx(readings=frame(40)) is None
    assert s.drive.power_level("20m", 50) == 40


def test_one_transient_alc_peak_does_not_set_a_false_limit():
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(40)) == 39
    s.ack(39)
    assert s.tx(readings=frame(42)[:22] + [(42, 0.42, 1.4)]) is None
    assert s.tx(readings=frame(42)) == 38
    assert s.drive.power_level("20m", 50) is None


@pytest.mark.parametrize("watts,expected", [(30, 34), (54, 41)])
def test_missing_ap1_ack_invalidates_old_level_and_requires_fresh_readback(watts, expected):
    s = station()
    arm(s, 40)
    assert s.tx(readings=frame(watts)) == expected
    s.app.handle(None, s.end + timedelta(seconds=2.1), ENDPOINT)
    assert s.app.current_tx_audio_attenuation is None
    assert s.app.pending_tx_audio_attenuation is None
    assert s.app._ft8_step is None
    s.ack(expected, delay=2.2, endpoint=("127.0.0.1", 9999))
    assert s.app.current_tx_audio_attenuation is None
    assert s.tx(readings=frame(48)) is None
    assert s.drive.power_level("20m", 50) is None
    s.ack(expected)
    assert s.app.current_tx_audio_attenuation == expected
