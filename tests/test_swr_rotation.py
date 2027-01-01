"""Replay a failed match and a fallback QSY using only the in-memory radio."""
from dataclasses import replace
from datetime import timedelta

import pytest
from test_ftx1 import ENDPOINT, NOW, FakeFtx1TuneCat, FakeTuneCat, _recovery_runtime, status

from wsjtx_autopilot.wsjtx.models import PacketHeader, TxAudioAttenuationStatePacket


def recovery(monkeypatch, *, scheduled=False, windows=None, allowed=("20m", "15m", "40m")):
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat([5., 5., 0.], [2.7, 2.6, 2.6])
    cat.read_ptt = lambda: False
    cat.frequency = 14_074_000
    cat.requests = []

    def set_frequency(hz):
        cat.requests.append(hz)
        cat.frequency = hz
        return True

    cat.set_frequency = set_frequency
    cat.read_frequency = lambda: cat.frequency
    app = _recovery_runtime(cat, bands=allowed)
    if scheduled:
        app.config = replace(app.config, forced_band_hopping_enabled=True,
                             forced_band_hop_bands=("20m", "40m", "15m"),
                             forced_band_hop_interval_minutes=20, rotation_windows=windows or {},
                             ftx1_auto_apply_band_profiles=True)
        for band in ("20m", "40m", "15m"):
            app.ftx1_band_drive.update_profile_attenuation(band, 59, validated=True)
    return app, cat


def failed_match(app):
    app.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (1.3, 1.9, 2.5, 2.8, 3.4, 4.0):
        app.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)


def test_tuner_needs_scheduler_off_before_start_and_times_out(monkeypatch):
    app, cat = recovery(monkeypatch)
    app.handle(replace(status(14_074_000), tx_enabled=True), NOW + timedelta(seconds=1), ENDPOINT)
    assert not cat.tune_started
    app.handle(None, NOW + timedelta(seconds=5), ENDPOINT)
    assert not app.control.armed and not cat.tune_started and not cat.requests
    assert not app._swr_excluded_bands


@pytest.mark.parametrize("windows,allowed,target", [
    ({}, ("20m", "15m", "40m"), 7_074_000),
    ({"15m": "06:00-12:00"}, ("20m", "15m", "40m"), 7_074_000),
    ({"40m": "20:00-06:00"}, ("20m", "15m", "40m"), 21_074_000),
    ({"40m": "12:00-23:00"}, ("20m", "15m"), 21_074_000),
    ({"40m": "00:00-12:00", "15m": "20:00-06:00"}, ("20m", "15m", "40m"), None),
    ({}, ("20m", "10m"), None),
])
def test_swr_fallback_honours_both_lists_and_utc(monkeypatch, windows, allowed, target):
    app, cat = recovery(monkeypatch, scheduled=True, windows=windows, allowed=allowed)
    failed_match(app)
    assert app._swr_excluded_bands == {"20m"} and cat.tune_start_count == 1
    assert cat.requests == ([] if target is None else [target])
    assert app.control.armed == (target is not None)
    if target is None:
        assert app.antenna_safety_level == "fault" and not app._pending_dial_frequency


@pytest.mark.parametrize("problem", ["cat_drift", "cat_invalid", "ptt", "ptt_unknown", "mode", "tx_enabled", "late", "excluded"])
def test_unconfirmed_swr_destination_never_resumes(monkeypatch, problem):
    app, cat = recovery(monkeypatch)
    failed_match(app)
    assert cat.requests == [21_074_000]
    packet = status(21_074_000)
    at = NOW + timedelta(seconds=4.3)
    if problem == "cat_drift":
        cat.frequency = 14_074_000
    if problem == "cat_invalid":
        cat.frequency = float("nan")
    if problem.startswith("ptt"):
        cat.read_ptt = lambda: True if problem == "ptt" else None
    if problem == "mode":
        packet = replace(packet, mode="FT4")
    if problem == "tx_enabled":
        packet = replace(packet, tx_enabled=True)
    if problem == "late":
        at = app._pending_dial_frequency.deadline + timedelta(milliseconds=1)
    if problem == "excluded":
        app._swr_excluded_bands.add("15m")
    app.handle(packet, at, ENDPOINT)
    assert not app.control.armed and app._hamlib_swr_fault_latched
    assert app.antenna_safety_level == "fault"
    assert not app._pending_dial_frequency and not app._swr_recovery
    assert "20m" in app._swr_excluded_bands
    assert cat.tune_start_count == 1 and cat.requests == [21_074_000]


