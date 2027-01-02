"""Accelerated station runs. The fake listener has no socket or CAT connection."""
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.config import AppConfig, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.gui import worker
from wsjtx_autopilot.gui.ap1_version import EXPECTED_REVISION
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


def test_resume_flushes_queued_packets_and_requires_fresh_pair(station, monkeypatch):
    backend, link, poll = station
    notices = []
    backend.link_notice.connect(notices.append)
    monkeypatch.setattr(link, "reopen", lambda: setattr(link, "packet", None), raising=False)
    poll(0, HEART)
    poll(1, STATUS)
    backend.arm()
    assert backend._runtime.control.armed
    backend._runtime._swr_excluded_bands.add("40m")
    poll(15, STATUS)
    assert link.packet is None and not backend._connected
    assert not backend._runtime.control.armed and backend._recovering
    poll(16, STATUS, 2210)
    assert backend._recovering
    poll(17, HEART, 2210)
    assert not backend._recovering and not backend._runtime.control.armed
    assert backend._runtime._swr_excluded_bands == {"40m"}
    assert "reconnecté" in notices[-1]


def test_udp_rebind_after_failure_retries_without_commands(station, monkeypatch):
    backend, link, poll = station
    poll(0, HEART)
    poll(1, STATUS)
    backend.arm()
    link.sent.clear()
    original = link.receive
    attempts = []

    def fail():
        raise OSError("socket")

    def retry():
        attempts.append(link.seconds)
        if len(attempts) == 1:
            fail()
        link.receive = original

    monkeypatch.setattr(link, "receive", fail)
    monkeypatch.setattr(link, "reopen", retry, raising=False)
    poll(2)
    assert not backend._runtime.control.armed
    poll(4)
    poll(7)
    assert attempts == [2, 7] and not link.sent
    poll(8, HEART)
    poll(9, STATUS)
    assert not backend._recovering and not backend._runtime.control.armed


def test_usb_recovery_requires_manual_rearm(station):
    from types import SimpleNamespace
    from unittest.mock import Mock

    backend, link, poll = station
    poll(0, HEART)
    poll(1, STATUS)
    backend.arm()
    link.sent.clear()
    runtime = backend._runtime
    runtime.config = replace(runtime.config, ftx1_cat2_enabled=True)
    cat = Mock()
    cat.read_frequency.side_effect = [None, 14074000]
    runtime.ftx1_band_drive = SimpleNamespace(cat=cat)
    now = datetime.now(timezone.utc)
    backend._probe_radio(now)
    assert backend._cat_down and not runtime.control.armed
    cat.close.assert_called_once()
    backend._probe_radio(now + timedelta(seconds=6))
    assert cat.read_frequency.call_count == 1
    backend._probe_radio(now + timedelta(seconds=11))
    assert not backend._cat_down and not runtime.control.armed and not link.sent
    cat.set_frequency.assert_not_called()


def test_refusal_explains_band_or_mode(station):
    backend, link, poll = station
    poll(0, HEART)
    poll(1, replace(STATUS, mode="FT4"))
    runtime = backend._runtime
    link.sent.clear()
    assert not runtime.arm_control("20m") and "mode FT8" in runtime.arm_failure
    assert not link.sent
    poll(2, STATUS)
    link.sent.clear()
    runtime._swr_excluded_bands.add("20m")
    assert not runtime.arm_control("20m") and "ROS" in runtime.arm_failure
    assert not link.sent


