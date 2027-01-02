from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QMessageBox

from wsjtx_autopilot.gui.ap1_version import EXPECTED_VARIANT
from wsjtx_autopilot.gui.language import Language
from wsjtx_autopilot.gui.main_window import MainWindow, SettingsDialog
from wsjtx_autopilot.gui.window_frame import Prompt


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    main = MainWindow(preview=True)
    yield main
    main.close()
    main.deleteLater()
    app.processEvents()


def test_language_is_persisted_separately_from_station_settings(tmp_path):
    profile = tmp_path / "settings.json"
    profile.write_bytes(b'{"local_callsign":"F4NJU"}')
    path = tmp_path / "interface.ini"
    language = Language(path)
    assert language.code == "fr"
    language.choose("en")
    assert Language(path).code == "en"
    language.choose("unsupported")
    assert language.code == "en"
    language.choose("fr")
    assert Language(path).code == "fr"
    assert profile.read_bytes() == b'{"local_callsign":"F4NJU"}'


def test_language_menu_changes_open_windows_without_applying_settings(window):
    dialog = SettingsDialog(replace(window._settings, hamlib_rig_model=9999999), window)
    dialog.show_page("bands")
    dialog.callsign.setText("F4ABC")
    dialog.wavelog_api_token.setText("Manual")
    dialog.hamlib_radio.setEditText("Yaesu")
    before = dialog.settings()
    window.session_map_button.click()
    session = window._session_map_dialog
    apply = QSignalSpy(window.apply_settings_requested)
    arm = QSignalSpy(window.arm_requested)
    dialog.title_bar.language_button.menu().actions()[1].trigger()
    for view in (dialog, window, session):
        assert view.title_bar.language_button.text() == "EN"
    assert window.operation_tabs.tabText(0) == "Replies"
    assert window.arm_button.text() == "ARM"
    assert window.ap1_status.text() == EXPECTED_VARIANT
    assert window.working_status.text() == "No QSO in progress"
    assert not window.hunt_panel.hunt_button.isEnabled()
    assert "logged" in session.summary.text()
    assert dialog.heading.text() == "Band changes"
    assert dialog.band_mode.currentText() == "Manual"
    assert dialog.settings() == before
    assert dialog.hamlib_radio.currentText() == "Yaesu"
    session.title_bar.language_button.menu().actions()[0].trigger()
    assert window.operation_tabs.tabText(0) == "Réponses"
    assert window.working_status.text() == "Aucun QSO en cours"
    assert dialog.heading.text() == "Changement de bande"
    assert dialog.wavelog_api_token.text() == "Manual"
    assert dialog.settings() == before
    assert apply.count() == arm.count() == 0
    assert window.language.store is None
    dialog.close()
    session.close()


def test_worked_state_survives_language_and_new_spot(window):
    window._add_rare_station_worked("F4ABC", "20m")
    row = window._rare_worked_rows["F4ABC", "20m"]
    window.language.choose("en")
    window._add_rare_mqtt_spot(SimpleNamespace(callsign="F4ABC", band="20m"))
    assert window.rare_worked.item(row, 3).text() == "WORKED"
    window.language.choose("fr")
    assert window.rare_worked.item(row, 3).text() == "TRAVAILLÉ"


def test_confirmation_keeps_cancel_default_in_english(window):
    window.language.choose("en")
    buttons = QMessageBox.StandardButton
    labels = []

    def dismiss():
        box = QApplication.activeModalWidget()
        labels.extend([box.windowTitle(), box.text(), box.defaultButton().text()])
        box.button(buttons.Cancel).click()

    QTimer.singleShot(0, dismiss)
    answer = Prompt.question(window, "Changement de bande", "confirmation de la bande 20m expirée",
                             buttons.Yes | buttons.Cancel, buttons.Cancel)
    assert answer == buttons.Cancel
    assert labels[0] == "Band changes" and labels[2] == "Cancel"
    assert "20m" in labels[1] and "expirée" not in labels[1]


def test_live_candidate_message_follows_language_and_preserves_callsign(window):
    status = window.statusBar()
    status.show_candidate("F4ABC", "DIRECT_CALLER")
    assert "Appel direct prioritaire" in status.currentMessage()
    window.language.choose("en")
    assert "F4ABC (Priority direct call)" in status.currentMessage()
    assert window.language.score("PREFERRED_DXCC_ON +1000, SIGNAL +25") == "Priority DXCC ON +1000, Signal +25"
    status.showMessage("Liaison UDP établie")
    window.language.choose("fr")
    assert status.currentMessage() == "Liaison UDP établie"
    assert window.language.score("DIRECT_CALL +50") == "Appel direct +50"
