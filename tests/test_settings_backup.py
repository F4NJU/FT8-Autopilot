from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from wsjtx_autopilot.config import SettingsStore, UserSettings
from wsjtx_autopilot.config.backup import read_backup, write_backup
from wsjtx_autopilot.gui.language import Language
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.gui.settings_dialog import SettingsDialog
from wsjtx_autopilot.gui.window_frame import Prompt
from wsjtx_autopilot.gui.worker import BackendWorker

pytest.importorskip("win32crypt")


def sample():
    return UserSettings(
        local_callsign="DL1ABC", preferred_continents={"NA", "SA"}, blacklist={"ZZ1ZZ"},
        autolog_qrz_api_key="test-key-qrz", wavelog_api_token="test-token-wave",
        special_calls_api_key="test-key-special", allowed_auto_hop_bands=["20m", "15m"],
        ftx1_band_profiles={"20m": {"tx_audio_attenuation": 57, "validated_attenuation": 55}},
    )


def test_backup_encrypts_all_fields_and_rejects_modified_file(tmp_path):
    file = tmp_path / "station.ft8backup"
    settings = sample()
    write_backup(file, settings, "en")
    raw = file.read_bytes()
    for secret in ("DL1ABC", "test-key-qrz", "test-token-wave", "test-key-special", "ZZ1ZZ"):
        assert secret.encode() not in raw
    settings.normalize()
    assert read_backup(file) == (settings, "en")
    file.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(Exception):
        read_backup(file)
    file.write_text('{"settings": {}, "language":"fr"}')
    with pytest.raises(ValueError):
        read_backup(file)


def test_failed_backup_preserves_previous_archive(tmp_path, monkeypatch):
    file = tmp_path / "valid.ft8backup"
    write_backup(file, sample(), "en")
    before = file.read_bytes()
    monkeypatch.setattr("wsjtx_autopilot.config.backup._protect", lambda data: b"damaged")
    with pytest.raises(Exception):
        write_backup(file, UserSettings(), "fr")
    assert file.read_bytes() == before and list(tmp_path.iterdir()) == [file]


class Worker(QObject):
    restore_ready = Signal(bool)
    allowed = False

    def check_restore_ready(self):
        self.restore_ready.emit(self.allowed)


def test_restore_needs_confirmation_and_idle_station_and_retains_rollback(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.language = Language()
    parent._store = SettingsStore(tmp_path / "settings.json")
    parent._worker = Worker()
    parent._armed = False
    parent._settings = UserSettings(local_callsign="K1ABC")
    parent._settings.normalize()
    parent._apply_settings = Mock()
    target = tmp_path / "selected.ft8backup"
    write_backup(target, sample(), "en")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(target), ""))
    monkeypatch.setattr(Prompt, "warning", lambda *a: None)
    monkeypatch.setattr(Prompt, "information", lambda *a: None)
    monkeypatch.setattr(Prompt, "question", lambda *a: QMessageBox.StandardButton.Cancel)
    dialog = SettingsDialog(parent._settings, parent)
    dialog.show()
    app.processEvents()
    dialog.restore_button.click()
    parent._apply_settings.assert_not_called()
    monkeypatch.setattr(Prompt, "question", lambda *a: QMessageBox.StandardButton.Yes)
    dialog.restore_button.click()
    parent._apply_settings.assert_not_called()
    assert not (tmp_path / "backups").exists()
    parent._worker.allowed = True
    dialog.restore_button.click()
    restored, _ = read_backup(target)
    parent._apply_settings.assert_called_once_with(restored, restoring=True)
    recovery, = (tmp_path / "backups").glob("*.ft8backup")
    assert read_backup(recovery) == (parent._settings, "fr")
    assert parent.language.code == "en"
    assert not dialog.isVisible()
    parent.close()


def test_restore_can_replace_saved_profiles_without_modifying_other_settings(tmp_path):
    old = UserSettings()
    old.normalize()
    window = Mock()
    window._settings = old
    window._store = SettingsStore(tmp_path / "station.json")
    restored = deepcopy(old)
    restored.ftx1_band_profiles = sample().ftx1_band_profiles
    MainWindow._apply_settings(window, restored, restoring=True)
    window.apply_settings_requested.emit.assert_called_once_with(restored)
    assert window._store.load().ftx1_band_profiles == restored.ftx1_band_profiles


@pytest.mark.parametrize("blocked", ["armed", "transmitting", "tx_enabled", "ptt_unconfirmed", "tune", "idle"])
def test_worker_checks_actual_radio_state_at_restore(blocked):
    radio = SimpleNamespace(
        control=SimpleNamespace(armed=blocked == "armed"),
        status=SimpleNamespace(transmitting=blocked == "transmitting", tx_enabled=blocked == "tx_enabled"),
        _swr_recovery=None, _pending_watchdog_halt=None, _pending_atu100_tune=object() if blocked == "tune" else None,
        ptt_unconfirmed=blocked == "ptt_unconfirmed", pending_tx_audio_attenuation=None, _pending_dial_frequency=None,
    )
    worker = SimpleNamespace(_runtime=radio, restore_ready=Mock())
    BackendWorker.check_restore_ready(worker)
    worker.restore_ready.emit.assert_called_once_with(blocked == "idle")