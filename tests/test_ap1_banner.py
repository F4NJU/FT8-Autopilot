"""Check the displayed WSJT-X build without connecting to a station."""

import json
import os
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from test_control import ENDPOINT, NOW
from test_runtime import status

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.gui.ap1_version import EXPECTED_REVISION, EXPECTED_VARIANT
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.runtime import AutopilotRuntime
from wsjtx_autopilot.wsjtx.models import HeartbeatPacket, PacketHeader


def test_expected_revision_matches_the_reviewed_companion():
    manifest = Path(__file__).parents[1] / "docs" / "AP1-CQ1.json"
    assert EXPECTED_REVISION == json.loads(manifest.read_text(encoding="utf-8"))["revision"]
    assert EXPECTED_VARIANT == "AP1-CQ1-R2"


def test_display_follows_the_dial_instance_expires_and_clears_on_disconnect():
    runtime = AutopilotRuntime(AppConfig())
    heartbeat = HeartbeatPacket(PacketHeader(2, 0, "WSJT-X"), 3, "3.2.0", EXPECTED_REVISION)
    other = replace(heartbeat, header=replace(heartbeat.header, instance_id="Second"), revision="260818-AP1")
    assert runtime.adaptive_snapshot()["wsjtx_revision"] is None
    runtime.handle(heartbeat, NOW, ENDPOINT)
    assert runtime.adaptive_snapshot()["wsjtx_revision"] == EXPECTED_REVISION
    runtime.handle(status(""), NOW, ENDPOINT)
    runtime.handle(other, NOW, ENDPOINT)
    assert runtime.adaptive_snapshot()["wsjtx_revision"] == EXPECTED_REVISION
    runtime.handle(replace(status(""), header=replace(status("").header, instance_id="Second")), NOW, ENDPOINT)
    assert runtime.adaptive_snapshot()["wsjtx_revision"] == "260818-AP1"
    runtime.handle(None, NOW + timedelta(seconds=36))
    assert runtime.adaptive_snapshot()["wsjtx_revision"] is None
    runtime.handle(other, NOW + timedelta(seconds=37), ENDPOINT)
    runtime.wsjtx_disconnected()
    assert runtime.adaptive_snapshot()["wsjtx_revision"] is None


@pytest.fixture(scope="module")
def application():
    app = QApplication.instance() or QApplication([])
    # The Windows offscreen plugin can start without any system fonts.
    font_ids = []
    if not QFontDatabase.families():
        folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for font in ("segoeui", "seguisb", "segoeuib", "consola"):
            path = folder / f"{font}.ttf"
            if path.exists():
                font_ids.append(QFontDatabase.addApplicationFont(str(path)))
    yield app
    for font_id in font_ids:
        QFontDatabase.removeApplicationFont(font_id)


