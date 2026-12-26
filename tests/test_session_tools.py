"""Session controls, Maidenhead selection and UTC band rotation without hardware."""
from dataclasses import replace
from datetime import timedelta, timezone

import pytest
from test_control import qso_logged
from test_dx_hunt import station
from test_runtime import NOW, decode

from wsjtx_autopilot.config.windows import in_window
from wsjtx_autopilot.engine.dx_hunt import DEFAULT_ORDER, DxHunt
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.runtime import HuntRemoteSpot


@pytest.mark.parametrize("target,grid,matched", [
    ("@JN", "JN29", True), ("@JN29", "jn29xx", True), ("@JN29", "JN28", False),
    ("@JN29", None, False), ("@JN", "JN", False), ("@JN", "JN29XZ", False),
    ("@ZZ", "ZZ23", False), ("@JN", "JN2", False), ("@JN29", "JO29", False),
])
def test_maidenhead_targets_are_explicit(target, grid, matched):
    dx = DxHunt()
    dx.configure(True, target, DEFAULT_ORDER)
    assert dx.priority("F5ABC", grid) == ((6, "grid") if matched else (0, ""))
    assert dx.priority("JA1XYZ") == (0, "")
    dx.paused = True
    assert dx.priority("F5ABC", grid) == (0, "")


def test_grid_priority_and_remote_transmitter_only():
    app = station()
    app.engine.dx.configure(True, "@IM66", DEFAULT_ORDER)
    spot = HuntRemoteSpot("EA7CTA", "40m", NOW, 7074123, receiver_grid="IM66")
    assert not app.note_dx_spot(spot, NOW)
    assert app.note_dx_spot(replace(spot, transmitter_grid="IM66AB"), NOW)
    assert not app.control.actions
    app.engine.dx.clear_watch()
    app.handle(decode("CQ DL1ABC JO60", 10, 1000), NOW)
    app.handle(decode("CQ EA7CTA IM66", -22, 1050), NOW)
    assert app.handle(None, NOW + timedelta(seconds=2)).station == "EA7CTA"
    assert app.engine.dx.notice[2] == "grid"


@pytest.mark.parametrize("active,direct", [(False, False), (True, False), (False, True), (True, True)])
def test_session_priority_works_without_hunt_and_never_steals_direct(active, direct):
    app = station()
    app.engine.dx.active = active
    app.engine.session_priority = "DL1ABC"
    app.handle(decode("CQ DL1ABC JO60", -20, 1000), NOW)
    app.handle(decode("CQ EA7CTA IM66", 9, 1050), NOW)
    if direct:
        app.handle(decode("F4NJU ON4ABC -12", -22, 1200), NOW)
    assert app.handle(None, NOW + timedelta(seconds=2)).station == ("ON4ABC" if direct else "DL1ABC")
    assert app.engine.dx.targets == {"EA7CTA"}


def test_session_priority_expires_on_own_log_and_disarm():
    app = station()
    app.engine.session_priority = "DL1ABC"
    for packet in (qso_logged("EA7CTA"), qso_logged("DL1ABC", "other")):
        app.handle(packet, NOW)
        assert app.engine.session_priority == "DL1ABC"
    app.handle(qso_logged("DL1ABC"), NOW)
    assert not app.engine.session_priority
    app.engine.session_priority = "DL1ABC"
    app._disarm_control("operator", "test")
    assert not app.engine.session_priority and app.engine.dx.targets == {"EA7CTA"}


def test_stopping_idle_never_starts_queued_call():
    app = station()
    app.control.disarm = lambda reason: setattr(app.control, "armed", False)
    app.handle(decode("CQ DL1ABC JO60", 8, 1000), NOW)
    app.request_stop_after_qso()
    assert not app.control.armed and not app.stop_after_qso
    assert not app.handle(None, NOW + timedelta(seconds=2))
    assert not app.control.actions


def test_finish_contact_holds_direct_caller_and_rotation_then_disarms():
    app = station(forced_band_hopping_enabled=True, forced_band_hop_bands=("20m", "40m"))
    from wsjtx_autopilot.engine.models import ActionOutcome
    app.control.disarm = lambda reason: setattr(app.control, "armed", False)
    app.control.outcome = ActionOutcome.SENT
    app.handle(decode("CQ EA7CTA IM66", -5, 1000), NOW)
    assert app.handle(None, NOW + timedelta(seconds=2)).station == "EA7CTA"
    app._forced_band_hop_pending_band = "40m"
    app.request_stop_after_qso()
    assert app.control.armed and app.stop_after_qso
    app.handle(decode("F4NJU DL1ABC -10", -3, 900), NOW + timedelta(seconds=2.1))
    assert app.engine.state.session.remote_callsign == "EA7CTA"
    app.handle(qso_logged("EA7CTA"), NOW + timedelta(seconds=2.2))
    assert not app.control.armed and not app.stop_after_qso
    assert not app._pending_dial_frequency and len(app.control.actions) == 1


