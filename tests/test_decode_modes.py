"""Mode isolation for in-memory WSJT-X Decode events."""
from dataclasses import replace
from datetime import timedelta

import pytest
from test_control import runtime_decode
from test_cq_cycle import ENDPOINT, NOW, commands
from test_final_context import active
from test_reply_context import TX, ready
from test_runtime import decode, status

from wsjtx_autopilot.engine.cq_cycle import CqCycle
from wsjtx_autopilot.engine.state import QsoState


@pytest.mark.parametrize("strategy", ["off", "cq", "mix", "alternate"])
@pytest.mark.parametrize("marker", ["", " ", "#", "@", "JT65", "Q65", "?", "~+"])
def test_unknown_marker_cannot_borrow_the_live_mode(strategy, marker):
    app, wire = ready(strategy)
    at = NOW + timedelta(seconds=2)
    last = app.last_live_decode
    packet = replace(decode("F4NJU S51DD -10", -10, 1700), mode=marker)
    app.handle(packet, at, ENDPOINT)
    app.handle(None, at + timedelta(milliseconds=600))
    assert not TX.intersection(commands(wire))
    assert not app.engine.collecting
    assert app.last_live_decode == last
    assert 1700 not in app.cq.heard
    assert app.control.armed


@pytest.mark.parametrize("marker", ["", "JT9", "Q65", "?", "FT4", "+"])
def test_mismatched_cq_does_not_count_as_activity_or_become_a_candidate(marker):
    app, wire = ready("off")
    last = app.last_live_decode
    app.handle(replace(decode("CQ EA7CTA IM66", -10, 900), mode=marker), NOW, ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=1))
    assert not TX.intersection(commands(wire))
    assert app.last_live_decode == last and not app.engine.collecting


@pytest.mark.parametrize("marker", ["", "#", "JT65", "?", "+"])
def test_terminal_report_from_another_mode_does_not_end_active_qso(marker):
    app, wire = active()
    before = len(wire.sent)
    message = runtime_decode("F4NJU DL1ABC RR73", ENDPOINT)
    app.handle(replace(message, mode=marker), NOW + timedelta(seconds=2), ENDPOINT)
    assert app.engine.state.session.state is QsoState.QSO_ACTIVE
    assert app.finalization.state is None
    assert len(wire.sent) == before
    app.handle(message, NOW + timedelta(seconds=3), ENDPOINT)
    assert app.finalization.state is not None


@pytest.mark.parametrize("mode,marker", [("FT8", "~"), ("FT8", "FT8"), ("FT4", "+"), ("FT4", "FT4")])
def test_recognized_mode_is_independent_of_current_status(mode, marker):
    app, _ = ready("off")
    assert app._automation_mode(marker) == mode


@pytest.mark.parametrize("marker", ["~", "FT8"])
def test_explicit_ft8_signal_vetoes_an_occupied_fixed_channel(marker):
    app, _ = ready("cq")
    at = NOW - timedelta(milliseconds=100)
    app.cq.update_status(replace(status(""), tx_df=1700, decoding=False), at)
    assert app.cq.channel(NOW.timestamp(), False) == 1700
    packet = replace(decode("CQ DL1ABC JO60", -5, 1700), mode=marker,
                     decode_time=(NOW - timedelta(seconds=15)).time())
    app.handle(packet, at, ENDPOINT)
    assert 1700 in app.cq.heard
    assert app.cq.channel(NOW.timestamp(), False) is None


def test_explicit_name_alone_does_not_authorize_a_cq():
    cycle = CqCycle()
    cycle.update_status(status(""), NOW)
    cycle.listen(replace(decode("CQ DL1ABC JO60", -5, 1700), mode="FT8"), NOW)
    assert all(1700 in seq for seq in cycle.sequences)
    assert not cycle.periods
    assert cycle.channel(NOW.timestamp(), True) is None