@pytest.mark.parametrize("revision", [
    "260818-AP1", "260818-AP1-CQ1", "260818-AP1-CQ1-R1", "260818-AP1-CQ1-R3", "260819-AP1-CQ1-R2",
    "260818", "", pytest.param("<b>AP1</b>" * 80, id="malformed"),
])
def test_warning_is_localized_and_clears_without_changing_station_controls(application, revision):
    app = application
    window = MainWindow(preview=True)
    try:
        window.resize(820, 540)
        window.show()
        label = window.ap1_status
        assert label.text() == EXPECTED_VARIANT
        snapshot = dict(window._last_adaptive, wsjtx_revision=revision, ap1_available="AP1" in revision)
        window._show_adaptive(snapshot)
        app.processEvents()
        assert label.objectName() == "ap1Warning" and label.text().startswith("!")
        assert "Révision attendue" in label.toolTip() and EXPECTED_REVISION in label.toolTip()
        assert "<b>" not in label.toolTip()
        if revision.startswith("260818-AP1"):
            assert revision.removeprefix("260818-") in label.text()
        if "Segoe UI" in QFontDatabase.families():
            assert label.width() >= label.sizeHint().width()
        assert window.width() == 820
        assert window._ap1_available == snapshot["ap1_available"]
        window.language.choose("en")
        assert "Expected revision" in label.toolTip()
        assert "disarm" in label.toolTip()
        assert label.accessibleDescription() == label.toolTip()
        window._show_adaptive(dict(snapshot, wsjtx_revision=EXPECTED_REVISION, ap1_available=True))
        assert label.objectName() == "adaptiveAvailable" and label.text() == EXPECTED_VARIANT
        assert EXPECTED_REVISION in label.toolTip() and "disarm" not in label.toolTip()
        window._show_connection(False)
        window.language.choose("fr")
        assert label.text() == "AP1 non détecté"
        assert EXPECTED_REVISION not in label.toolTip()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_integrated_button_requires_idle_confirmation_and_keeps_settings(application, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox

    from wsjtx_autopilot.config import SettingsStore
    from wsjtx_autopilot.gui import main_window

    store = SettingsStore(tmp_path / "settings.json")
    window = MainWindow(store, preview=True)
    try:
        window._settings = replace(window._settings, wsjtx_executable_path="E:/old/wsjtx.exe",
                                   launch_wsjtx_with_autopilot=False, cq_mode="mix")
        window._preview = False
        window._show_armed(False)
        window._show_connection(True)
        window._display_tx_state("RX")
        window._last_qso = ("IDLE", "", "")
        window._show_ap1_revision("260818-AP1-CQ1-R1")
        assert not window.use_bundle.isHidden()
        window._display_tx_state("TX")
        assert not window.use_bundle.isEnabled()
        window._display_tx_state("RX")
        window._show_armed(True)
        assert not window.use_bundle.isEnabled()
        window._show_armed(False)
        monkeypatch.setattr(main_window, "verified_bundle", lambda: True)
        buttons = QMessageBox.StandardButton
        monkeypatch.setattr(main_window.Prompt, "question", lambda *args: buttons.Cancel)
        window.use_bundle.click()
        assert window._settings.wsjtx_executable_path
        monkeypatch.setattr(main_window.Prompt, "question", lambda *args: buttons.Yes)
        window.use_bundle.click()
        saved = store.load()
        assert saved.launch_wsjtx_with_autopilot and not saved.wsjtx_executable_path
        assert saved.cq_mode == "mix"
        window._show_ap1_revision(EXPECTED_REVISION)
        assert window.use_bundle.isHidden()
    finally:
        window._preview = True
        window.close()


def test_preflight_obsolete_custom_and_modified_bundle(monkeypatch, tmp_path):
    import wsjtx_autopilot.wsjtx_process as launch

    assert launch.EXPECTED_AP1_SHA256 == json.loads(Path("docs/AP1-CQ1.json").read_text())["files"]["bin/wsjtx.exe"]
    legacy = tmp_path / "old" / "wsjtx.exe"
    legacy.parent.mkdir()
    legacy.write_bytes(b"old companion")
    embedded = tmp_path / "_internal/wsjtx-ap1/bin/wsjtx.exe"
    embedded.parent.mkdir(parents=True)
    embedded.write_bytes(b"valid companion")
    monkeypatch.setenv("FT8_AUTOPILOT_APP_DIR", str(tmp_path))
    monkeypatch.setattr(launch, "LEGACY_AP1_SHA256", launch.executable_digest(legacy))
    monkeypatch.setattr(launch, "EXPECTED_AP1_SHA256", launch.executable_digest(embedded))
    assert launch.verified_bundle()
    manager = launch.WsjtxProcessManager(process_factory=lambda *_a, **_kw: pytest.fail("launched WSJT-X"),
                                         external_process_running=lambda _: True)
    assert manager.reconcile(True, str(legacy)).state == "unavailable"
    assert manager.reconcile(True, "").state == "external"
    assert manager.reconcile(True, str(Path(__file__))).state == "unavailable"
    embedded.write_bytes(b"unexpected build")
    assert not launch.verified_bundle()
    assert manager.reconcile(True, "").state == "unavailable"
    assert not manager.owns_process
