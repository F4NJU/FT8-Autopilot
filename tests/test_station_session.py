"""Accelerated station runs. The fake listener has no socket or CAT connection."""
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.config import AppConfig, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.gui import worker
from wsjtx_autopilot.runtime import AutopilotRuntime
from wsjtx_autopilot.wsjtx.listener import ReceivedPacket
from wsjtx_autopilot.wsjtx.models import ClearPacket, DecodePacket, HeartbeatPacket, PacketHeader, StatusPacket

HEART = HeartbeatPacket(PacketHeader(3, 0, "WSJT-X"), 3, "3.2", "AP1")
STATUS = StatusPacket(PacketHeader(3, 1, "WSJT-X"), 14074000, "FT8", "", "", "FT8", False, False, False,
                      1000, 1000, "F4NJU", "JN29", "", False, "", False, 0, 0, 15, "Default", "")
CLEAR = ClearPacket(PacketHeader(3, 3, "WSJT-X"), 0)


class Link:
    def __init__(self):
        self.sent = []
        self.packet = None

    def sendto(self, data, endpoint):
        self.sent.append(endpoint)
        return len(data)

    def receive(self):
        return self.packet


@pytest.fixture
def station(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    start = datetime(2026, 12, 21, 21, 0, tzinfo=timezone.utc)

    class Clock:
        @staticmethod
        def now(tz):
            return start + timedelta(seconds=link.seconds)

    monkeypatch.setattr(worker, "datetime", Clock)
    backend = worker.BackendWorker(UserSettings())
    link = Link()
    backend._listener = link
    backend._runtime = AutopilotRuntime(
        AppConfig(ftx1_cat2_enabled=False, automatic_band_hopping_enabled=False, forced_band_hopping_enabled=False),
        control=WsjtxUdpControl(link, 15, armed=False),
    )
    errors = []
    backend.error.connect(errors.append)

    def poll(seconds, packet=None, port=2201):
        link.seconds = seconds
        link.packet = ReceivedPacket(packet, ("127.0.0.1", port)) if packet else None
        backend._poll()
        assert not errors

    return backend, link, poll


def test_six_hours_midnight_outages_and_port_changes(station, caplog):
    caplog.set_level(logging.ERROR)
    backend, link, poll = station
    runtime = backend._runtime
    control = runtime.control
    runtime._swr_excluded_bands.add("40m")
    port = 2201
    for hour in range(6):
        base = hour * 3600
        poll(base, HEART, port)
        poll(base + 1, STATUS, port)
        assert not control.armed and backend._connected and runtime.ap1_controls_available
        assert runtime.arm_control()
        for seconds in range(base + 15, base + 3540, 15):
            poll(seconds, HEART, port)
            poll(seconds + 1, STATUS, port)
            poll(seconds + 2, DecodePacket(PacketHeader(3, 2, "WSJT-X"), True,
                                           clock_time(seconds), -10, 0.1, 1500, "~", "DL1ABC F4XYZ -10", False, False), port)
            if seconds % 300 == 0:
                poll(seconds + 3, CLEAR, port)
            poll(seconds + 4)
            assert control.armed and backend._connected
        poll(base + 3578)
        assert not control.armed and not backend._connected
        assert not runtime.ap1_controls_available and not runtime.status.instance_id
        assert not runtime._clear_epochs and runtime._swr_excluded_bands == {"40m"}
        assert not runtime._band_transition_pending()
        port += 1
        link.sent.clear()
    poll(21600, HEART, port)
    assert not control.armed
    assert control.halt_tx("WSJT-X", "simulated endpoint check")
    assert set(link.sent) == {("127.0.0.1", port)}


def clock_time(seconds):
    return (datetime(2026, 12, 21, 21) + timedelta(seconds=seconds)).time()


def test_unexpected_endpoint_then_resume_without_idle_tick(station):
    backend, link, poll = station
    poll(0, HEART)
    poll(1, STATUS)
    assert backend._runtime.arm_control()
    poll(40, CLEAR, 9999)
    assert backend._runtime.control.armed
    assert not backend._runtime._clear_epochs
    poll(47, HEART, 2202)
    assert backend._connected and not backend._runtime.control.armed
    assert backend._runtime.control.halt_tx("WSJT-X", "simulated endpoint check")
    assert link.sent[-1] == ("127.0.0.1", 2202)


def test_outage_requests_halt_before_forgetting_last_tx_endpoint(station):
    backend, link, poll = station
    poll(0, HEART)
    poll(1, replace(STATUS, tx_enabled=True, transmitting=True))
    assert backend._runtime.arm_control()
    link.sent.clear()
    poll(47)
    assert link.sent == [("127.0.0.1", 2201)]
    assert not backend._runtime.control.armed and not backend._connected
    poll(50)
    assert len(link.sent) == 1
