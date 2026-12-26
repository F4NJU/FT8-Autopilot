"""FTX-1 first visit, with simulated CAT, meters and an in-memory AP1 transport."""
from dataclasses import replace
from datetime import timedelta

import pytest
from test_ftx1 import ENDPOINT, NOW, FakeHamlibCat, FakeTransport, heartbeat, status

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.ftx1 import FTX1BandDriveController
from wsjtx_autopilot.runtime import AutopilotRuntime
from wsjtx_autopilot.wsjtx.models import PacketHeader, TxAudioAttenuationStatePacket

TEN = 28_074_000
FIFTEEN = 21_074_000
FORTY = 7_074_000


class Rig(FakeHamlibCat):
    ptt = False

    def identify(self):
        return True

    def read_ptt(self):
        return self.ptt

    def swr_protection_capability(self):
        return "numeric"


def ack(value, instance="WSJT-X"):
    return TxAudioAttenuationStatePacket(PacketHeader(3, 23, instance), value)


def station(*, start=False, current=57, profiles=True, rotation=True):
    rig = Rig()
    rig.frequency = TEN if start else FIFTEEN
    wire = FakeTransport()
    saved = []
    drive = FTX1BandDriveController(rig, {
        "15m": {"tx_audio_attenuation": 57, "validated_attenuation": 57},
        "40m": {"tx_audio_attenuation": 48, "validated_attenuation": 48},
    } if profiles else {}, changed=saved.append)
    app = AutopilotRuntime(
        AppConfig(ftx1_auto_apply_band_profiles=True, ftx1_cat2_enabled=True,
                  forced_band_hopping_enabled=rotation, forced_band_hop_bands=("15m", "10m", "40m"),
                  forced_band_hop_interval_minutes=20, forced_band_hop_settle_seconds=5,
                  adaptive_operation_enabled=False),
        control=WsjtxUdpControl(wire, 15, armed=not start), ftx1_band_drive=drive,
    )
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(rig.frequency), NOW, ENDPOINT)
    app.handle(ack(current), NOW, ENDPOINT)
    wire.sent.clear()
    if start:
        assert app.arm_control()
        at = NOW
    else:
        at = NOW + timedelta(minutes=20)
        app.handle(heartbeat(), at, ENDPOINT)
        app.handle(None, at, ENDPOINT)
        assert rig.frequency == TEN
        app.handle(status(TEN), at, ENDPOINT)
    return app, rig, wire, saved, at


def transmit(app, rig, at, watts=46, alc=0.25, swr=1.2, ptt=True):
    rig.power, rig.alc, rig.swr, rig.ptt = watts, alc, swr, ptt
    app.handle(heartbeat(), at, ENDPOINT)
    app.handle(status(TEN, transmitting=True), at, ENDPOINT)
    for ms in (1600, 2200, 2800, 3500):
        app.handle(None, at + timedelta(milliseconds=ms))
    rig.ptt = False
    app.handle(status(TEN), at + timedelta(seconds=4), ENDPOINT)


def test_learn_after_15_to_10_rotation():
    app, rig, wire, saved, at = station()
    assert app.control.profile_pending and app.pending_tx_audio_attenuation == 63
    assert not saved and "10m" not in app.ftx1_band_drive.profiles
    app.handle(ack(63, "other"), at, ENDPOINT)
    app.handle(ack(63), at, ("127.0.0.1", 48525))
    app.handle(ack(57), at, ENDPOINT)
    assert app.control.profile_pending
    app.handle(ack(63), at, ENDPOINT)
    assert not app.control.profile_pending and not app._band_transition_pending()
    assert not saved and not rig.gains and not rig.tune_start_count
    assert not {4, 24, 26} & {int.from_bytes(data[8:12], "big") for data, _ in wire.sent}
    transmit(app, rig, at + timedelta(seconds=10))
    assert saved[-1]["10m"] == {"tx_audio_attenuation": 63, "validated_attenuation": 63}
    assert saved[-1]["15m"]["tx_audio_attenuation"] == 57
    assert app._drive_trial is None and app.control.armed


@pytest.mark.parametrize("current,profiles,expected", [(80, True, 80), (20, False, 70), (40, True, 63)])
def test_arm_on_unknown_band_requires_ack(current, profiles, expected):
    app, rig, _, saved, at = station(start=True, current=current, profiles=profiles)
    assert app.pending_tx_audio_attenuation == expected
    app.handle(ack(expected), at, ENDPOINT)
    assert not app.control.profile_pending and not saved
    transmit(app, rig, at + timedelta(seconds=5))
    assert saved[-1]["10m"]["validated_attenuation"] == expected


def test_protective_reduction_not_saved_before_a_good_tx():
    app, rig, _, saved, at = station()
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), alc=0.62)
    correction = app.pending_tx_audio_attenuation
    assert correction > 63
    app.handle(ack(correction), at + timedelta(seconds=15), ENDPOINT)
    assert not saved
    transmit(app, rig, at + timedelta(seconds=40))
    assert saved[-1]["10m"]["validated_attenuation"] == correction


