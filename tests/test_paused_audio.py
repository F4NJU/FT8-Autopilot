"""Only an AP1-confirmed automatic attenuation may resume after an RX dial excursion."""

from dataclasses import replace
from datetime import timedelta

import pytest
from test_alc_recovery import Station, restored_station
from test_ftx1 import ENDPOINT, heartbeat, status

from wsjtx_autopilot.wsjtx.protocol import serialize_query_tx_audio_attenuation

HOME = 14_074_000
QUERY = serialize_query_tx_audio_attenuation(3, "WSJT-X")


def shift(s, hz, delay, **kwargs):
    s.cat.frequency = hz
    packet = replace(status(hz), **kwargs)
    s.app.handle(packet, s.end + timedelta(seconds=delay), ENDPOINT)


def provisional():
    s = restored_station()
    s.cat.swr_protection_capability = lambda: "numeric"
    s.cat.rf_power_fraction = 0.50
    for target, watts in ((61, 27.3), (60, 26.7)):
        assert s.tx(watts) is None
        assert s.tx(watts) is None
        assert s.tx(watts) == target
        s.ack(target)
    assert s.tx(28.7) is None
    assert s.app._alc_low_run[1] == 1
    s.transport.sent.clear()
    s.cat.read_ptt = lambda: False
    s.app.handle(heartbeat(), s.end + timedelta(seconds=1), ENDPOINT)
    shift(s, HOME - 1000, 3, tx_enabled=True, tx_df=500)
    assert s.app._alc_recovery is None and s.app._alc_low_run == (None, 0)
    assert s.app.adaptive_snapshot()["ftx1"]["paused_audio"] == ("dial", 60, HOME)
    return s


def back(s):
    shift(s, HOME, 6)
    shift(s, HOME, 7.9)
    assert not s.transport.sent
    shift(s, HOME, 8)


def test_confirmed_auto_level_survives_same_band_shift_but_not_its_measurements():
    s = provisional()
    shift(s, HOME - 2000, 4)
    shift(s, HOME - 3000, 5)
    assert s.app.adaptive_snapshot()["ftx1"]["paused_audio"] == ("dial", 60, HOME)
    back(s)
    assert s.app.adaptive_snapshot()["ftx1"]["paused_audio"] == ("waiting", 60, HOME)
    assert [data for data, _ in s.transport.sent] == [QUERY]
    assert s.app.pending_tx_audio_attenuation is None and not s.app.control.profile_pending
    s.ack(60, delay=8.1)
    assert s.app.adaptive_snapshot()["ftx1"]["paused_audio"] is None
    assert s.app._alc_recovery.confirmed and not s.app._alc_recovery.restored
    assert s.app._alc_recovery.power == 50 and s.app._alc_recovery.expected == 60
    assert not s.cat.frequency_requests and not s.cat.gains and not s.cat.tune_start_count
    assert len(s.transport.sent) == 1
    s.cat.read_ptt = lambda: True
    s.now = s.end + timedelta(seconds=15)
    for count in (1, 2):
        assert s.tx(28.7) is None
        assert s.app.adaptive_snapshot()["ftx1"]["low_progress"] == count
    assert s.tx(28.7) == 59
    assert s.saved.validated_attenuation == 38 and s.saved.protective_attenuation == 62


@pytest.mark.parametrize("case", ["ptt", "cat", "power", "swr", "timeout", "wrong", "manual",
                                  "foreign", "late", "tx", "dial", "mode", "disarm", "lost", "band"])
