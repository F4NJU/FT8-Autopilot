import json
import time
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot import station_checks as checks
from wsjtx_autopilot.config import UserSettings
from wsjtx_autopilot.gui.main_window import SettingsDialog
from wsjtx_autopilot.gui.station_tools import DiagnosticDialog
from wsjtx_autopilot.hamlib import HamlibFtx1Controller


def test_radio_probe_only_reads_and_flags_external_report_for_optima(monkeypatch):
    radio = HamlibFtx1Controller("COM5", 38400, 0.25)
    radio._identified = True
    radio.detected_radio_model = "Yaesu FTX-1"
    log = []
    replies = {"f": "14074000", "\\send_raw ; AC;": "AC101;"}
    monkeypatch.setattr(radio, "_command", lambda cmd: log.append(cmd) or replies[cmd])
    runtime = SimpleNamespace(control=SimpleNamespace(armed=False), status=SimpleNamespace(transmitting=False, dial_frequency=14_074_000),
                              config=SimpleNamespace(ftx1_hamlib_enabled=True, ftx1_tuner_path="00"),
                              ftx1_band_drive=SimpleNamespace(cat=radio), _swr_recovery=None)
    rows = checks.radio_checks(runtime, True)
    assert rows["WSJT-X"].level == rows["Hamlib"].level == "ok"
    assert rows["Tuner"].level == "warn" and rows["Tuner"].value == "AC101"
    assert log == list(replies)
    log.clear()
    runtime.control.armed = True
    assert checks.radio_checks(runtime, False)["Hamlib"].level == "idle"
    runtime.control.armed = False
    runtime.status.transmitting = True
    assert checks.radio_checks(runtime, True)["Tuner"].level == "idle"
    assert not log


def test_missing_windows_port_is_diagnostic_only(monkeypatch):
    from serial.tools import list_ports

    radio = SimpleNamespace(port="com6", read_frequency=lambda: None, last_config_error="raw reply")
    rt = SimpleNamespace(control=SimpleNamespace(armed=False), status=SimpleNamespace(transmitting=False, dial_frequency=14074000),
                         config=SimpleNamespace(ftx1_hamlib_enabled=True), ftx1_band_drive=SimpleNamespace(cat=radio),
                         _swr_recovery=None)
    monkeypatch.setattr(checks, "os", SimpleNamespace(name="nt"))
    devices = [SimpleNamespace(device="COM3")]
    monkeypatch.setattr(list_ports, "comports", lambda: devices)
    result = checks.radio_checks(rt, True)
    assert result["Hamlib"].value == "COM6" and "Windows" in result["Hamlib"].message
    devices.append(SimpleNamespace(device="COM6"))
    result = checks.radio_checks(rt, True)
    assert "débit" in result["Hamlib"].message and "raw reply" not in repr(result)
    assert radio.port == "com6"


def test_book_probes_only_send_status_or_read_metadata(monkeypatch):
    s = UserSettings(local_callsign="F4NJU", wavelog_api_url="https://example.test/api/v2",
                     wavelog_api_token="wave-key", autolog_wave_profile=20, autolog_qrz_api_key="qrz-key")
    seen = []

    def read(request):
        seen.append(request)
        if request.full_url == "https://logbook.qrz.com/api":
            assert parse_qs(request.data.decode()) == {"ACTION": ["STATUS"], "KEY": ["qrz-key"]}
            return b"RESULT=OK"
        assert request.get_method() == "GET" and request.get_header("Authorization") == "Bearer wave-key"
        return json.dumps({"data": {
            "token": {"scopes": ["station:read", "qso:write", "confirmation:read"]},
            "station": [{"id": 20, "callsign": "F4NJU"}],
        }[request.full_url.split("/")[-1]]}).encode()

    monkeypatch.setattr(checks, "_read", read)
    assert checks.check_wave(s).level == checks.check_qrz(s).level == "ok"
    assert len(seen) == 3 and all("key" not in request.full_url for request in seen)
    s.local_callsign = "F4ABC"
    assert checks.check_wave(s).level == "warn"
    s.wavelog_api_url = "http://example.test/"
    assert checks.check_wave(s).level == "warn" and len(seen) == 5


@pytest.mark.parametrize("exc", [HTTPError("private", 403, "private", {}, None), TimeoutError("private"),
                                 ValueError("private")])
def test_probe_errors_do_not_echo_keys_or_urls(exc):
    def fail(_settings):
        raise exc

    result = checks.safe_check(fail, UserSettings())
    assert result.level == "warn" and "private" not in repr(result)


