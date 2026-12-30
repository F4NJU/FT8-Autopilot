"""Clock-controlled external tuner regressions with a recording transport."""

from dataclasses import replace
from datetime import timedelta

import pytest
from test_ftx1 import ENDPOINT, NOW, FakeTransport, heartbeat, status
from test_runtime import decode

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.runtime import AutopilotRuntime, PendingDialFrequency
from wsjtx_autopilot.wsjtx.models import PacketHeader, TuneStatePacket

ON = TuneStatePacket(PacketHeader(3, 25, "WSJT-X"), True)
OFF = replace(ON, active=False)
RX = status(7_074_000)
CHANGE = PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW, "20m", mode="FT8")


def at(seconds):
    return NOW + timedelta(seconds=seconds)


def tune_commands(wire):
    return [raw[-1] for raw, _ in wire.sent if int.from_bytes(raw[8:12], "big") == 24]


def setup_cycle(rx=RX, *, start=True):
    wire = FakeTransport()
    app = AutopilotRuntime(AppConfig(atu100_tune_on_band_change=True),
                           control=WsjtxUdpControl(wire, 15, armed=True))
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(rx, NOW, ENDPOINT)
    wire.sent.clear()
    if start:
        app._finish_band_change(CHANGE, 15, NOW)
        assert tune_commands(wire) == [1]
    return app, wire


@pytest.mark.parametrize("rx", [replace(RX, tx_enabled=True), status(14_074_000), replace(RX, mode="FT4"),
                                replace(RX, header=replace(RX.header, instance_id="other"))])
def test_mismatched_destination_or_scheduled_tx_never_starts_tune(rx):
    app, wire = setup_cycle(rx, start=False)
    assert not app._begin_atu100_tune_after_band_change(CHANGE, NOW)
    assert not tune_commands(wire)


@pytest.mark.parametrize("delay", [0.2, 1.5, 2.99])
def test_delayed_ack_never_extends_carrier(delay):
    app, wire = setup_cycle()
    app.handle(ON, at(delay), ENDPOINT)
    app.handle(ON, at(4.99), ENDPOINT)
    assert tune_commands(wire) == [1]
    app.handle(None, at(5))
    assert tune_commands(wire) == [1, 0]
    app.handle(OFF, at(5.5), ENDPOINT)
    assert app.control.armed and app._pending_atu100_tune is None


@pytest.mark.parametrize("pause", ["ptt", "profile", "watchdog"])
def test_other_gates_do_not_skip_stop_deadlines(pause):
    app, wire = setup_cycle()
    app.handle(ON, NOW, ENDPOINT)
    if pause == "ptt":
        app.ptt_unconfirmed = True
    if pause == "profile":
        app.control.profile_pending = True
    if pause == "watchdog":
        app._watchdog_resume_at = at(45)
    app.handle(None, at(5))
    assert tune_commands(wire) == [1, 0]
    app.handle(None, at(8))
    assert not app.control.armed and app._pending_atu100_tune is None


@pytest.mark.parametrize("late", [8, 8.1, 100])
def test_late_off_packet_cannot_win_race_with_timeout(late):
    app, wire = setup_cycle()
    app.handle(ON, NOW, ENDPOINT)
    app.handle(None, at(5))
    app.handle(OFF, at(late), ENDPOINT)
    assert not app.control.armed
    assert app.stop_wait_instance == "WSJT-X"
    assert tune_commands(wire).count(1) == 1


@pytest.mark.parametrize("source", [None, ("127.0.0.1", 42)])
@pytest.mark.parametrize("bad", [ON, OFF])
def test_unrelated_confirmation_never_releases_tune(source, bad):
    app, wire = setup_cycle()
    if bad == OFF:
        app.handle(ON, NOW, ENDPOINT)
    app.handle(bad, at(1), source)
    assert app._pending_atu100_tune is not None
    assert app._pending_atu100_tune.active_confirmed == (bad == OFF)
    app.handle(None, at(3 if bad == ON else 5))
    assert tune_commands(wire)[-1] == 0


@pytest.mark.parametrize("packet", [
    status(7_090_000), replace(RX, mode="FT4"), replace(RX, header=replace(RX.header, instance_id="other")),
    replace(heartbeat(), revision="plain"),
])
def test_change_during_tune_stops_original_session(packet):
    app, wire = setup_cycle()
    app.handle(ON, NOW, ENDPOINT)
    app.handle(packet, at(1), ENDPOINT)
    assert not app.control.armed and app._pending_atu100_tune is None
    assert tune_commands(wire) == [1, 0]
    assert app.stop_wait_instance == "WSJT-X"


def test_stalled_clock_cannot_grant_a_second_stop_window():
    app, wire = setup_cycle()
    app.handle(ON, NOW, ENDPOINT)
    app.handle(None, at(10))
    assert not app.control.armed and app._pending_atu100_tune is None
    assert tune_commands(wire) == [1, 0]


def test_ap1_loss_revokes_capabilities_after_requesting_stop():
    app, wire = setup_cycle()
    app.handle(replace(heartbeat(), revision="plain"), at(1), ENDPOINT)
    assert tune_commands(wire) == [1, 0]
    assert not app.ap1_controls_available and not app.control.armed


def test_queued_caller_during_external_tune_is_ignored():
    app, wire = setup_cycle()
    app.handle(ON, NOW, ENDPOINT)
    app.handle(decode("F4NJU S51DD -10", -10, 1700), at(1), ENDPOINT)
    assert not app.engine.collecting and app.last_live_decode is None
    app.handle(OFF, at(2), ENDPOINT)
    assert app.control.armed and app._pending_atu100_tune is None
    assert tune_commands(wire) == [1]


def test_exclusion_while_waiting_for_start_cancels_the_request():
    app, wire = setup_cycle()
    app._swr_excluded_bands.add("40m")
    app.handle(ON, at(1), ENDPOINT)
    assert tune_commands(wire) == [1, 0]
    assert not app.control.armed and app._pending_atu100_tune is None
    assert app._swr_excluded_bands == {"40m"}