def test_failed_checks_never_reinstate_a_protected_cut(case):
    s = provisional()
    if case == "manual":
        s.ack(59, delay=4)
        s.ack(60, delay=5)
    elif case == "band":
        # A change in flight invalidates the paused level without launching a profile switch.
        shift(s, 7_074_000, 4, transmitting=True)
        assert s.app._paused_audio is None
        return
    elif case == "mode":
        shift(s, HOME, 4, mode="FT4")
    elif case == "power":
        s.cat.rf_power_fraction = 0.49
    elif case == "swr":
        s.cat.swr_protection_capability = lambda: "uncertain"
    back(s)
    if case in ("manual", "mode", "power", "swr"):
        assert not s.transport.sent
    else:
        assert [data for data, _ in s.transport.sent] == [QUERY]
    if case == "ptt":
        s.cat.read_ptt = lambda: None
    elif case == "cat":
        s.cat.frequency = HOME + 500
    elif case == "tx":
        shift(s, HOME, 8.05, tx_enabled=True)
    elif case == "dial":
        shift(s, HOME + 500, 8.05)
    elif case == "disarm":
        s.app.control.disarm("operator")
        s.app.handle(None, s.end + timedelta(seconds=8.05))
        assert s.app.adaptive_snapshot()["ftx1"]["paused_audio"] == ("disarmed", 60, HOME)
    elif case == "lost":
        s.app.invalidate_tx_audio_attenuation_state("link lost")
    if case != "timeout":
        s.ack(59 if case == "wrong" else 60, delay=10.1 if case == "late" else 8.1,
              endpoint=("127.0.0.1", 9900) if case == "foreign" else ENDPOINT)
    s.app.handle(None, s.end + timedelta(seconds=11))
    assert s.app._alc_recovery is None
    assert s.saved.validated_attenuation == 38 and s.saved.protective_attenuation == 62
    assert s.app.pending_tx_audio_attenuation is None
    assert all(data == QUERY for data, _ in s.transport.sent)
    if case in ("manual", "wrong", "lost", "mode"):
        assert s.app.adaptive_snapshot()["ftx1"]["paused_audio"] is None


def test_watchdog_pause_and_original_frequency_are_both_required():
    s = provisional()
    s.app._watchdog_resume_at = s.end + timedelta(seconds=9)
    back(s)
    assert not s.transport.sent
    shift(s, HOME, 9.1)
    shift(s, HOME, 10)
    shift(s, HOME, 12)
    assert [data for data, _ in s.transport.sent] == [QUERY]
    assert s.app._alc_recovery is None
    s.ack(60, delay=12.1)
    assert s.app._alc_recovery.confirmed


def test_off_dial_never_increases_drive_and_protective_cuts_still_work():
    s = provisional()
    s.cat.read_ptt = lambda: True
    for watts in (30.7, 29.3, 29.3):
        assert s.tx(watts) is None
        view = s.app.adaptive_snapshot()["ftx1"]
        assert view["paused_audio"] == ("dial", 60, HOME)
        assert view["increase_blocked"] and view["low_progress"] == 0
    assert not s.transport.sent
    assert s.tx(29.3, 1.0) > 60
    assert s.app._paused_audio is None
    assert s.saved.validated_attenuation == 38


def test_inside_deviation_limit_a_provisional_level_still_needs_original_dial():
    s = Station()
    s.cut()
    assert s.tx(40.0) is None
    assert s.tx(40.0) is None
    assert s.tx(40.0) == 49
    s.ack(49)
    assert not s.drive.anomalous("20m", 49)
    shift(s, HOME - 500, 3)
    for watts in (56.0, 40.0, 40.0, 40.0):
        assert s.tx(watts) is None
    assert s.saved.validated_attenuation == 38


def test_restore_never_reuses_previous_frames_or_walks_into_a_known_overload():
    s = provisional()
    s.app._alc_floor[("20m", "FT8", 50.0)] = 60
    back(s)
    s.ack(60, delay=8.1)
    s.now = s.end + timedelta(seconds=15)
    s.cat.read_ptt = lambda: True
    for _ in range(4):
        assert s.tx(28.7) is None
    assert len(s.transport.sent) == 1 and s.saved.validated_attenuation == 38


def test_unconfirmed_spot_qsy_disarms_and_keeps_only_the_source_of_the_last_att():
    s = provisional()
    shift(s, HOME - 2000, 4)
    shift(s, HOME - 3000, 5)
    rt = s.app
    assert rt._request_band_change("20m", HOME, s.end + timedelta(seconds=8), "reply unconfirmed DXCC MQTT")
    assert s.cat.frequency == HOME and rt.status.dial_frequency == HOME - 3000
    deadline = rt._pending_dial_frequency.deadline
    rt.handle(None, deadline - timedelta(seconds=1))
    assert rt.adaptive_snapshot()["ftx1"]["paused_audio"] == ("unverified", 60, HOME)
    rt.handle(None, deadline + timedelta(milliseconds=10))
    assert not rt.control.armed and rt._alc_recovery is None
    assert rt.adaptive_snapshot()["ftx1"]["paused_audio"] == ("disarmed", 60, HOME)
    shift(s, HOME, 16)
    shift(s, HOME, 19)
    assert QUERY not in [data for data, _ in s.transport.sent]
    assert s.saved.validated_attenuation == 38 and s.saved.protective_attenuation == 62
    assert rt.arm_control()
    assert rt.adaptive_snapshot()["ftx1"]["paused_audio"] is None
    assert rt.pending_tx_audio_attenuation == 62
