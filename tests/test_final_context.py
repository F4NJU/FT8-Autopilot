"""In-memory checks for delayed log events and terminal decodes."""
from dataclasses import replace
from datetime import timedelta, timezone
from unittest.mock import Mock

import pytest
from test_control import (
    ENDPOINT,
    NOW,
    FakeTransport,
    control_runtime,
    qso_logged,
    runtime_decode,
    runtime_status,
    start_finalization,
    waiting_final_tx,
)

from wsjtx_autopilot.engine.state import QsoState


def active():
    wire = FakeTransport()
    app = control_runtime(wire, direct_reply_patched=True, stale_seconds=60)
    app.handle(runtime_status("", tx_enabled=False), NOW, ENDPOINT)
    app.handle(runtime_decode("CQ DL1ABC JO60", ENDPOINT), NOW, ENDPOINT)
    app.handle(runtime_decode("F4NJU DL1ABC -10", ENDPOINT), NOW + timedelta(seconds=1), ENDPOINT)
    assert app.engine.state.session.state is QsoState.QSO_ACTIVE
    return app, wire


@pytest.mark.parametrize("changes", [
    {"tx_frequency": 7_075_900}, {"tx_frequency": 0}, {"mode": "FT4"},
    {"my_call": "F1ABC"}, {"time_off": NOW - timedelta(minutes=10)},
    {"time_off": NOW + timedelta(hours=2)},
])
@pytest.mark.parametrize("terminal", [False, True])
def test_unrelated_log_is_archived_without_releasing_current_qso(changes, terminal):
    app, wire = active()
    if terminal:
        app.handle(runtime_decode("F4NJU DL1ABC RRR", ENDPOINT), NOW + timedelta(seconds=2), ENDPOINT)
    app.request_stop_after_qso()
    app.worked_service = Mock()
    packet = replace(qso_logged("DL1ABC"), **changes)
    app.handle(packet, NOW + timedelta(seconds=3), ENDPOINT)
    app.worked_service.record_qso_logged.assert_called_once_with(packet)
    assert app.control.armed and app.stop_after_qso
    assert app.engine.state.session.remote_callsign == "DL1ABC"
    assert app.session_diagnostics.qso_completed == 0
    if terminal:
        assert not app.finalization.state.qso_logged
    assert len(wire.sent) == 1


@pytest.mark.parametrize("end", [
    NOW.astimezone(timezone(timedelta(hours=2))), NOW.replace(tzinfo=None),
    NOW - timedelta(seconds=4),
])
def test_valid_log_accepts_audio_offset_and_utc_slot_rounding(end):
    app, _ = active()
    app.request_stop_after_qso()
    packet = replace(qso_logged("DL1ABC"), time_off=end, tx_frequency=14_076_920)
    app.handle(packet, NOW + timedelta(seconds=5), ENDPOINT)
    assert app.engine.state.session.state is QsoState.IDLE
    assert app.session_diagnostics.qso_completed == 1
    assert not app.control.armed


def test_foreign_endpoint_cannot_complete_current_qso():
    app, _ = active()
    app.handle(qso_logged("DL1ABC"), NOW + timedelta(seconds=3), (ENDPOINT[0], ENDPOINT[1] + 1))
    assert app.engine.state.session.state is QsoState.QSO_ACTIVE


@pytest.mark.parametrize("enabled,transmitting,dx", [
    (True, False, "DL1ABC"), (False, True, "DL1ABC"), (True, True, "DL1ABC"),
    (False, False, "ON4ABC"),
])
def test_retry_cannot_override_busy_status(enabled, transmitting, dx):
    wire = FakeTransport()
    app = control_runtime(wire, direct_reply_patched=True)
    waiting_final_tx(app, "DL1ABC")
    status = runtime_status(dx, tx_enabled=enabled, transmitting=transmitting, tx_message=f"{dx} F4NJU 73")
    app.handle(status, NOW + timedelta(seconds=3), ENDPOINT)
    before = len(wire.sent)
    repeated = runtime_decode("F4NJU DL1ABC RR73", ENDPOINT, decode_second=15)
    app.handle(repeated, NOW + timedelta(seconds=4), ENDPOINT)
    assert len(wire.sent) == before
    assert app.finalization.state.retry_count == 0
    assert app.finalization.state.tx_confirmed == transmitting


@pytest.mark.parametrize("after", [0, 1, 45])
def test_first_packet_after_grace_cannot_restart_final_retry(after):
    wire = FakeTransport()
    app = control_runtime(wire, direct_reply_patched=True)
    start_finalization(app)
    app.handle(qso_logged("UI6O"), NOW + timedelta(seconds=4), ENDPOINT)
    app.request_stop_after_qso()
    deadline = app.finalization.state.deadline
    before = len(wire.sent)
    repeated = runtime_decode("F4NJU UI6O RRR", ENDPOINT, decode_second=15)
    app.handle(repeated, deadline + timedelta(seconds=after), ENDPOINT)
    assert not app.finalization.active and not app.control.armed
    assert len(wire.sent) == before


@pytest.mark.parametrize("source", ["same_name_other_port", "other_instance", "remote_73"])
def test_unrelated_rx_cannot_confirm_end_of_final_tx(source):
    app, _ = active()
    sending = runtime_status("DL1ABC", tx_enabled=False, transmitting=True, tx_message="DL1ABC F4NJU RR73")
    app.handle(sending, NOW + timedelta(seconds=2), ENDPOINT)
    app.handle(qso_logged("DL1ABC"), NOW + timedelta(seconds=3), ENDPOINT)
    received = runtime_status("DL1ABC", tx_enabled=False)
    other = (ENDPOINT[0], ENDPOINT[1] + 1)
    if source == "other_instance":
        received = replace(received, header=replace(received.header, instance_id="other"))
    if source == "remote_73":
        received = runtime_decode("F4NJU DL1ABC 73", ENDPOINT, decode_second=3)
        other = ENDPOINT
    app.handle(received, NOW + timedelta(seconds=4), other)
    assert app.status.transmitting and not app.finalization.state.tx_completed
    assert app.session_diagnostics.qso_completed == 0
    app.handle(runtime_status("DL1ABC", tx_enabled=False), NOW + timedelta(seconds=15), ENDPOINT)
    assert app.finalization.state.tx_completed
    assert app.session_diagnostics.qso_completed == 1


def test_log_during_rr73_without_rx_confirmation_stops_at_hard_deadline():
    app, wire = active()
    sending = runtime_status("DL1ABC", tx_enabled=False, transmitting=True, tx_message="DL1ABC F4NJU RR73")
    app.handle(sending, NOW + timedelta(seconds=2), ENDPOINT)
    app.handle(qso_logged("DL1ABC"), NOW + timedelta(seconds=3), ENDPOINT)
    deadline = app.finalization.state.hard_deadline
    app.handle(None, deadline - timedelta(milliseconds=1))
    assert app.control.armed and app.finalization.active
    app.handle(None, deadline)
    assert not app.control.armed and not app.finalization.active
    assert app.stop_wait_instance == "WSJT-X"
    assert app.session_diagnostics.qso_completed == 0
    assert len(wire.sent) > 1
