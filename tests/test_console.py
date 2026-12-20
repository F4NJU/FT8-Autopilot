from datetime import datetime, timezone
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.gui.instruments import DecodeScale
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.gui.viewmodels import ActivityRow, StatusView


def test_preview_is_isolated_and_switches_details_for_short_windows():
    app = QApplication.instance() or QApplication([])
    with (
        patch("wsjtx_autopilot.gui.main_window.BackendWorker") as worker,
        patch("wsjtx_autopilot.gui.main_window.SettingsStore") as store,
    ):
        window = MainWindow(preview=True)
        try:
            window.resize(820, 540)
            window.show()
            app.processEvents()
            assert not window.arm_button.isEnabled()
            assert not window.hunt_panel.refresh_button.isEnabled()
            assert not window.update_button.isEnabled()
            assert window.activity.rowCount() == len(window.decode_scale.points) > 0
            assert window.activity.isVisible()
            assert window.arm_button.visibleRegion().boundingRect() == window.arm_button.rect()
            window.show_details.click()
            app.processEvents()
            assert window.session_diagnostic_log.isVisible()
            assert window.activity_splitter.isHidden()
            window.resize(1120, 700)
            app.processEvents()
            assert window.activity.isVisible() and window.session_diagnostic_log.isVisible()
            window.show_details.click()
            assert not window.session_diagnostics.isVisible()
            assert [v.text() for v in window.metrics] == ["7", "5", "3", "60 %"]
        finally:
            window.close()
        worker.assert_not_called()
        store.return_value.load.assert_not_called()
        store.return_value.save.assert_not_called()


def test_rx_tx_and_safety_states_survive_long_exclusion_list():
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    try:
        window.resize(820, 540)
        window.show()
        window._show_status(StatusView("14.074000 MHz", "FT8", "-", "TX ENABLED"))
        assert window.tx_state.text() == "TX prêt"
        assert window.decode_scale.points
        window._show_status(StatusView("7.074000 MHz", "FT8", "-", "TX"))
        assert window.tx_state.text() == "TX"
        assert not window.decode_scale.points
        window._show_adaptive({
            "ap1_available": True, "state": "NORMAL", "current_band": "40m",
            "antenna_safety": {"level": "fault", "excluded_bands": ["80m", "40m", "20m", "17m", "10m"]},
        })
        app.processEvents()
        assert window.antenna_indicator.text() == "ARRÊT SWR"
        assert "17m" in window.excluded_bands.text()
        assert window.reset_swr_safety_button.isVisible()
        window._show_armed(True)
        assert not window.reset_swr_safety_button.isEnabled()
        assert window.arm_button.text() == "DÉSARMER"
        window._show_connection(False)
        assert window.tx_state.text() == "—"
        assert window.frequency.text() == "— MHz"
        assert window.antenna_indicator.text() == "ARRÊT SWR"
    finally:
        window.close()


def test_display_offsets_expire_without_new_packets():
    app = QApplication.instance() or QApplication([])
    scale = DecodeScale()
    row = ActivityRow(datetime.now(timezone.utc), -12, 1180, "FT8", "CQ DL1ABC JO31", False, (), "")
    with patch("wsjtx_autopilot.gui.instruments.monotonic", side_effect=[10, 25, 40, 56]):
        scale.add(row)
        scale.add(row)
        scale.expire()
        assert len(scale.points) == 1
        scale.expire()
    assert not scale.points and not scale.expiry.isActive()
    scale.close()
    app.processEvents()