def test_valid_swr_destination_still_resumes_without_retuning(monkeypatch):
    app, cat = recovery(monkeypatch)
    failed_match(app)
    app.handle(status(14_074_000), NOW + timedelta(seconds=4.1), ENDPOINT)
    assert app._pending_dial_frequency and app._swr_recovery
    app.handle(status(21_074_000), NOW + timedelta(seconds=4.3), ENDPOINT)
    assert app.control.armed and not app._swr_recovery and not app._hamlib_swr_fault_latched
    assert app._swr_excluded_bands == {"20m"}
    assert cat.tune_start_count == 1 and cat.requests == [21_074_000]


def test_window_closing_during_swr_qsy_disarms_without_retuning(monkeypatch):
    app, cat = recovery(monkeypatch, scheduled=True, windows={"40m": "12:00-12:01"})
    app._swr_excluded_bands.add("10m")
    failed_match(app)
    assert cat.requests == [7_074_000]
    deadline = NOW + timedelta(minutes=1)
    app._pending_dial_frequency.deadline = deadline + timedelta(seconds=1)
    app.handle(status(7_074_000), deadline, ENDPOINT)
    assert not app.control.armed and app._hamlib_swr_fault_latched
    assert cat.tune_start_count == 1 and cat.requests == [7_074_000]
    assert app._swr_excluded_bands == {"20m", "10m"}


@pytest.mark.parametrize("ack", [True, False])
def test_swr_band_change_requires_fresh_destination_profile(monkeypatch, ack):
    app, cat = recovery(monkeypatch, scheduled=True)
    app.current_tx_audio_attenuation = 45
    failed_match(app)
    assert not app.pending_tx_audio_attenuation
    app.handle(status(7_074_000), NOW + timedelta(seconds=4.3), ENDPOINT)
    assert app.control.armed and app.control.profile_pending
    assert app.pending_tx_audio_attenuation == 59
    if ack:
        packet = TxAudioAttenuationStatePacket(PacketHeader(3, 23, "WSJT-X"), 59)
        app.handle(packet, NOW + timedelta(seconds=4.6), ENDPOINT)
        assert app.control.armed and not app.control.profile_pending
        assert app.current_tx_audio_attenuation == 59
    else:
        app.handle(None, NOW + timedelta(seconds=6.5), ENDPOINT)
        assert not app.control.armed and app.profile_arm_error
    assert app._swr_excluded_bands == {"20m"} and cat.tune_start_count == 1


def test_swr_fallback_skips_unavailable_profile(monkeypatch):
    app, cat = recovery(monkeypatch, scheduled=True)
    app.ftx1_band_drive.delete_profile("40m")
    failed_match(app)
    assert cat.requests == [21_074_000]


def test_confirmed_failure_continues_after_origin_instead_of_restarting_rotation(monkeypatch):
    app, cat = recovery(monkeypatch, scheduled=True)
    app.config = replace(app.config, forced_band_hop_bands=("15m", "20m", "40m"))
    failed_match(app)
    assert app._swr_excluded_bands == {"20m"} and cat.requests == [7_074_000]
    assert app.control.armed and cat.tune_start_count == 1


def test_swr_fallback_timeout_keeps_exclusion_and_does_not_retry(monkeypatch):
    app, cat = recovery(monkeypatch)
    failed_match(app)
    deadline = app._pending_dial_frequency.deadline
    app.handle(None, deadline + timedelta(milliseconds=1), ENDPOINT)
    app.handle(status(21_074_000), deadline + timedelta(milliseconds=200), ENDPOINT)
    assert not app.control.armed and app._hamlib_swr_fault_latched
    assert app._swr_excluded_bands == {"20m"} and not app._pending_dial_frequency
    assert cat.requests == [21_074_000] and cat.tune_start_count == 1


@pytest.mark.parametrize("ptt", [True, None])
def test_fallback_refused_if_ptt_not_off_before_qsy(monkeypatch, ptt):
    app, cat = recovery(monkeypatch)
    cat.read_ptt = lambda: ptt
    failed_match(app)
    assert not app.control.armed and not cat.requests
    assert app._swr_excluded_bands == {"20m"}


def test_wait_rx_can_continue_when_scheduler_stops_in_time(monkeypatch):
    app, cat = recovery(monkeypatch)
    app.handle(replace(status(14_074_000), tx_enabled=True), NOW + timedelta(seconds=1), ENDPOINT)
    assert not cat.tune_started
    app.handle(status(14_074_000), NOW + timedelta(seconds=2), ENDPOINT)
    assert cat.tune_start_count == 1 and not cat.requests


