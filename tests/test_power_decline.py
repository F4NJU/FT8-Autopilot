"""Synthetic 65 W replay, with no station connection or radio commands."""
from datetime import timedelta

import pytest
from test_alc_recovery import Station, restored_station
from test_ftx1 import ENDPOINT, heartbeat, status

from wsjtx_autopilot.tx_diagnostics import diagnose_tx


def falling_frame():
    return [(43 - .2 * i, .234375 if i < 10 else .265625, 1.0) for i in range(21)]


def test_edge_medians_ignore_isolated_peak_and_release_zero():
    samples = [(power, alc) for power, alc, _ in falling_frame()] + [(0, 0)]
    samples[0] = (60, .2)
    diagnosis = diagnose_tx(14074000, samples, [True] * 3, 65, .32)
    assert "42.8 → 39.2 W" in diagnosis.details
    assert diagnosis.warning and "sous la consigne" in diagnosis.message
    for broken in (samples[:8], [*samples[:6], (0, 0), *samples[7:]], [*samples[:6], (None, .1), *samples[7:]]):
        assert "→" not in diagnose_tx(14074000, broken, [True], 65, .32).details
    assert "→" not in diagnose_tx(14074000, samples, [True, False], 65, .32).details


@pytest.mark.parametrize("target", [64.999, 65.0])
def test_decline_at_protected_start_does_not_adjust_audio_inside_a_frame(target):
    station = restored_station()
    app, cat = station.app, station.cat
    cat.read_requested_power_watts = lambda *_: target
    station.transport.sent.clear()
    for frame in range(3):
        start = station.now + timedelta(seconds=30 * frame)
        app.handle(heartbeat(), start, ENDPOINT)
        app.handle(status(cat.frequency, transmitting=True), start, ENDPOINT)
        for i, (cat.power, cat.alc, cat.swr) in enumerate(falling_frame()):
            app.handle(None, start + timedelta(seconds=1.6 + i * .5), ENDPOINT)
            assert app.current_tx_audio_attenuation == 62
            assert app.pending_tx_audio_attenuation is None
            assert not station.transport.sent
        app.handle(status(cat.frequency), start + timedelta(seconds=12.5), ENDPOINT)
        assert app.last_tx_measurement[-1] == pytest.approx(41)
        assert app.last_hamlib_requested_power_watts == target
        assert app.pending_tx_audio_attenuation == (61 if frame == 2 else None)
    assert len(station.transport.sent) == 1
    assert station.saved.protective_attenuation == 62
    assert station.saved.validated_attenuation == 38


@pytest.mark.parametrize("before,after", [(64.999, 65.), (65., 64.999), (65., 65.), (64.999, 64.999)])
def test_hamlib_one_milliwatt_truncation_cannot_reopen_an_overloaded_level(before, after):
    s = Station()
    s.cat.read_requested_power_watts = lambda *_: before
    assert s.tx(56, .37) == 39
    s.ack(39)
    s.cat.read_requested_power_watts = lambda *_: after
    for _ in range(5):
        assert s.tx(readings=falling_frame()) is None
        assert s.app.current_tx_audio_attenuation == 39
        assert s.app.last_hamlib_requested_power_watts == after
    assert "surcharge" in s.app.last_tx_diagnosis.message
    assert s.tx(56, .37) == 40


@pytest.mark.parametrize("different", [64.998, 65.001, 60., 66.])
def test_a_different_power_context_still_requires_its_own_three_complete_periods(different):
    s = Station()
    assert s.tx(56, .37) == 39
    s.ack(39)
    s.cat.read_requested_power_watts = lambda *_: different
    assert s.tx(readings=falling_frame()) is None
    assert s.tx(readings=falling_frame()) is None
    assert s.tx(readings=falling_frame()) == 36


def test_rounding_does_not_combine_positive_evidence_for_an_increase():
    s = Station()
    for target in [65., 64.999] * 3:
        s.cat.read_requested_power_watts = lambda *_, value=target: value
        assert s.tx(readings=falling_frame()) is None
    assert s.saved.validated_attenuation == s.reference
