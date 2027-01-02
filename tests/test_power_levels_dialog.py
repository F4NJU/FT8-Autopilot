"""Read-only FT8 profile display, with a synthetic worker and no station."""

from unittest.mock import Mock

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

from wsjtx_autopilot.config import UserSettings
from wsjtx_autopilot.gui.drive_profiles import ProfilesDialog
from wsjtx_autopilot.gui.language import Language


class Worker(QObject):
    profile_result = Signal(bool)
    ftx1_band_profiles_changed = Signal(object)
    armed_changed = Signal(bool)


@pytest.fixture
def profiles():
    app = QApplication.instance() or QApplication([])
    parent, worker = QWidget(), Worker()
    worker.restore_profile = Mock()
    worker.reset_all_ftx1_band_profiles = Mock()
    parent.language = Language()
    parent._armed = False
    parent._settings = UserSettings(ftx1_band_profiles={
        "20m": {"tx_audio_attenuation": 38, "validated_attenuation": 38, "protective_attenuation": 62,
                "att_100w": 50, "att_50w": 38, "att_5w": 26, "att_65w": 49, "att_10w": 27,
                "att_30w": False, "att_04w": 23},
    })
    dialog = ProfilesDialog(parent, worker)
    try:
        yield dialog, worker
    finally:
        dialog.close()
        parent.close()
        app.processEvents()


def test_power_levels_show_actual_saved_setting_and_flag_both_deviation_limits(profiles):
    dialog, worker = profiles
    table = dialog.table
    table.selectRow(0)
    assert [table.item(0, i).text() for i in range(3)] == ["20m", "38", "38"]
    assert "Protection mémorisée · ATT 62" in table.item(0, 3).text()
    assert table.horizontalHeaderItem(4).text() == "ATT par consigne FT8"
    assert "12 crans" in table.horizontalHeaderItem(4).toolTip()
    rows = ["5 W → 26 · ignorée", "10 W → 27", "50 W → 38", "65 W → 49", "100 W → 50 · ignorée"]
    assert table.item(0, 4).text().splitlines() == rows
    assert "consigne" in dialog.status.text()
    dialog.language.choose("en")
    assert dialog.selected() == "20m"
    assert "Saved protection · ATT 62" in table.item(0, 3).text()
    assert table.horizontalHeaderItem(4).text() == "ATT by FT8 setpoint"
    assert "12 steps" in table.horizontalHeaderItem(4).toolTip()
    assert table.item(0, 4).text().splitlines() == [line.replace("ignorée", "ignored") for line in rows]
    assert "power setpoint" in dialog.status.text()
    worker.restore_profile.assert_not_called()
    worker.reset_all_ftx1_band_profiles.assert_not_called()


def test_legacy_and_refreshed_profiles_remain_read_only_while_armed(profiles):
    dialog, worker = profiles
    worker.armed_changed.emit(True)
    worker.ftx1_band_profiles_changed.emit({"20m": {"tx_audio_attenuation": 42}})
    assert dialog.table.item(0, 4).text() == "—"
    worker.ftx1_band_profiles_changed.emit({"20m": {"tx_audio_attenuation": 42, "att_50w": 40}})
    assert dialog.table.item(0, 4).text() == "50 W → 40"
    assert not dialog.restore.isEnabled() and not dialog.reset.isEnabled()
    worker.restore_profile.assert_not_called()
    worker.reset_all_ftx1_band_profiles.assert_not_called()