def test_low_power_increases_only_after_three_periods():
    app, rig, _, saved, at = station()
    app.handle(ack(63), at, ENDPOINT)
    for i in range(3):
        transmit(app, rig, at + timedelta(seconds=10 + i * 30), watts=40, alc=0.16)
        assert app.pending_tx_audio_attenuation == (62 if i == 2 else None)
    assert not saved
    app.handle(ack(62), at + timedelta(seconds=75), ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=100))
    assert saved[-1]["10m"]["validated_attenuation"] == 62


@pytest.mark.parametrize("invalid", [{"ptt": False}, {"watts": None}, {"alc": None}, {"swr": None}])
def test_bad_meters_skip_to_next_eligible_band_only_after_rx(invalid):
    app, rig, _, saved, at = station()
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), **invalid)
    assert not saved and app.control.profile_pending and rig.frequency == TEN
    app.handle(None, at + timedelta(seconds=17))
    assert rig.frequency == FORTY and app.control.armed and "10m" not in app._forced_band_hop_bands()
    app.handle(status(FORTY), at + timedelta(seconds=18), ENDPOINT)
    assert app.pending_tx_audio_attenuation == 48
    app.handle(ack(48), at + timedelta(seconds=19), ENDPOINT)
    assert not app._band_transition_pending() and not saved


@pytest.mark.parametrize("fault", ["wrong_dial", "timeout", "early_tx", "lost_ap1", "ptt"])
def test_failed_initial_confirmation_never_enables_tx(fault):
    app, rig, _, saved, at = station()
    if fault == "ptt":
        rig.ptt = True
    if fault == "wrong_dial":
        rig.frequency = FIFTEEN
    pkt = {"timeout": None, "early_tx": status(TEN, transmitting=True),
           "lost_ap1": replace(heartbeat(), revision="stock")}.get(fault, ack(63))
    app.handle(pkt, at + timedelta(seconds=3 if fault == "timeout" else 1), ENDPOINT)
    assert not app.control.armed and not saved and not app._drive_trial


def test_zero_power_disarms_no_profile_or_qsy():
    app, rig, _, saved, at = station()
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), watts=0)
    assert not app.control.armed and not saved and rig.frequency == TEN


def test_no_rotation_or_no_eligible_target_disarms():
    app, rig, _, saved, at = station(start=True, rotation=False)
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), swr=None)
    assert not app.control.armed and not saved and rig.frequency == TEN


def test_bad_meter_skips_excluded_destination_and_rearm_clears_only_learning():
    app, rig, _, saved, at = station()
    app._swr_excluded_bands.add("40m")
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), alc=None)
    app.handle(None, at + timedelta(seconds=17))
    assert rig.frequency == FIFTEEN and not saved
    assert app.adaptive_snapshot()["ftx1"]["learning_excluded"] == ("10m",)
    app._disarm_control("operator", "test")
    assert app._swr_excluded_bands == {"40m"} and not app._learning_excluded


def test_no_eligible_target_never_keys_or_loops():
    app, rig, _, saved, at = station()
    app._swr_excluded_bands.update(("40m", "15m"))
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), swr=None)
    app.handle(None, at + timedelta(seconds=17))
    assert not app.control.armed and not saved and rig.frequency == TEN
    assert app.adaptive_snapshot()["ftx1"]["learning_failed"]


def test_lost_correction_disarms_no_profile():
    app, rig, _, saved, at = station()
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), alc=0.6)
    app.handle(None, at + timedelta(seconds=17))
    assert not app.control.armed and not saved and not app.pending_tx_audio_attenuation


def test_swr_trip_takes_precedence_over_learning(monkeypatch):
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", False)
    app, rig, _, saved, at = station()
    app.handle(ack(63), at, ENDPOINT)
    transmit(app, rig, at + timedelta(seconds=10), swr=4.0)
    assert app._hamlib_swr_fault_latched and not app.control.armed
    assert not saved and not app._drive_trial and rig.frequency == TEN


def test_windowed_rotation_and_diagnostics():
    app, rig, _, saved, at = station()
    app.config = replace(app.config, rotation_windows={"10m": "00:00-23:59"})
    assert app._window_profile_ready("10m")
    assert app.adaptive_snapshot()["ftx1"]["learning_band"] == "10m"
    app.handle(ack(63), at, ENDPOINT)
    app._disarm_control("operator", "test")
    assert not app._drive_trial and not saved


def test_legacy_or_disabled_learning_does_not_open_window():
    app, _, _, _, at = station()
    app.handle(ack(63), at, ENDPOINT)
    app.config = replace(app.config, rotation_windows={"10m": "00:00-23:59"}, ftx1_alc_control_enabled=False)
    assert not app._window_profile_ready("10m")
