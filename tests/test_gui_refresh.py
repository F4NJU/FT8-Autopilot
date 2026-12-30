"""Offline regression tests for the active desktop panels."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.gui.instruments import DecodeScale
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.gui.session_map import (
    SessionQsoMapDialog,
    _projected_land_path,
    _world_geometries,
    _world_land_path,
    project_equirectangular,
)
from wsjtx_autopilot.gui.viewmodels import ActivityRow, SessionQsoMapPoint, StatusView

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_decode_expiry_sleeps_until_first_deadline_and_groups_nearby_removals(app):
    scale = DecodeScale()
    row = ActivityRow(NOW, -12, 1180, "FT8", "CQ DL1ABC JO31", False, (), "")
    try:
        with patch("wsjtx_autopilot.gui.instruments.monotonic", side_effect=[0, 0.1, 21, 29, 30, 31, 51]):
            for _ in range(3):
                scale.add(row)
            assert scale.expiry.isSingleShot() and scale.expiry.interval() == 30_000
            with patch.object(scale, "update") as redraw:
                scale.expire()  # A coarse timer may wake early.
                redraw.assert_not_called()
                assert scale.expiry.interval() == 1000
                scale.expire()
                assert len(scale.points) == 2 and scale.expiry.interval() == 1000
                scale.expire()
                assert len(scale.points) == 1 and scale.expiry.interval() == 20_000
                scale.expire()
                assert not scale.points and not scale.expiry.isActive()
                assert redraw.call_count == 3
    finally:
        scale.close()


def test_decode_burst_keeps_latest_rows_when_table_is_full(app):
    window = MainWindow(preview=True)
    try:
        for index in range(300):
            window._add_activity(ActivityRow(NOW, -10, 200 + index, "FT8", f"CQ DL{index}ABC JO31", False, (), ""))
        assert window.activity.rowCount() == len(window.decode_scale.points) == 250
        assert window.activity.item(0, 3).text() == "CQ DL299ABC JO31"
        assert window.activity.item(249, 3).text() == "CQ DL50ABC JO31"
        assert window.activity.horizontalHeader().resizeContentsPrecision() == 0
        assert window.decode_scale.points[0][1] == 250
        assert window.decode_scale.points[-1][1] == 499
    finally:
        window.close()


def test_world_projection_reuses_contours_at_different_scales():
    longitude, latitude = _world_geometries()[0][0][0]
    _world_land_path.cache_clear()
    for viewport in (QRectF(16, 23, 842, 421), QRectF(2, 45, 1360, 680)):
        path = _projected_land_path(viewport)
        first = path.elementAt(0)
        expected = project_equirectangular(latitude, longitude, viewport.width(), viewport.height())
        assert first.x == pytest.approx(viewport.left() + expected.x())
        assert first.y == pytest.approx(viewport.top() + expected.y())
    assert _world_land_path.cache_info().misses == 1


def test_session_map_keeps_selection_across_new_rows_and_rebuilds_on_replacement(app):
    dialog = SessionQsoMapDialog()
    first = SessionQsoMapPoint(NOW, "DL1ABC", "JO31", "20m", "FT8")
    second = SessionQsoMapPoint(NOW, "DL2ABC", "JO31", "20m", "FT8")
    third = SessionQsoMapPoint(NOW, "DL3ABC", "", "40m", "FT8")
    try:
        dialog.set_snapshot("JN18", (first,))
        dialog.table.setCurrentCell(0, 1)
        selected = dialog.table.currentItem()
        dialog.set_snapshot("JN19", (first, second, third))
        assert dialog.table.currentItem() is selected
        assert selected.row() == 2
        assert [dialog.table.item(i, 1).text() for i in range(3)] == ["DL3ABC", "DL2ABC", "DL1ABC"]
        assert list(dialog.map_widget._locations.values()) == [2]
        assert "1 sans locator" in dialog.summary.text()
        dialog.language.choose("en")
        assert "logged" in dialog.summary.text() and dialog.table.currentItem() is selected
        dialog.set_snapshot("JN19", (third,))
        assert not dialog.map_widget._locations
        assert dialog.table.rowCount() == 1 and dialog.table.item(0, 1).text() == "DL3ABC"
        dialog.set_snapshot("JN19", ())
        assert dialog.table.rowCount() == 0
    finally:
        dialog.close()


def test_map_refresh_is_independent_of_repeated_status_and_tx_state(app):
    window = MainWindow(preview=True)
    try:
        window._local_grid = "JN18"
        with patch.object(window, "_refresh_session_qso_map") as refresh:
            for state in ("RX", "TX ENABLED", "TX", "RX"):
                window._show_status(StatusView("14.074000 MHz", "FT8", "-", state, "JN18"))
            refresh.assert_not_called()
            window._show_status(StatusView("14.074000 MHz", "FT8", "-", "RX", "JN19"))
            refresh.assert_called_once_with()
            window._add_session_qso_map_point(SessionQsoMapPoint(NOW, "DL2ABC", "JO31", "20m", "FT8"))
            assert refresh.call_count == 2
    finally:
        window.close()


def test_rare_counts_follow_status_changes_without_rescanning_or_losing_worked_time(app):
    window = MainWindow(preview=True)
    try:
        # The preview already contains illustrative contacts.
        before = window._rare_counts.copy()
        local = NOW.astimezone(timezone(timedelta(hours=2)))
        spot = SimpleNamespace(callsign="dl1abc", band="20M", observed_at=local)
        window._add_rare_mqtt_spot(spot)
        row = window._rare_worked_rows["DL1ABC", "20m"]
        assert window.rare_worked.item(row, 0).text() == "12:00"
        original = window.rare_worked.item(row, 1)
        window._add_rare_mqtt_spot(spot)
        assert window._rare_counts["VU MQTT"] == before["VU MQTT"] + 1
        window._add_unconfirmed_dxcc_mqtt_spot(spot)
        assert window._rare_counts["VU MQTT"] == before["VU MQTT"]
        assert window._rare_counts["DXCC MQTT"] == before["DXCC MQTT"] + 1
        window._add_rare_station_worked("DL1ABC", "20m")
        time_text = window.rare_worked.item(row, 0).text()
        window.language.choose("en")
        spot.observed_at = NOW.replace(minute=37 if time_text != "12:37" else 38)
        window._add_rare_mqtt_spot(spot)
        window._add_unconfirmed_dxcc_mqtt_spot(spot)
        assert window.rare_worked.item(row, 0).text() == time_text
        assert window.rare_worked.item(row, 1) is original
        assert window.rare_worked.item(row, 3).text() == "WORKED"
        assert window._rare_counts["TRAVAILLÉ"] == before["TRAVAILLÉ"] + 1
        assert window._rare_counts["DXCC MQTT"] == before["DXCC MQTT"]
        assert window._rare_counts.total() == window.rare_worked.rowCount()
    finally:
        window.close()
