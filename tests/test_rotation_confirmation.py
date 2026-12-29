"""Scheduled QSY boundaries with in-memory CAT and WSJT-X doubles."""
from dataclasses import replace
from datetime import timedelta, timezone

import pytest
from test_ftx1 import ENDPOINT, NOW, _drive_station, heartbeat, status

from wsjtx_autopilot.wsjtx.models import PacketHeader, TxAudioAttenuationStatePacket
from wsjtx_autopilot.wsjtx.protocol import parse_datagram

ORIGIN = 7_074_000
TARGET = 14_074_000
CLOSE = NOW.replace(minute=30)
START = CLOSE - timedelta(seconds=4)
ACK = TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 59)


def changing(source="forced", *, via_cat=True, close=CLOSE):
    app, cat, wire = _drive_station(enabled=False)
    start = close - timedelta(seconds=4)
    app.config = replace(app.config, forced_band_hopping_enabled=True,
                         forced_band_hop_bands=("40m", "20m"), forced_band_hop_interval_minutes=20,
                         rotation_windows={"20m": "08:00-" + close.strftime("%H:%M")},
                         ftx1_auto_apply_band_profiles=True)
    app.ftx1_band_drive.update_profile_attenuation("20m", 59, validated=True)
    if not via_cat:
        cat.set_frequency = None
    app.handle(heartbeat(), start, ENDPOINT)
    app.handle(status(ORIGIN), start, ENDPOINT)
    assert app._request_band_change("20m", TARGET, start, source)
    assert app._pending_dial_frequency.verify_cat == (via_cat and source in ("forced", "adaptive"))
    wire.sent.clear()
    return app, cat, wire


def cancelled(app, cat, wire, *, halt=False):
    assert not app.control.armed and not app._band_transition_pending()
    assert app._band_resume_at is None and app.pending_tx_audio_attenuation is None
    assert not cat.tune_started and not cat.gains
    commands = [parse_datagram(data).header.packet_type for data, _ in wire.sent]
    assert [kind for kind in commands if kind != 22] == ([8] if halt else [])
    assert cat.ptt_stops == int(halt)


@pytest.mark.parametrize("source", ["forced", "adaptive"])
@pytest.mark.parametrize("close", [CLOSE, CLOSE.replace(hour=0, minute=0)])
def test_retry_cannot_cross_utc_window(source, close):
    app, cat, wire = changing(source, close=close)
    app.handle(None, close + timedelta(seconds=1.1), ENDPOINT)
    assert cat.frequency_requests == [TARGET]
    assert app._rotation_error.startswith("UTC")
    cancelled(app, cat, wire)


@pytest.mark.parametrize("source", ["forced", "adaptive", "dx", "hunt", "reply rare MQTT", "reply unconfirmed DXCC MQTT"])
@pytest.mark.parametrize("via_cat", [True, False])
def test_first_matching_status_at_exclusive_end_cannot_apply_profile(source, via_cat):
    app, cat, wire = changing(source, via_cat=via_cat)
    app.handle(status(TARGET), CLOSE.astimezone(timezone(timedelta(hours=3))), ENDPOINT)
    cancelled(app, cat, wire)


@pytest.mark.parametrize("event", ["lost_profile", "learning_excluded", "swr"])
def test_destination_lost_before_retry(event):
    app, cat, wire = changing()
    if event == "lost_profile":
        app.ftx1_band_drive.delete_profile("20m")
    elif event == "learning_excluded":
        app._learning_excluded.add("20m")
    else:
        app._swr_excluded_bands.add("20m")
    app.handle(None, START + timedelta(seconds=1), ENDPOINT)
    cancelled(app, cat, wire)
    if event == "swr":
        assert app._swr_excluded_bands == {"20m"}


@pytest.mark.parametrize("waiting_for_value", [True, False])
def test_audio_confirmation_does_not_finish_after_window_closes(waiting_for_value):
    app, cat, wire = changing()
    if waiting_for_value:
        app.current_tx_audio_attenuation = None
    app.handle(status(TARGET), CLOSE - timedelta(seconds=1), ENDPOINT)
    assert app._band_transition_pending()
    wire.sent.clear()
    app.handle(ACK, CLOSE, ENDPOINT)
    cancelled(app, cat, wire)


