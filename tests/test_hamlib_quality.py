"""Synthetic replies and in-memory drive periods only."""

from datetime import timedelta

import pytest
from test_ftx1 import NOW, _drive_period, _drive_station

from wsjtx_autopilot.hamlib import HamlibFtx1Controller


def fake_controller(replies):
    cat = HamlibFtx1Controller("offline", 38400, .25)
    cat._identified = True
    commands = []

    def answer(command):
        commands.append(command)
        return replies[command]

    cat._command = answer
    return cat, commands


@pytest.mark.parametrize("reply", ["inf", "-inf", "NaN", "1e450", "0", "-1", ".3", "14_074_000", "1e99"])
def test_bad_dial_never_identifies_or_confirms_a_radio(reply):
    cat, commands = fake_controller({"f": reply, "\\get_info": "generic"})
    assert cat.read_frequency() is None
    cat._identified = False
    assert not cat.identify()
    assert commands == ["f", "f"]


@pytest.mark.parametrize("reply", ["14074000", "14074000.000000", "14074000.4", "1.4074e7"])
def test_finite_dial_keeps_hertz_rounding(reply):
    cat, _ = fake_controller({"f": reply})
    assert cat.read_frequency() == 14_074_000


@pytest.mark.parametrize("reply", ["nan", "inf", "-1", "1.001", "0.5_0", "RPRT 0"])
def test_invalid_fraction_never_reaches_conversion(reply):
    cat, commands = fake_controller({"l RFPOWER": reply})
    assert cat.read_requested_power_watts(7_074_000) is None
    assert commands == ["l RFPOWER"]
    assert cat.last_power_request_invalid


@pytest.mark.parametrize("reply", ["NaN", "inf", "-100", "1e350", "6_5000", "50000W", "1e90"])
def test_bad_watt_conversion_expires_after_one_request(reply):
    replies = {"l RFPOWER": "0.50", "2 0.500000 7074000 USB": reply}
    cat, _ = fake_controller(replies)
    assert cat.read_requested_power_watts(7_074_000, "FT8") is None
    assert cat.last_power_request_invalid
    replies["2 0.500000 7074000 USB"] = "50000.0"
    assert cat.read_requested_power_watts(7_074_000, "FT8") == 50.0
    assert not cat.last_power_request_invalid


@pytest.mark.parametrize("source", ["fraction", "watts"])
def test_malformed_target_cannot_enable_low_alc_fallback(source):
    replies = {"l RFPOWER": "0.5" if source == "watts" else "NaN", "2 0.500000 7074000 USB": "bad"}
    parser, _ = fake_controller(replies)
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True

    def requested(*args):
        result = parser.read_requested_power_watts(*args)
        cat.last_power_request_invalid = parser.last_power_request_invalid
        return result

    cat.read_requested_power_watts = requested
    for i in range(3):
        _drive_period(app, cat, [(18, .1)] * 8, start=NOW + timedelta(seconds=i * 30))
    assert app.pending_tx_audio_attenuation is None
    assert app._alc_low_run == (None, 0)
    assert app.last_tx_diagnosis.warning
    _drive_period(app, cat, [(40, 1.)] * 8, start=NOW + timedelta(seconds=90))
    assert app.pending_tx_audio_attenuation == 54


@pytest.mark.parametrize("gap", [
    (None, .1), (float("nan"), .1), (-1, .1), (float("inf"), .1),
    (0, 0), (.5, .15), (36, None), (36, float("nan")), (36, -.1),
])
def test_one_gap_prevents_increase_or_learning_but_not_protection(gap):
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    for i in range(3):
        frame = [(36, .2)] * 8
        if i == 2:
            frame[3] = gap
        _drive_period(app, cat, frame, start=NOW + timedelta(seconds=30 * i))
    assert app.pending_tx_audio_attenuation is None
    assert app._alc_low_run == (None, 0)
    assert app.last_tx_diagnosis.warning
    _drive_period(app, cat, [(47, .24)] * 5 + [gap, (47, .24)], start=NOW + timedelta(seconds=90))
    assert app.ftx1_band_drive.profiles["40m"].validated_attenuation is None
    _drive_period(app, cat, [(40, 1.)] * 5 + [gap, (40, 1.)], start=NOW + timedelta(seconds=120))
    assert app.pending_tx_audio_attenuation == 54


def test_a_single_end_zero_can_still_release_ptt():
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    for i in range(3):
        _drive_period(app, cat, [(36, .2)] * 6 + [(0, 0)], start=NOW + timedelta(seconds=30 * i))
    assert app.pending_tx_audio_attenuation == 39
