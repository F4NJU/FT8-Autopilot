"""Synthetic Decode and Reply offsets. Never open a socket or display a window."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_control import ENDPOINT, NOW, FakeTransport, action, armed_adapter, original
from test_cq_cycle import commands
from test_reply_context import TX, ready
from test_runtime import decode, status

from wsjtx_autopilot.engine.cq_cycle import CqCycle
from wsjtx_autopilot.engine.models import ActionOutcome
from wsjtx_autopilot.gui.instruments import DecodeScale
from wsjtx_autopilot.wsjtx.protocol import ProtocolError, parse_datagram, serialize_reply

BAD_DT = [float("nan"), float("inf"), -float("inf"), 15., -15., 1e99]
BAD_DF = [0, 4001, 0xFFFFFFFF]
BAD = [{"delta_time": dt} for dt in BAD_DT] + [{"delta_frequency": df} for df in BAD_DF]


@pytest.mark.parametrize("changes", BAD)
@pytest.mark.parametrize("strategy", ["off", "cq"])
def test_invalid_direct_decode_never_creates_activity_or_a_reply(strategy, changes):
    app, wire = ready(strategy)
    last = app.last_live_decode
    packet = replace(decode("F4NJU S51DD -10", -10, 1700), **changes)
    at = NOW + timedelta(seconds=2)
    app.handle(packet, at, ENDPOINT)
    app.handle(None, at + timedelta(milliseconds=600))
    assert not TX.intersection(commands(wire))
    assert app.last_live_decode == last
    assert not app.engine.collecting
    assert app.control.armed
    assert "DT" in app.decode_feedback[0]


@pytest.mark.parametrize("changes", [*BAD, {"delta_frequency": -1}, {"delta_frequency": 1.5}])
def test_control_rechecks_queued_original_and_final_retry(changes):
    wire = FakeTransport()
    src = original()
    ctl = armed_adapter(wire, src, direct_reply_patched=True)
    bad = replace(src, **changes)
    assert ctl.execute(action(bad), NOW) is ActionOutcome.REJECTED_LOCAL
    assert not ctl.retry_final(replace(bad, message="F4NJU OH2ZZ RR73"), "invalid offset")
    assert not wire.sent
    assert ctl.execute(action(src), NOW) is ActionOutcome.SENT
    assert commands(wire) == [4]


@pytest.mark.parametrize("mode,dt,df", [
    ("~", float("nan"), 990), ("FT8", 15., 990), ("FT4", -7.5, 800), ("+", 7.5, 800),
    ("~", .1, 0), ("~", .1, -1), ("~", .1, 0xFFFFFFFF),
])
def test_reply_encoder_cannot_forward_invalid_offsets(mode, dt, df):
    with pytest.raises(ProtocolError):
        serialize_reply(3, "WSJT-X", NOW.time(), -10, dt, df, mode, "CQ DL1ABC JO60", False)


@pytest.mark.parametrize("mode,dt,df", [
    ("~", -.35, 1), ("FT8", .1, 4000), ("+", -.5, 280), ("FT4", .3, 3001),
])
def test_valid_reply_keeps_exact_offsets_outside_the_narrower_cq_range(mode, dt, df):
    raw = serialize_reply(3, "WSJT-X", NOW.time(), -10, dt, df, mode, "CQ DL1ABC JO60", False)
    parsed = parse_datagram(raw)
    assert (parsed.delta_time, parsed.delta_frequency) == (dt, df)


@pytest.mark.parametrize("changes", BAD)
def test_invalid_offsets_cannot_establish_a_listening_period(changes):
    cycle = CqCycle()
    cycle.update_status(status(""), NOW)
    cycle.listen(replace(decode("CQ DL1ABC JO60", -10, 1700), **changes), NOW)
    assert not cycle.periods
    if "delta_time" in changes:
        assert all(1700 in seq for seq in cycle.sequences)
    else:
        assert not cycle.heard


@pytest.mark.parametrize("df", [-1, *BAD_DF])
def test_display_does_not_scale_to_an_invalid_offset(df):
    plot = SimpleNamespace(points=[], expiry=Mock(), update=Mock())
    DecodeScale.add(plot, SimpleNamespace(delta_frequency=df, snr=-10))
    assert not plot.points
    plot.update.assert_not_called()
    plot.expiry.start.assert_not_called()