@pytest.mark.parametrize("minute,open_now", [(479, False), (480, True), (1079, True), (1080, False)])
def test_utc_boundaries_and_midnight(minute, open_now):
    t = NOW.replace(hour=minute // 60, minute=minute % 60, second=0, microsecond=0).astimezone(timezone(timedelta(hours=2)))
    assert in_window("08:00-18:00", t) == open_now
    assert in_window("18:00-08:00", t) != open_now
    assert not in_window("12:00-12:00", t)
    assert not in_window("25:10-06:00", t)


def scheduled(windows, **options):
    return station(forced_band_hopping_enabled=True, forced_band_hop_interval_minutes=30,
                   forced_band_hop_bands=("20m", "40m"), rotation_windows=windows, **options)


def test_closed_windows_block_calls_and_spots_until_next_opening():
    app = scheduled({"20m": "13:00-14:00", "40m": "16:00-08:00"})
    assert app.note_dx_spot(HuntRemoteSpot("EA7CTA", "40m", NOW, 7074123), NOW)
    app.handle(decode("CQ EA7CTA IM66", 5, 1100), NOW)
    app.handle(decode("F4NJU ON4ABC -12", -10, 1250), NOW)
    app.handle(None, NOW + timedelta(seconds=2))
    assert not app.control.actions and not app._pending_dial_frequency
    assert app.rotation_status(NOW)[0] == ("20m", 14_074_000)
    assert app.rotation_status(NOW)[1][1] == "13:00"
    app.handle(None, NOW + timedelta(hours=1))
    assert not app.control.actions and not app._pending_dial_frequency
    assert app.control.armed
    app.handle(decode("CQ EA7CTA IM66", 5, 1100), NOW + timedelta(hours=1, seconds=2))
    assert app.handle(None, NOW + timedelta(hours=1, seconds=4)).station == "EA7CTA"


def test_window_end_during_contact_waits_then_switches():
    app = scheduled({"20m": "08:00-12:01", "40m": "12:01-08:00"})
    start = NOW + timedelta(seconds=60)
    app.engine.state.session.state = QsoState.QSO_ACTIVE
    app.engine.state.session.last_activity = start
    app.handle(None, start)
    assert app._pending_dial_frequency is None
    app.engine.state.reset()
    app.handle(None, start + timedelta(seconds=1))
    assert app._pending_dial_frequency.band == "40m"


def test_overlap_keeps_order_and_exclusions():
    app = scheduled({"20m": "08:00-18:00", "40m": "11:00-16:00"})
    assert app._forced_band_hop_bands() == ("20m", "40m")
    app._swr_excluded_bands.add("40m")
    assert app._forced_band_hop_bands() == ("20m",)
    app.handle(None, NOW + timedelta(hours=7))
    assert not app._pending_dial_frequency and app.control.armed
    assert app.rotation_status(NOW + timedelta(hours=7))[0] == ("20m", 14_074_000)


def test_stop_preserves_final_tx_and_ignores_new_callers():
    from test_control import ENDPOINT, FakeTransport, control_runtime, runtime_decode, runtime_status, waiting_final_tx
    from test_control import NOW as start

    transport = FakeTransport()
    app = control_runtime(transport, stale_seconds=60)
    waiting_final_tx(app, "DL5WP")
    app.request_stop_after_qso()
    sent = len(transport.sent)
    app.handle(runtime_decode("CQ F1IQH JN27", ENDPOINT, df=1079), start + timedelta(seconds=3), ENDPOINT)
    transmitting = runtime_status("DL5WP", tx_enabled=True, transmitting=True, tx_message="DL5WP F4NJU 73", tx_df=795)
    app.handle(transmitting, start + timedelta(seconds=4), ENDPOINT)
    app.handle(qso_logged("DL5WP"), start + timedelta(seconds=5), ENDPOINT)
    assert app.control.armed and app.stop_after_qso
    app.handle(runtime_status("DL5WP", tx_enabled=False, transmitting=False, tx_df=795), start + timedelta(seconds=18), ENDPOINT)
    app.handle(None, start + timedelta(seconds=90), ENDPOINT)
    assert not app.control.armed and len(transport.sent) == sent


def test_window_editor_and_session_buttons(tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint, QTime
    from PySide6.QtWidgets import QApplication

    from wsjtx_autopilot.config import UserSettings
    from wsjtx_autopilot.gui.main_window import MainWindow, SettingsDialog

    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr("wsjtx_autopilot.gui.main_window.list_supported_radios", lambda *_: [])
    qt = QApplication.instance() or QApplication([])
    ui = MainWindow(preview=True)
    prefs = SettingsDialog(UserSettings(forced_band_hopping_enabled=True, forced_band_hop_bands=["20m", "40m"]), ui)
    try:
        times = prefs.rotation_windows
        times.limited.click()
        times.band.setCurrentText("40m")
        assert not times.limited.isChecked()
        times.limited.click()
        times.start.setTime(QTime(18, 0))
        times.end.setTime(QTime(8, 0))
        assert prefs.settings().rotation_windows == {"20m": "08:00-18:00", "40m": "18:00-08:00"}
        prefs.forced_band_bands.setText("40m")
        assert prefs.settings().rotation_windows == {"40m": "18:00-08:00"}
        ui._show_armed(True)
        assert not ui.stop_after_button.isHidden() and ui.start_row.isHidden()
        changes = []
        ui.stop_after_requested.connect(changes.append)
        ui.stop_after_button.click()
        ui._show_session_actions("F5ABC", True)
        ui.stop_after_button.click()
        assert changes == [True, False]
        assert "F5ABC" in ui.priority_chip.text()
        from PySide6.QtWidgets import QMenu

        from wsjtx_autopilot.engine.parser import parse_ft8_message
        selected = []
        ui.priority_requested.connect(selected.append)
        expected = parse_ft8_message(ui.activity.item(0, 3).text()).sender
        ui._activity_priority_menu(QPoint(2, 2))
        menu = ui.activity.findChild(QMenu)
        ui.activity.insertRow(0)
        menu.actions()[0].trigger()
        menu.close()
        ui.priority_chip.click()
        assert selected == [expected, ""]
        ui._show_armed(False)
        assert ui.stop_after_button.isHidden() and not ui.start_row.isHidden()
    finally:
        prefs.close()
        ui.close()
        qt.processEvents()


def test_missing_profile_cannot_open_an_unsupervised_band():
    from test_ftx1 import FakeHamlibCat

    from wsjtx_autopilot.ftx1 import FTX1BandDriveController

    app = scheduled({"20m": "08:00-11:00", "40m": "11:00-17:00"}, ftx1_auto_apply_band_profiles=True)
    cat = FakeHamlibCat()
    app.ftx1_band_drive = FTX1BandDriveController(cat, {"20m": {"tx_audio_attenuation": 45}})
    app.handle(decode("CQ EA7CTA IM66", 5, 1100), NOW)
    app.handle(None, NOW + timedelta(seconds=2))
    assert not app.control.actions and not cat.frequency_requests and app.control.armed


def test_window_opening_waits_in_rx_without_repeated_clears(monkeypatch):
    app = scheduled({"20m": "14:00-19:00", "40m": "12:01-14:00"})
    app._waiting_window = False
    invalidations = []
    monkeypatch.setattr(app.engine, "invalidate_instance_decodes", invalidations.append)
    for i in range(60):
        app.handle(None, NOW + timedelta(seconds=i))
    assert invalidations == ["WSJT-X"]
    app.handle(None, NOW + timedelta(minutes=1))
    assert app._pending_dial_frequency.band == "40m"


def test_stop_cancel_and_failed_attempt():
    from test_control import NOW as start
    from test_control import FakeTransport, control_runtime, waiting_final_tx

    transport = FakeTransport()
    app = control_runtime(transport, stale_seconds=60)
    waiting_final_tx(app, "DL5WP")
    app.request_stop_after_qso()
    app.request_stop_after_qso(False)
    assert app.control.armed and not app.stop_after_qso
    app.request_stop_after_qso()
    app.handle(None, start + timedelta(minutes=5))
    assert not app.control.armed and not app.stop_after_qso


def test_settings_before_windows_still_restore(tmp_path, monkeypatch):
    import json

    from wsjtx_autopilot.config import UserSettings, backup

    monkeypatch.setattr(backup, "_unprotect", lambda data: data)
    old = json.loads(backup._payload(UserSettings(dx_targets="TM*"), "en"))
    del old["settings"]["rotation_windows"]
    path = tmp_path / "old.ft8backup"
    path.write_bytes(backup._HEADER + json.dumps(old, sort_keys=True).encode())
    settings, language = backup.read_backup(path)
    assert settings.rotation_windows == {} and settings.dx_targets == "TM*" and language == "en"


def test_multiple_session_priorities_order_and_removal():
    app = station()
    for call in ("DL1ABC", "EA7CTA", "ON4ABC"):
        app.engine.toggle_priority(call)
    app.engine.toggle_priority("ON4ABC")
    assert app.engine.session_priorities == ["DL1ABC", "EA7CTA"]
    app.handle(decode("CQ EA7CTA IM66", 9, 1050), NOW)
    app.handle(decode("CQ DL1ABC JO60", -20, 1000), NOW)
    assert app.handle(None, NOW + timedelta(seconds=2)).station == "DL1ABC"
    app.handle(qso_logged("DL1ABC"), NOW + timedelta(seconds=3))
    assert app.engine.session_priorities == ["EA7CTA"]
    app._disarm_control("operator", "test")
    assert app.engine.session_priorities == []