def test_start_band_after_reopening_settings_waits_for_status_then_qsy(station, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from wsjtx_autopilot.gui.main_window import MainWindow
    from wsjtx_autopilot.gui.window_frame import Prompt
    from wsjtx_autopilot.wsjtx.protocol import parse_datagram

    backend, link, poll = station
    sent, prompts, activity = [], [], []
    monkeypatch.setattr(link, "sendto", lambda data, endpoint: sent.append((parse_datagram(data), endpoint)) or len(data))
    backend.activity_received.connect(activity.append)
    window = MainWindow(preview=True)
    window._show_connection(False)
    backend.status_changed.connect(window._show_status)
    backend.armed_changed.connect(window._show_armed)
    window.arm_requested.connect(backend.arm_for_tab)
    target = ("127.0.0.1", 2201)

    def confirm(*args):
        prompts.append(args[2])
        assert not backend._runtime.control.armed
        assert not any(packet.header.packet_type == 20 for packet, _ in sent)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(Prompt, "warning", confirm)
    try:
        window.start_band.setCurrentIndex(window.start_band.findData("20m"))
        poll(0, HEART)
        poll(1, HEART)
        assert [(p.header, ep) for p, ep in sent if p.header.packet_type == 7] == [(PacketHeader(3, 7, "WSJT-X"), target)]
        window._toggle_arm()
        poll(2, replace(STATUS, dial_frequency=0))
        assert not prompts and not backend._runtime.control.armed
        poll(3, DecodePacket(PacketHeader(3, 2, "WSJT-X"), False, clock_time(3), -8, 0.1, 1500,
                             "~", "CQ DL1ABC JO30", False, False))
        assert not activity and not prompts
        poll(6, replace(STATUS, dial_frequency=21_074_000))
        assert len(prompts) == 1 and "20m" in prompts[0] and "14.074000" in prompts[0]
        assert [(p.frequency_hz, ep) for p, ep in sent if p.header.packet_type == 20] == [(14_074_000, target)]
        assert backend._runtime.control.profile_pending
        poll(7, STATUS)
        assert backend._runtime.control.armed and not backend._runtime.control.profile_pending
        assert backend._runtime._pending_dial_frequency is None
        assert len(prompts) == 1
    finally:
        window.close()


@pytest.mark.parametrize("event", ["cancel", "timeout", "disconnect", "tx", "tab"])
def test_wait_for_start_frequency_never_arms_later(station, monkeypatch, event):
    from wsjtx_autopilot.gui.main_window import MainWindow
    from wsjtx_autopilot.gui.viewmodels import StatusView
    from wsjtx_autopilot.gui.window_frame import Prompt

    window = MainWindow(preview=True)
    prompts = []
    monkeypatch.setattr(Prompt, "warning", lambda *args: prompts.append(args))
    try:
        window._show_connection(False)
        window.start_band.setCurrentIndex(window.start_band.findData("20m"))
        window._toggle_arm()
        assert window._start_wait.isActive() and not window.start_band.isEnabled()
        if event == "cancel":
            window._toggle_arm()
        elif event == "tab":
            window.operation_tabs.setCurrentWidget(window.cq_panel)
        elif event == "timeout":
            window._start_wait.timeout.emit()
        elif event == "tx":
            window._show_status(StatusView("21.074000 MHz", "FT8", "", "TX"))
        else:
            window._show_connection(False)
        window._show_status(StatusView("21.074000 MHz", "FT8", "", "RX"))
        assert not prompts and not window._start_wait.isActive()
        assert window.start_band.currentData() == "20m" and window.start_band.isEnabled()
    finally:
        window.close()


def test_replay_batch_preserves_live_status_without_arming_or_importing_history(station, monkeypatch):
    from wsjtx_autopilot.wsjtx.protocol import parse_datagram

    backend, link, poll = station
    sent, activity = [], []
    backend.activity_received.connect(activity.append)
    monkeypatch.setattr(link, "sendto", lambda data, endpoint: sent.append(parse_datagram(data)) or len(data))
    poll(0, HEART)
    endpoint = ("127.0.0.1", 2201)
    old = DecodePacket(PacketHeader(3, 2, "WSJT-X"), False, clock_time(0), -7, 0.1, 1500,
                       "~", "CQ DL1ABC JO30", False, False)
    packets = iter([ReceivedPacket(old, endpoint)] * 70 + [ReceivedPacket(STATUS, endpoint)])
    monkeypatch.setattr(link, "receive", lambda: next(packets, None))
    poll(1)
    assert not backend._runtime.status.dial_frequency
    poll(2)
    assert backend._runtime.status.dial_frequency == 14_074_000 and not activity
    assert not backend._runtime.control.armed
    assert [p.header.packet_type for p in sent if p.header.packet_type != 22] == [7]


def test_no_replay_when_dial_already_known(station, monkeypatch):
    from wsjtx_autopilot.wsjtx.protocol import parse_datagram

    backend, link, poll = station
    sent = []
    monkeypatch.setattr(link, "sendto", lambda data, endpoint: sent.append(parse_datagram(data)) or len(data))
    poll(0, STATUS)
    poll(1, HEART)
    assert not any(packet.header.packet_type == 7 for packet in sent)
    assert not backend._runtime.control.armed


@pytest.mark.parametrize("mode", ["off", "dx", "cq", "mix", "alternate"])
def test_arm_binds_confirmed_tab_without_restarting_station(station, monkeypatch, mode):
    from PySide6.QtWidgets import QMessageBox

    from wsjtx_autopilot.gui.main_window import MainWindow
    from wsjtx_autopilot.gui.window_frame import Prompt

    backend, link, poll = station
    rt = backend._runtime
    ui = MainWindow(preview=True)
    ui.traffic_requested.connect(backend.set_traffic)
    ui.dx_mode_requested.connect(backend.dx_mode)
    ui.arm_requested.connect(backend.arm_for_tab)
    backend.armed_changed.connect(ui._show_armed)
    ui.disarm_requested.connect(backend.disarm)
    prompts, errors, restarts = [], [], []
    backend.error.connect(errors.append)
    ui.apply_settings_requested.connect(restarts.append)
    monkeypatch.setattr(Prompt, "warning", lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.Yes)
    try:
        poll(0, replace(HEART, revision=EXPECTED_REVISION))
        poll(1, STATUS)
        rt._swr_excluded_bands.add("40m")
        ui._apply_cq("cq", True)
        if mode == "dx":
            ui.operation_tabs.setCurrentWidget(ui.dx_panel)
        elif mode == "off":
            # A pending edit on another tab cannot silently select CQ.
            ui.cq_panel.modes["mix"].click()
        else:
            ui.operation_tabs.setCurrentWidget(ui.cq_panel)
            ui.cq_panel.modes[mode].click()
        assert not rt.control.armed and not prompts
        ui._toggle_arm()
        assert not errors and rt.control.armed and ui._armed
        assert ui._traffic_label(mode) in prompts[0]
        assert rt.engine.dx.running == (mode == "dx")
        assert rt.config.cq_mode == ("off" if mode == "dx" else mode)
        assert rt.config is rt.engine.config
        assert rt.config.autocq_enabled == rt.control.primary_only == (mode not in ("off", "dx"))
        assert rt._swr_excluded_bands == {"40m"} and backend._runtime is rt and not restarts
        active = ui.reply_mode_summary.text()
        assert "Mode actif" in active and ui._traffic_label(mode) in active
        ui.operation_tabs.setCurrentIndex(0 if mode != "off" else 2)
        assert rt.control.armed and ui.reply_mode_summary.text() == active
        ui._toggle_arm()
        assert not rt.control.armed
        if mode == "dx":
            assert rt.stop_wait_instance == "WSJT-X"
            poll(2, STATUS)
            assert not rt.stop_wait_instance
            ui._toggle_arm()
            assert rt.control.armed and not rt.engine.dx.running and not rt.config.autocq_enabled
    finally:
        ui.close()


def test_arm_does_not_change_traffic_on_cancel_or_mismatch(station, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from wsjtx_autopilot.gui.main_window import MainWindow
    from wsjtx_autopilot.gui.window_frame import Prompt

    backend, link, poll = station
    ui = MainWindow(preview=True)
    ui.traffic_requested.connect(backend.set_traffic)
    ui.arm_requested.connect(backend.arm_for_tab)
    errors = []
    backend.error.connect(errors.append)
    try:
        poll(0, HEART)
        poll(1, STATUS)
        ui.operation_tabs.setCurrentWidget(ui.cq_panel)
        ui.language.choose("en")
        prompts = []
        monkeypatch.setattr(Prompt, "warning", lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.Cancel)
        ui._toggle_arm()
        assert "Starting mode · CQ and direct callers" in prompts[0]
        assert not backend._runtime.config.autocq_enabled and not backend._runtime.control.armed
        backend.arm_for_tab("", "cq", True)
        assert errors and not backend._runtime.control.armed
    finally:
        ui.close()
