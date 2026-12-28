"""Desktop stop checks. No sockets, radio, live profile or external processes."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from test_control import ENDPOINT
from test_cq_cycle import commands, populate, radio
from test_runtime import NOW, status

from wsjtx_autopilot.config import UserSettings
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.gui.window_frame import Prompt
from wsjtx_autopilot.gui.worker import BackendWorker


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    qt = QApplication.instance() or QApplication([])
    yield qt
    qt.processEvents()


@pytest.mark.parametrize("reason", ["user_request", "application shutdown", "settings changed", "emergency_key"])
def test_worker_stops_accepted_reply_before_first_tx(desktop, reason):
    app, wire = radio(mode="off")
    worker = BackendWorker(UserSettings())
    worker._runtime = app
    populate(app, "CQ S51DD JN76")
    app.handle(None, NOW)
    assert 4 in commands(wire) and app._qso_in_progress()
    app._swr_excluded_bands.add("10m")
    worker.disarm(reason)
    assert not app.control.armed
    assert commands(wire).count(8) == 1
    assert "10m" in app._swr_excluded_bands
    assert app.engine.state.session.state == QsoState.IDLE
    assert not app.arm_control()
    app.handle(replace(status(""), tx_enabled=True), NOW + timedelta(seconds=1), ENDPOINT)
    assert not app.arm_control()
    app.handle(status(""), NOW + timedelta(seconds=2), ENDPOINT)
    assert not app.control.armed and app.arm_control()
    app.handle(None, NOW + timedelta(seconds=3))
    assert commands(wire).count(4) == 1


def test_kill_file_stops_cq_and_carrier_even_after_adapter_disarms(tmp_path):
    app, wire = radio()
    populate(app)
    app.handle(None, NOW)
    app._pending_atu100_tune = SimpleNamespace(instance_id="WSJT-X")
    path = tmp_path / "stop"
    app.control._kill_switch_file = path
    path.touch()
    app.control.poll()
    assert not app.control.armed
    app.handle(None, NOW + timedelta(seconds=1))
    assert not app.control.armed and not app._pending_atu100_tune
    assert commands(wire).count(8) == 1 and commands(wire).count(26) == 1
    assert [payload[-1] for payload, _ in wire.sent if int.from_bytes(payload[8:12], "big") == 24] == [0]
    app.handle(status(""), NOW + timedelta(seconds=2), ENDPOINT)
    assert not app.arm_control()


@pytest.mark.parametrize("broken", ["cat", "udp", "read_ptt", "ptt_stuck"])
def test_stop_channels_are_independent(broken):
    app, wire = radio()
    populate(app)
    cat = Mock()
    cat.stop_transmit.return_value = True
    cat.read_ptt.return_value = broken == "ptt_stuck"
    if broken == "udp":
        app.control.halt_tx = Mock(side_effect=RuntimeError("test"))
    if broken == "cat":
        cat.stop_transmit.side_effect = RuntimeError("test")
        cat.read_ptt.return_value = None
    if broken == "read_ptt":
        cat.read_ptt.side_effect = RuntimeError("test")
    app.ftx1_band_drive = SimpleNamespace(cat=cat)
    result = app.operator_stop("user_request", "test")
    assert not app.control.armed
    assert cat.stop_transmit.call_count == 1
    assert result.wsjtx_ok == (broken != "udp")
    assert result.radio_ok == (broken == "udp")
    if broken != "udp":
        assert commands(wire).count(8) == 1 and app.ptt_unconfirmed


def test_f12_cancels_arm_confirmation_and_never_arms(desktop, monkeypatch):
    window = MainWindow(preview=True)
    window.show()
    window.activateWindow()
    desktop.processEvents()
    arms, stops = [], []
    window.arm_requested.connect(lambda *_: arms.append(True))
    window.disarm_requested.connect(stops.append)

    def interrupted(*args):
        QTest.keyClick(window, Qt.Key.Key_F12)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(Prompt, "warning", interrupted)
    try:
        window._toggle_arm()
        assert stops == ["emergency_key"] and not arms
    finally:
        window.close()


def test_f12_works_in_actual_confirmation_dialog(desktop):
    from PySide6.QtCore import QTimer

    window = MainWindow(preview=True)
    window.show()
    window.activateWindow()
    desktop.processEvents()
    arms, stops = [], []
    window.arm_requested.connect(lambda *_: arms.append(True))
    window.disarm_requested.connect(stops.append)

    def interrupted():
        modal = desktop.activeModalWidget()
        if modal:
            QTest.keyClick(modal, Qt.Key.Key_F12)
            if modal.isVisible():
                modal.button(QMessageBox.StandardButton.Yes).click()

    QTimer.singleShot(40, interrupted)
    try:
        window._toggle_arm()
        assert stops == ["emergency_key"] and not arms
    finally:
        window.close()