def short_ten_metre_tune(monkeypatch, ratio=5.0, *, order=("40m", "20m", "15m", "10m"), excluded=()):
    # 2027-01-01. AC still indicated tuning on the first zero-watt sample.
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeFtx1TuneCat([6.5, 0.0], [ratio, 1.0], [3, 3, 1])
    cat.frequency = 28_074_000
    cat.requests = []

    def set_frequency(hz):
        cat.requests.append(hz)
        cat.frequency = hz
        return True

    cat.set_frequency = set_frequency
    cat.read_frequency = lambda: cat.frequency
    app = _recovery_runtime(cat, bands=("20m", "10m", "40m", "15m"), dial=cat.frequency)
    app.config = replace(app.config, forced_band_hopping_enabled=bool(order), forced_band_hop_bands=order,
                         forced_band_hop_interval_minutes=20, ftx1_auto_apply_band_profiles=True)
    for band in app.config.allowed_auto_hop_bands:
        app.ftx1_band_drive.update_profile_attenuation(band, 59, validated=True)
    app._swr_excluded_bands.update(excluded)
    app.current_tx_audio_attenuation = 45
    app.handle(status(28_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for ms in (430, 670, 940, 1180, 1430, 1680, 1930):
        app.handle(None, NOW + timedelta(seconds=1, milliseconds=ms), ENDPOINT)
        assert not cat.requests and "10m" not in app._swr_excluded_bands
    return app, cat


@pytest.mark.parametrize("order,excluded,ratio,target", [
    (("40m", "20m", "15m", "10m"), (), 5.0, 7_074_000),
    (("20m", "10m", "15m", "40m"), (), 2.0, 21_074_000),
    (("20m", "10m", "15m", "40m"), ("15m",), 5.0, 7_074_000),
    ((), (), 5.0, 7_074_000),
])
def test_short_high_swr_skips_band_in_order_without_retune(monkeypatch, order, excluded, ratio, target):
    app, cat = short_ten_metre_tune(monkeypatch, ratio, order=order, excluded=excluded)
    app.handle(None, NOW + timedelta(seconds=3.18), ENDPOINT)
    assert app.control.armed and app._hamlib_swr_fault_latched
    assert app._swr_excluded_bands == {"10m", *excluded}
    assert cat.requests == [target] and cat.tuner_enabled
    assert any("exclusion préventive" in event for event in app.antenna_safety_events)
    app.handle(status(target), NOW + timedelta(seconds=3.5), ENDPOINT)
    assert app.control.profile_pending and app.pending_tx_audio_attenuation == 59
    packet = TxAudioAttenuationStatePacket(PacketHeader(3, 23, "WSJT-X"), 59)
    app.handle(packet, NOW + timedelta(seconds=3.8), ENDPOINT)
    assert app.control.armed and not app.control.profile_pending and not app._hamlib_swr_fault_latched
    assert app._swr_excluded_bands == {"10m", *excluded}
    assert app._band_resume_at >= NOW + timedelta(seconds=18.5)
    assert cat.requests == [target] and cat.tune_start_count == 1


@pytest.mark.parametrize("reason", ["low", "power", "tx_enabled", "ptt_unknown", "ptt_on"])
def test_short_sweep_cannot_move_without_confirmed_end_and_high_swr(monkeypatch, reason):
    app, cat = short_ten_metre_tune(monkeypatch, 1.99 if reason == "low" else 5.0)
    if reason == "power":
        cat.read_rf_power_fraction = lambda: None
    if reason.startswith("ptt"):
        cat.read_ptt = lambda: True if reason == "ptt_on" else None
    packet = replace(status(28_074_000), tx_enabled=True) if reason == "tx_enabled" else None
    app.handle(packet, NOW + timedelta(seconds=3.18), ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=16.5), ENDPOINT)
    assert not app.control.armed and app._hamlib_swr_fault_latched
    assert not app._swr_excluded_bands and not cat.requests and cat.tune_start_count == 1


@pytest.mark.parametrize("problem", ["dial", "ptt", "utc"])
def test_swr_fallback_rechecks_destination_at_profile_ack(monkeypatch, problem):
    app, cat = short_ten_metre_tune(monkeypatch)
    app.handle(None, NOW + timedelta(seconds=3.18), ENDPOINT)
    app.handle(status(7_074_000), NOW + timedelta(seconds=3.5), ENDPOINT)
    assert app.control.profile_pending
    if problem == "dial":
        cat.frequency = 28_074_000
    if problem == "ptt":
        cat.read_ptt = lambda: None
    if problem == "utc":
        app.config = replace(app.config, rotation_windows={"40m": "20:00-06:00"})
    packet = TxAudioAttenuationStatePacket(PacketHeader(3, 23, "WSJT-X"), 59)
    app.handle(packet, NOW + timedelta(seconds=3.8), ENDPOINT)
    assert not app.control.armed and app._swr_excluded_bands == {"10m"}
    assert cat.tune_start_count == 1 and cat.requests == [7_074_000]