@pytest.mark.parametrize("change", ["manual", "mode", "cat", "ptt", "ap1", "tx", "tx_enabled"])
def test_profile_ack_cannot_override_new_station_state(change):
    app, cat, wire = changing()
    app.handle(status(TARGET), START + timedelta(seconds=1), ENDPOINT)
    assert app.pending_tx_audio_attenuation == 59
    wire.sent.clear()
    if change == "manual":
        app.handle(status(ORIGIN), START + timedelta(seconds=1.2), ENDPOINT)
    elif change == "mode":
        app.handle(replace(status(TARGET), mode="FT4"), START + timedelta(seconds=1.2), ENDPOINT)
    elif change == "cat":
        cat.frequency = ORIGIN
    elif change == "ptt":
        cat.read_ptt = lambda: None
    elif change in ("tx", "tx_enabled"):
        packet = replace(status(TARGET, transmitting=change == "tx"), tx_enabled=change == "tx_enabled")
        app.handle(packet, START + timedelta(seconds=1.2), ENDPOINT)
    else:
        app.handle(replace(heartbeat(), revision="stock"), START + timedelta(seconds=1.2), ENDPOINT)
    app.handle(ACK, START + timedelta(seconds=1.6), ENDPOINT)
    cancelled(app, cat, wire, halt=change in ("ptt", "tx", "tx_enabled"))
    if change == "ptt":
        assert app.ptt_unconfirmed


def test_missing_initial_audio_value_has_its_own_timeout():
    app, cat, wire = changing()
    app.config = replace(app.config, rotation_windows={})
    app.current_tx_audio_attenuation = None
    app.handle(status(TARGET), START + timedelta(seconds=4), ENDPOINT)
    app.handle(None, START + timedelta(seconds=6), ENDPOINT)
    assert app.control.armed and app._pending_ftx1_band_change
    app.handle(ACK, START + timedelta(seconds=9.1), ENDPOINT)
    cancelled(app, cat, wire)


def test_late_status_cannot_bypass_timeout_on_ap1_only():
    app, cat, wire = changing(via_cat=False)
    app.config = replace(app.config, rotation_windows={})
    app.handle(status(TARGET), START + timedelta(seconds=5.1), ENDPOINT)
    cancelled(app, cat, wire)


def test_unrelated_dial_cannot_be_overwritten_on_ap1_only():
    app, cat, wire = changing(via_cat=False)
    app.handle(status(21_074_000), START + timedelta(seconds=1), ENDPOINT)
    app.handle(status(TARGET), START + timedelta(seconds=2), ENDPOINT)
    cancelled(app, cat, wire)


@pytest.mark.parametrize("phase", ["dial", "profile"])
def test_disarm_discards_automatic_transition(phase):
    app, cat, wire = changing(via_cat=False)
    if phase == "profile":
        app.handle(status(TARGET), START + timedelta(seconds=1), ENDPOINT)
        assert app.pending_tx_audio_attenuation == 59
    app.control.disarm("operator")
    wire.sent.clear()
    packet = ACK if phase == "profile" else status(TARGET)
    app.handle(packet, START + timedelta(seconds=1.1), ENDPOINT)
    cancelled(app, cat, wire)


def test_open_window_accepts_ack_and_ignores_other_endpoint():
    app, cat, wire = changing()
    app.handle(status(TARGET), START + timedelta(seconds=1), ENDPOINT)
    assert app.pending_tx_audio_attenuation == 59
    app.handle(status(ORIGIN), START + timedelta(seconds=1.1), (ENDPOINT[0], ENDPOINT[1] + 1))
    assert app.status.dial_frequency == TARGET
    app.handle(ACK, START + timedelta(seconds=1.2), ENDPOINT)
    assert app.control.armed and not app._band_transition_pending()
    assert app._band_resume_at and app._forced_band_hop_dwell_band == "20m"
    assert cat.frequency_requests == [TARGET] and not cat.tune_started
