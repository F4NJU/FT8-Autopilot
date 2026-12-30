"""Replay busy slots in memory without a socket, serial port or display."""

from collections import deque
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.config import AppConfig, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.gui import worker
from wsjtx_autopilot.runtime import AutopilotRuntime
from wsjtx_autopilot.wsjtx.listener import ReceivedPacket
from wsjtx_autopilot.wsjtx.models import DecodePacket, PacketHeader, StatusPacket

NOW = datetime(2026, 12, 21, 21, 0, tzinfo=timezone.utc)
STATUS = StatusPacket(PacketHeader(3, 1, "WSJT-X"), 14074000, "FT8", "", "", "FT8", False, False, False,
                      1000, 1000, "F1ABC", "JN29", "", False, "", False, 0, 0, 15, "Default", "")
DECODE = DecodePacket(PacketHeader(3, 2, "WSJT-X"), True, NOW.time(), -10, 0.1, 1500, "~",
                      "DL1ABC F4XYZ -10", False, False)


class Link:
    nonblocking = True

    def __init__(self):
        self.pending = deque()

    def receive(self):
        if self.pending:
            packet = self.pending.popleft()
            if isinstance(packet, Exception):
                raise packet
            return ReceivedPacket(packet, ("127.0.0.1", 2222))

    def sendto(self, data, endpoint):
        return len(data)


@pytest.fixture
def backend(monkeypatch, tmp_path):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(worker, "datetime", SimpleNamespace(now=lambda tz: NOW))
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: 0.0))
    obj = worker.BackendWorker(UserSettings())
    obj._listener = link = Link()
    obj._runtime = AutopilotRuntime(AppConfig(ftx1_cat2_enabled=False), control=WsjtxUdpControl(link, 15, armed=False))
    errors = []
    obj.error.connect(errors.append)
    link.pending.append(STATUS)
    obj._poll()
    yield obj
    assert not errors


def test_busy_slot_in_order_with_hard_count_limit_and_status_boundary(backend):
    rows = []
    backend.activity_received.connect(rows.append)
    link = backend._listener
    link.pending.extend(replace(DECODE, message=f"CQ F{i}ABC JN29") for i in range(80))
    for i in range(5):
        backend._poll()
        assert len(rows) == (i + 1) * 16
    assert [row.message for row in rows] == [f"CQ F{i}ABC JN29" for i in range(80)]
    link.pending.extend([DECODE, replace(STATUS, tx_enabled=True), DECODE])
    backend._poll()
    assert backend._runtime.status.tx_enabled
    assert list(link.pending) == [DECODE]


def test_slow_callback_yields_without_prefetch(backend, monkeypatch):
    clock = iter([1.0, 1.009])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(clock))
    backend._listener.pending.extend([DECODE] * 5)
    backend._poll()
    assert len(backend._listener.pending) == 4


def test_disarm_inside_burst_leaves_following_packets_queued(backend, monkeypatch):
    rt = backend._runtime
    assert rt.arm_control()
    link = backend._listener
    link.pending.extend([DECODE] * 5)
    original = rt.handle

    def handle(*args):
        original(*args)
        rt.control.disarm("test_stop", source="simulation")

    monkeypatch.setattr(rt, "handle", handle)
    backend._poll()
    assert not rt.control.armed and len(link.pending) == 4


def test_failure_mid_burst_halts_and_discards_no_following_packet(backend, monkeypatch):
    rt = backend._runtime
    assert rt.arm_control()
    link = backend._listener
    link.pending.extend([DECODE, OSError("closed"), DECODE])
    reopened = []
    monkeypatch.setattr(link, "reopen", lambda: reopened.append(True), raising=False)
    backend._poll()
    assert not rt.control.armed and list(link.pending) == [DECODE]
    assert reopened == [True] and not backend._connected


def test_nonblocking_required_and_replay_stays_out_of_activity(backend):
    link = backend._listener
    rows = []
    backend.activity_received.connect(rows.append)
    link.pending.extend([DECODE, replace(DECODE, is_new=False), DECODE, DECODE])
    backend._poll()
    assert len(rows) == 1
    link.nonblocking = False
    backend._poll()
    assert len(rows) == 2 and list(link.pending) == [DECODE]


def test_changed_protection_and_countdown_publish_immediately(backend):
    views = []
    calls = []
    backend.adaptive_changed.connect(views.append)
    backend.qso_changed.connect(lambda *args: calls.append(args))
    rt = backend._runtime
    rt.opportunities.reset("20m", "FT8", NOW)
    for ms in (50, 100, 550, 999, 1050):
        rt._last_runtime_at = NOW + timedelta(milliseconds=ms)
        backend._publish_runtime_state(None, rt._last_runtime_at)
    assert [v["opportunities"]["quiet_elapsed_seconds"] for v in views] == [0.05, 1.05]
    assert not calls
    rt._swr_excluded_bands.add("20m")
    backend._publish_runtime_state(None, rt._last_runtime_at)
    assert len(views) == 3 and views[-1]["antenna_safety"]["excluded_bands"] == ("20m",)
    backend.stop_after_contact(False)
    backend._publish_runtime_state(None, rt._last_runtime_at)
    assert len(views) == 4
    backend._set_connected(False)
    backend._publish_runtime_state(None, rt._last_runtime_at)
    assert len(views) == 5 and len(calls) == 1