def test_tqsl_matches_location_without_executing_or_signing(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    exe = tmp_path / "tqsl.exe"
    exe.touch()
    s = UserSettings(autolog_tqsl_path=str(exe), autolog_location="Home", local_callsign="F4NJU")
    for directory in ("TrustedQSL", ".tqsl"):
        folder = tmp_path / directory
        folder.mkdir()
        (folder / "station_data").write_text('<list><StationData name="Home"><CALL>F4NJU</CALL></StationData></list>')
    assert checks.check_tqsl(s).level == "ok"
    s.autolog_location = "Portable"
    assert checks.check_tqsl(s).level == "warn"


def test_dialog_async_results_language_and_early_close(monkeypatch):
    app = QApplication.instance() or QApplication([])
    parent = SettingsDialog(UserSettings())
    parent.preview()
    assert not parent.diagnostic_button.isEnabled() and not parent.history_button.isEnabled()
    monkeypatch.setattr(checks, "_read", lambda _: b"RESULT=OK")
    dialog = DiagnosticDialog(parent, None, UserSettings(autolog_qrz_api_key="test-key"))
    try:
        dialog.show()
        end = time.monotonic() + 4
        while len(dialog.results) < len(dialog.rows):
            app.processEvents()
            time.sleep(0.005)
            assert time.monotonic() < end
        assert dialog.rows["QRZ"].text() == "Accès au carnet vérifié"
        dialog.language.choose("en")
        assert dialog.rows["QRZ"].text() == "Logbook access verified"
        other = DiagnosticDialog(parent, None, UserSettings())
        other.close()
        other.deleteLater()
        app.processEvents()
        assert QThreadPool.globalInstance().waitForDone(4000)
        app.processEvents()
    finally:
        dialog.close()
        parent.close()


@pytest.mark.parametrize("connected,dial,tx,armed,pending", [
    (False, 14074000, False, False, None),
    (True, 0, False, False, None),
    (True, 14074000, True, False, None),
    (True, 14074000, False, True, None),
    (True, 14074000, False, False, object()),
])
def test_probe_never_opens_cat_without_stable_receive(connected, dial, tx, armed, pending):
    calls = []
    radio = SimpleNamespace(read_frequency=lambda: calls.append("f"))
    runtime = SimpleNamespace(control=SimpleNamespace(armed=armed),
                              status=SimpleNamespace(transmitting=False, dial_frequency=dial, tx_enabled=tx),
                              config=SimpleNamespace(ftx1_hamlib_enabled=True),
                              ftx1_band_drive=SimpleNamespace(cat=radio), _swr_recovery=None,
                              _pending_dial_frequency=pending)
    result = checks.radio_checks(runtime, connected)
    assert not calls and result["Hamlib"].level == "idle"
    assert result["LastTX"].level == "idle"


def test_frequency_mismatch_reports_both_frequencies_and_tuner_independently():
    radio = SimpleNamespace(read_frequency=lambda: 14_090_000, read_tuner_state=lambda: 1, is_ftx1=False)
    runtime = SimpleNamespace(control=SimpleNamespace(armed=False),
                              status=SimpleNamespace(transmitting=False, dial_frequency=14_074_000),
                              config=SimpleNamespace(ftx1_hamlib_enabled=True),
                              ftx1_band_drive=SimpleNamespace(cat=radio), _swr_recovery=None)
    rows = checks.radio_checks(runtime, True)
    assert rows["WSJT-X"].value == "14.074000 MHz"
    assert rows["Hamlib"].level == "warn" and rows["Hamlib"].value == "14.090000 MHz (+16000 Hz)"
    assert rows["Tuner"].level == "ok"


def test_refresh_only_rechecks_radio_and_preserves_delivery_status(monkeypatch):
    from PySide6.QtCore import QObject, Signal

    class Worker(QObject):
        station_checked = Signal(object)
        calls = 0

        def check_station(self):
            self.calls += 1
            self.station_checked.emit({key: checks.Check("idle", "Non vérifié")
                                       for key in ("WSJT-X", "Rotation", "Hamlib", "Tuner", "LastTX")})

    app = QApplication.instance() or QApplication([])
    parent = SettingsDialog(UserSettings())
    worker = Worker()
    probes = []
    monkeypatch.setattr("wsjtx_autopilot.gui.station_tools.check_wave",
                        lambda _: probes.append(1) or checks.Check("ok", "Activé"))
    dialog = DiagnosticDialog(parent, worker, UserSettings(autolog_wave=False))
    try:
        assert QThreadPool.globalInstance().waitForDone(4000)
        app.processEvents()
        dialog.refresh_radio.click()
        app.processEvents()
        assert worker.calls == 2 and probes == [1]
        assert "Envoi auto désactivé" in dialog.rows["Wavelog"].text()
        dialog.language.choose("en")
        assert "Auto-upload disabled" in dialog.rows["Wavelog"].text()
        assert dialog.refresh_radio.text() == "Refresh radio"
    finally:
        dialog.close()
        parent.close()
