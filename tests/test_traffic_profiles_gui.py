"""Offscreen profile journeys with a temporary store and no backend or radio."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from wsjtx_autopilot.config import SettingsStore
from wsjtx_autopilot.config.traffic_profiles import PRESETS, TrafficProfiles, snapshot
from wsjtx_autopilot.gui import traffic_profiles as ui
from wsjtx_autopilot.gui.language import Language
from wsjtx_autopilot.gui.settings_dialog import SettingsDialog


@pytest.fixture
def setup(tmp_path):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.language = Language()
    store = SettingsStore(tmp_path / "settings.json")
    store.save(store.load())
    yield parent, store
    parent.close()
    parent.deleteLater()
    app.processEvents()


def test_keep_on_first_run_and_cancel_naming_leave_no_profile_or_change(setup):
    parent, store = setup
    raw = store.path.read_bytes()
    dialog = ui.TrafficProfileDialog(parent, store, store.load(), first_run=True)
    assert dialog.key == ("current", "") and not dialog.apply.isEnabled()
    dialog.list.setCurrentRow(2)
    assert not dialog.apply.isEnabled() and dialog.save_before.isHidden()
    dialog.list.setCurrentRow(3)
    dialog.save_before.setChecked(True)
    with patch.object(dialog, "_ask_name", return_value=None):
        dialog.apply.click()
    dialog.keep.click()
    assert dialog.result() == QDialog.Rejected
    assert raw == store.path.read_bytes() and not dialog.library.path.exists()


def test_offer_on_update_saves_name_and_can_revert_without_renaming(setup, monkeypatch):
    _, store = setup
    current = store.load()
    Language(store.path.with_name("interface.ini")).choose("en")

    def choose(dialog):
        assert dialog.keep.text() == "Keep my settings"
        dialog.list.setCurrentRow(3)
        assert dialog.name.text() == "Quick calls" and "Unanswered calls · 3 → 2" in dialog.summary.text()
        dialog.save_before.setChecked(True)
        with patch.object(dialog, "_ask_name", return_value="Soir"):
            dialog.apply.click()
        return dialog.result()

    monkeypatch.setattr(ui.TrafficProfileDialog, "exec", choose)
    ui.offer_profiles(store, current, first_run=False)
    assert store.load() == PRESETS[1].apply(current)
    profiles = TrafficProfiles(store.path)
    assert profiles.named["Soir"] == profiles.previous == snapshot(current)
    dialog = ui.TrafficProfileDialog(setup[0], store, store.load())
    dialog.list.setCurrentRow(6)
    assert dialog.key == ("previous", "")
    dialog.apply.click()
    assert dialog.result() == QDialog.Accepted and store.load() == current
    assert TrafficProfiles(store.path).previous == snapshot(PRESETS[1].apply(current))
    reopened = ui.TrafficProfileDialog(setup[0], store, store.load())
    assert reopened.name.text() == "Réglages actuels · Soir"


def test_named_profile_actions_and_language_do_not_translate_user_names(setup):
    parent, store = setup
    dialog = ui.TrafficProfileDialog(parent, store, store.load())
    with patch.object(dialog, "_ask_name", return_value="Équilibré"):
        dialog.save_as.click()
    parent.language.choose("en")
    assert dialog.name.text() == "Équilibré" and dialog.key == ("named", "Équilibré")
    assert dialog.list.item(2).text() == "Balanced"
    naming = ui.ProfileNameDialog(dialog)
    naming.field.setText("équilibré")
    naming.accept()
    assert "already in use" in naming.warning.text()
    naming.field.setText("  Soir  ")
    naming.accept()
    assert naming.name == "Soir" and naming.result() == QDialog.Accepted
    with patch.object(dialog, "_ask_name", return_value="Soir"):
        dialog.rename()
    with patch.object(dialog, "_confirm", return_value=False):
        dialog.remove()
    assert list(TrafficProfiles(store.path).named) == ["Soir"]
    with patch.object(dialog, "_confirm", return_value=True):
        dialog.remove()
    assert not TrafficProfiles(store.path).named and dialog.key == ("current", "")


def test_damaged_library_keeps_settings_and_reports_error(setup):
    parent, store = setup
    path = store.path.with_name("traffic-profiles.json")
    path.write_bytes(b"{")
    raw = store.path.read_bytes()
    with patch.object(ui.Prompt, "warning") as warn:
        assert not ui.open_profiles(parent, store, store.load())
        warn.assert_called_once()
    assert path.read_bytes() == b"{" and store.path.read_bytes() == raw


class Worker(QObject):
    profile_ready = Signal(bool)
    restore_ready = Signal(bool)

    def check_profile_ready(self):
        self.requested = True

    def check_restore_ready(self):
        raise AssertionError("Wrong readiness check")


@pytest.fixture
def main(setup):
    parent, store = setup
    parent._settings = store.load()
    parent._store = store
    parent._preview = False
    parent._stop_generation = 0
    parent._worker = Worker(parent)
    parent._can_choose_bundle = lambda: True
    parent.cq_panel = SimpleNamespace(dirty=False)
    parent.dx_panel = SimpleNamespace(running=False, targets=Mock(), order=Mock())
    parent.dx_panel.targets.text.return_value = ""
    parent.dx_panel.order.currentData.return_value = parent._settings.dx_order
    parent._apply_settings = Mock()
    return parent


@pytest.mark.parametrize("event", ["ok", "stop", "busy", "armed", "draft", "change", "closed"])
def test_worker_reply_is_rechecked_before_switching(main, event):
    store = main._store
    raw = store.path.read_bytes()
    dialog = ui.TrafficProfileDialog(main, store, main._settings, main=main)
    dialog.show()
    dialog.list.setCurrentRow(4)
    dialog.apply.click()
    assert main._worker.requested and not dialog.isEnabled()
    assert raw == store.path.read_bytes() and not dialog.library.path.exists()
    if event == "stop":
        main._stop_generation += 1
    elif event == "armed":
        main._can_choose_bundle = lambda: False
    elif event == "draft":
        main.cq_panel.dirty = True
    elif event == "change":
        main._settings.max_call_repeats = 10
    elif event == "closed":
        dialog.reject()
    main._worker.profile_ready.emit(event != "busy")
    if event == "ok":
        assert dialog.result() == QDialog.Accepted
        assert store.load() == PRESETS[2].apply(main._settings)
        main._apply_settings.assert_called_once_with(store.load(), restoring=True, persisted=True)
    else:
        main._apply_settings.assert_not_called()
        assert raw == store.path.read_bytes() and not dialog.library.path.exists()
        assert event == "closed" or (dialog.isEnabled() and dialog.warning.isVisible())
    dialog.close()


def test_station_button_blocks_unsaved_edits(main):
    preferences = SettingsDialog(main._settings, main, ap1_available=False)
    with patch.object(ui, "open_profiles", return_value=False) as open_dialog, patch.object(ui.Prompt, "warning") as warn:
        preferences.traffic_profiles_button.click()
        open_dialog.assert_called_once_with(preferences, main._store, main._settings, main=main)
        preferences.callsign.setText("K1ABC")
        preferences.traffic_profiles_button.click()
        warn.assert_called_once()
        assert open_dialog.call_count == 1
    preferences.close()
