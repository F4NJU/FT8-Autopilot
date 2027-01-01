"""Replay the 20 m SWR trip with in-memory CAT, WSJT-X and power readings."""

from datetime import timedelta

import pytest
from test_alc_recovery import low_frame, restored_station
from test_ftx1 import ENDPOINT, heartbeat, status

from wsjtx_autopilot.wsjtx.models import PacketHeader, TxAudioAttenuationStatePacket
from wsjtx_autopilot.wsjtx.protocol import serialize_query_tx_audio_attenuation


def tune(s, *, final=(1.0, 1.0)):
    rt, cat = s.app, s.cat
    before = cat.tune_start_count
    cat.rf_power_fraction = 0.5
    cat.tuner_reports_active_state = True
    cat.read_tuner_state = lambda: 3 if cat.power else 1
    rt.handle(heartbeat(), s.now, ENDPOINT)
    rt.handle(status(cat.frequency, transmitting=True), s.now, ENDPOINT)
    cat.power, cat.swr = 29.0, 3.12
    rt.handle(None, s.now + timedelta(seconds=1.6), ENDPOINT)
    cat.read_ptt = lambda: False
    rt.handle(None, s.now + timedelta(seconds=2.1), ENDPOINT)
    assert rt._swr_recovery and rt._alc_recovery is None and rt._hamlib_swr_fault_latched
    s.transport.sent.clear()
    rt.handle(status(cat.frequency), s.now + timedelta(seconds=2.2), ENDPOINT)
    for i, swr in enumerate([5.0] * 22 + list(final) + [1.0] * 4):
        cat.power, cat.swr = (6.5 if i < 24 else 0.0), swr
        s.end = s.now + timedelta(seconds=2.5 + 0.25 * i)
        rt.handle(None, s.end, ENDPOINT)
    s.now += timedelta(seconds=30)
    assert cat.tune_start_count == before + 1
    assert rt._alc_recovery is None


def test_successful_match_rereads_ap1_and_restarts_observations():
    s = restored_station()
    rt = s.app
    s.cat.rf_power_fraction = 0.5
    assert s.tx(readings=low_frame(31)) is None
    assert rt._alc_low_run[1] == 1
    tune(s)
    assert rt.control.armed and rt.control.profile_pending and rt.pending_tx_audio_attenuation == 62
    assert rt._alc_low_run == (None, 0)
    assert [data for data, _ in s.transport.sent] == [serialize_query_tx_audio_attenuation(3, "WSJT-X")]
    s.ack(62)
    assert rt._alc_recovery.confirmed and rt._alc_recovery.restored
    assert rt.control.armed and not rt.control.profile_pending and rt._band_resume_at > s.end
    assert not rt.adaptive_snapshot()["ftx1"]["increase_blocked"]
    assert len(s.transport.sent) == 1
    s.cat.read_ptt = lambda: True
    assert s.tx(readings=low_frame(30.7)) is None
    assert s.tx(readings=low_frame(30.0)) == 60
    assert s.saved.validated_attenuation == 38 and s.saved.protective_attenuation == 62


def test_fifty_watt_replay_uses_slow_path_when_second_frame_dips_below_thirty():
    # 20 m, 2027-01-01. Group readings by level, keeping the final PTT zero.
    frames = (
        [(32, 3), (31.33, 7), (30.67, 9), (30, 3), (0, 1)],
        [(31.33, 2), (30.67, 7), (30, 9), (29.33, 4), (0, 1)],
        [(30.67, 4), (30, 7), (29.33, 10), (28.67, 2)],
    )
    s = restored_station()
    tune(s)
    s.ack(62)
    s.cat.read_ptt = lambda: True
    for frame, peak, expected in zip(frames, (0.234375, 0.234375, 0.25), (None, None, 61), strict=True):
        readings = [(w, peak, 1.0) for w, count in frame for _ in range(count)]
        assert s.tx(readings=readings) == expected
        assert not s.app.adaptive_snapshot()["ftx1"]["increase_blocked"]
    s.ack(61)
    assert s.app.current_tx_audio_attenuation == 61 and s.saved.validated_attenuation == 38
    # A subsequent match must not force 62 or grant a second fast correction.
    tune(s)
    assert s.app.pending_tx_audio_attenuation == 61
    s.ack(61)
    assert s.app._alc_recovery.confirmed and not s.app._alc_recovery.restored


@pytest.mark.parametrize("problem", [
    "no_ack", "late", "different_att", "other_endpoint", "other_instance", "cat", "ptt", "ptt_unknown",
    "wsjtx_tx", "wsjtx_dial", "profile_changed", "ap1_off", "query_failed",
])
def test_post_tune_confirmation_cannot_be_bypassed(problem):
    s = restored_station()
    rt = s.app
    if problem == "query_failed":
        rt.control.query_tx_audio_attenuation = lambda instance: False
    tune(s)
    stops = s.cat.ptt_stops
    if problem == "cat":
        s.cat.frequency += 1000
    if problem.startswith("ptt"):
        s.cat.read_ptt = lambda: True if problem == "ptt" else None
    if problem == "profile_changed":
        s.drive.delete_profile("20m")
    if problem == "ap1_off":
        rt.ap1_controls_available = False
    if problem.startswith("wsjtx"):
        packet = status(14_074_000, transmitting=True) if problem == "wsjtx_tx" else status(14_075_000)
        rt.handle(packet, s.end + timedelta(milliseconds=50), ENDPOINT)
    if problem == "other_instance":
        packet = TxAudioAttenuationStatePacket(PacketHeader(3, 23, "other"), 62)
        rt.handle(packet, s.end + timedelta(milliseconds=100), ENDPOINT)
    elif problem == "other_endpoint":
        s.ack(62, endpoint=("127.0.0.1", 9900))
    elif problem != "no_ack":
        s.ack(70 if problem == "different_att" else 62, delay=3 if problem == "late" else 0.1)
    rt.handle(None, s.end + timedelta(seconds=4), ENDPOINT)
    assert not rt.control.armed and rt._alc_recovery is None
    assert rt.pending_tx_audio_attenuation is None and not rt.control.profile_pending
    if problem.startswith("ptt"):
        assert s.cat.ptt_stops == stops + 1 and rt.ptt_unconfirmed
        assert any(int.from_bytes(data[8:12], "big") == 8 for data, _ in s.transport.sent)
        assert not rt.arm_control()
    assert all(int.from_bytes(data[8:12], "big") != 21 for data, _ in s.transport.sent)


def test_failed_match_cannot_restart_protected_drive():
    s = restored_station()
    tune(s, final=(5.0, 1.0))
    assert not s.app.control.armed and s.app._hamlib_swr_fault_latched
    assert not s.transport.sent and s.app._alc_recovery is None


def test_post_tune_preserves_overload_floor_and_resets_evidence():
    s = restored_station()
    rt = s.app
    rt._alc_floor[("20m", "FT8", 50.0)] = 62
    tune(s)
    s.ack(62)
    s.cat.read_ptt = lambda: True
    for _ in range(3):
        assert s.tx(readings=low_frame(30.5)) is None
    assert rt.current_tx_audio_attenuation == 62 and s.saved.validated_attenuation == 38
