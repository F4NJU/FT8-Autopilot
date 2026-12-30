"""Synthetic WSJT-X log messages, without a listener or an external logbook."""

import struct
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from test_control import ENDPOINT, NOW, qso_logged
from test_final_context import active
from test_protocol import qbytearray, qdatetime

from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.worked.service import WorkedTodayService
from wsjtx_autopilot.worked.store import WorkedQsoStore
from wsjtx_autopilot.wsjtx.protocol import MAGIC, ProtocolError, parse_datagram


def wire(*, call="DL1ABC/P", mode="FT8", hz=14_075_500, start=None, end=None, schema=3):
    header = struct.pack(">III", MAGIC, schema, 5) + qbytearray("WSJT-X")
    remote = qbytearray(call) + qbytearray("") + struct.pack(">Q", hz)
    fields = b"".join(map(qbytearray, (mode, "", "", "", "", "")))
    station = b"".join(map(qbytearray, ("", "F1ABC", "", "", "", "")))
    return header + (end or qdatetime(NOW)) + remote + fields + (start or qdatetime(NOW)) + station


def offset(value, seconds):
    return qdatetime(value)[:-1] + struct.pack(">Bi", 2, seconds)


BAD_IDENTITIES = [
    {"call": ""}, {"call": "   "}, {"call": "<...>"}, {"call": "DL1\x00ABC"},
    {"call": "DL1 ABC"}, {"mode": ""}, {"mode": "   "}, {"mode": "FT8\x00"},
]


@pytest.mark.parametrize("changes", [*BAD_IDENTITIES, {"hz": 0}])
def test_incomplete_datagram_does_not_reach_any_consumer(changes):
    with pytest.raises(ProtocolError):
        parse_datagram(wire(**changes))


@pytest.mark.parametrize("changes", BAD_IDENTITIES)
def test_incomplete_event_does_not_write_or_disrupt_active_exchange(changes):
    app, wire_out = active()
    app.history_event = Mock()
    packet = replace(qso_logged(changes.get("call", "DL1ABC")), mode=changes.get("mode", "FT8"))
    app.engine.session_priorities.append("DL1ABC")
    with WorkedQsoStore(":memory:") as store:
        service = app.worked_service = WorkedTodayService(store)
        assert not service.check("DL1ABC", 14_074_000, NOW).duplicate
        assert not service.record_qso_logged(packet)
        app.handle(packet, NOW + timedelta(seconds=2), ENDPOINT)
        assert not store.callsigns()
        assert "DL1ABC" in app.engine.session_priorities
        assert app.engine.state.session.state is QsoState.QSO_ACTIVE
        assert len(wire_out.sent) == 1
        app.history_event.assert_not_called()
        app.handle(qso_logged("DL1ABC"), NOW + timedelta(seconds=3), ENDPOINT)
        assert store.callsigns() == {"DL1ABC"}
        assert service.check("DL1ABC", 14_074_000, NOW).duplicate
        assert app.engine.state.session.state is QsoState.IDLE


@pytest.mark.parametrize("key", ["start", "end"])
@pytest.mark.parametrize("bad", [
    struct.pack(">qIB", -(2**63), 0, 1),
    struct.pack(">qIB", 2**63 - 1, 0, 1),
    offset(NOW, 86400), offset(NOW, -86400),
    offset(datetime.min, 3600), offset(datetime.max, -3600),
])
def test_invalid_qt_timestamp_is_a_protocol_error(key, bad):
    with pytest.raises(ProtocolError):
        parse_datagram(wire(**{key: bad}))


@pytest.mark.parametrize("schema", [2, 3])
def test_offset_and_optional_empty_fields_keep_correct_utc_day(schema):
    local = datetime(2026, 8, 25, 0, 10)
    packet = parse_datagram(wire(start=offset(local, 3600), end=offset(local + timedelta(minutes=1), 3600),
                                 schema=schema))
    utc = datetime(2026, 8, 24, 23, 11, tzinfo=timezone.utc)
    assert packet.time_off == utc
    assert packet.time_off.utcoffset() == timedelta(hours=1)
    with WorkedQsoStore(":memory:") as store:
        service = WorkedTodayService(store)
        assert service.record_qso_logged(packet)
        assert service.check("dl1abc/p", 14_074_000, utc).duplicate
        assert not service.check("dl1abc/p", 14_074_000, utc + timedelta(hours=1)).duplicate
