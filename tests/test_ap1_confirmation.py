"""AP1 state confirmations with an in-memory transport and simulated clock."""

from dataclasses import replace
from datetime import timedelta

import pytest
from test_ftx1 import ENDPOINT, NOW, _drive_period, _drive_station, heartbeat, status

from wsjtx_autopilot.wsjtx.models import PacketHeader, TxAudioAttenuationStatePacket


def reply(value, instance="WSJT-X"):
    return TxAudioAttenuationStatePacket(PacketHeader(3, 23, instance), value)


def saving():
    app, _, wire = _drive_station(armed=False)
    app.current_tx_audio_attenuation = None
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(14_074_000), NOW, ENDPOINT)
    wire.sent.clear()
    assert app.save_ftx1_current_band_profile()
    assert not app._profiles_editable()
    assert len(wire.sent) == 1
    return app, wire


@pytest.mark.parametrize("event", ["band", "dial", "mode", "instance", "tx", "scheduled", "ap1", "timeout"])
def test_profile_query_cannot_write_after_context_loss(event):
    app, _ = saving()
    rx = status(14_074_000)
    first = {
        "band": status(7_074_000), "dial": status(14_090_000), "mode": replace(rx, mode="FT4"),
        "instance": replace(rx, header=replace(rx.header, instance_id="other")),
        "tx": replace(rx, transmitting=True), "scheduled": replace(rx, tx_enabled=True),
        "ap1": replace(heartbeat(), revision="plain"),
    }.get(event)
    app.handle(first, NOW + timedelta(seconds=3 if event == "timeout" else 1), ENDPOINT)
    at = NOW + timedelta(seconds=3.1 if event == "timeout" else 1.1)
    app.handle(rx, at, ENDPOINT)
    assert app._profiles_editable()
    app.handle(reply(96), at + timedelta(milliseconds=100), ENDPOINT)
    assert "20m" not in app.ftx1_band_drive.profiles
    assert app.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42


def test_late_save_reply_without_intervening_tick_updates_display_only():
    app, _ = saving()
    app.handle(reply(90), NOW + timedelta(seconds=2.1), ENDPOINT)
    assert app.current_tx_audio_attenuation == 90
    assert "20m" not in app.ftx1_band_drive.profiles
    assert app._profiles_editable()


def test_save_cannot_extend_the_original_deadline_or_send_twice():
    app, wire = saving()
    assert not app.save_ftx1_current_band_profile()
    assert len(wire.sent) == 1
    app.handle(reply(78), NOW + timedelta(seconds=1.9), ENDPOINT)
    assert app.ftx1_band_drive.profiles["20m"].tx_audio_attenuation == 78
    assert app._profiles_editable()


INVALID = [(reply(45, "other"), ENDPOINT), (reply(45), ("127.0.0.1", 42)),
           (reply(45), None), (reply(451), ENDPOINT), (reply(65535), ENDPOINT)]


@pytest.mark.parametrize("packet,source", INVALID)
def test_foreign_or_invalid_save_reply_does_not_consume_the_request(packet, source):
    app, _ = saving()
    app.handle(packet, NOW + timedelta(milliseconds=100), source)
    assert app.current_tx_audio_attenuation is None
    assert "20m" not in app.ftx1_band_drive.profiles
    assert not app._profiles_editable()
    app.handle(reply(118), NOW + timedelta(milliseconds=200), ENDPOINT)
    assert app.ftx1_band_drive.profiles["20m"].tx_audio_attenuation == 118


def correction():
    app, cat, _ = _drive_station()
    _drive_period(app, cat, [(20, .6)] * 3)
    assert app.pending_tx_audio_attenuation == 45
    return app


@pytest.mark.parametrize("packet,source", INVALID)
def test_ordinary_alc_correction_needs_valid_confirmation_from_original_session(packet, source):
    app = correction()
    app.handle(packet, NOW + timedelta(seconds=4), source)
    assert app.current_tx_audio_attenuation == 42
    assert app.pending_tx_audio_attenuation == 45
    assert app.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42
    app.handle(reply(45), NOW + timedelta(seconds=4.2), ENDPOINT)
    assert app.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 45


@pytest.mark.parametrize("event", ["late", "dial", "mode", "tx"])
def test_ordinary_alc_correction_is_not_persisted_after_context_loss(event):
    app = correction()
    rx = status(7_074_000)
    if event != "late":
        first = {"dial": status(7_090_000), "mode": replace(rx, mode="FT4"),
                 "tx": replace(rx, transmitting=True)}[event]
        app.handle(first, NOW + timedelta(seconds=4), ENDPOINT)
        app.handle(rx, NOW + timedelta(seconds=4.2), ENDPOINT)
    app.handle(reply(45), NOW + timedelta(seconds=6 if event == "late" else 4.5), ENDPOINT)
    assert app.pending_tx_audio_attenuation is None
    assert app.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42
