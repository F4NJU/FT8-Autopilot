import json
import socket
import sqlite3
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox

from wsjtx_autopilot import logbooks
from wsjtx_autopilot.config import SettingsStore, UserSettings
from wsjtx_autopilot.gui.language import Language
from wsjtx_autopilot.gui.logbook_queue import DeliveryJob, LogbookQueue, Outbox
from wsjtx_autopilot.gui.main_window import MainWindow, SettingsDialog
from wsjtx_autopilot.gui.station_tools import HistoryDialog
from wsjtx_autopilot.gui.window_frame import Prompt
from wsjtx_autopilot.gui.worker import BackendWorker
from wsjtx_autopilot.logging_setup import sanitize
from wsjtx_autopilot.wsjtx.listener import ReceivedPacket
from wsjtx_autopilot.wsjtx.models import PacketHeader, QsoLoggedPacket

START = datetime(2026, 12, 21, 0, 59, 45, tzinfo=timezone(timedelta(hours=1)))
QSO = QsoLoggedPacket(
    PacketHeader(3, 5, "WSJT-X"), START + timedelta(seconds=45), "DL1ABC", "JO61", 14075123, "FT8",
    "+02", "-12", "10", "Café <EOR>\n", "Jörg", START, "F4NJU", "F4NJU", "JN29", "", "", "",
)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def drain(app, queue):
    end = time.monotonic() + 4
    while queue.active or queue.timer.isActive():
        app.processEvents()
        time.sleep(0.005)
        assert time.monotonic() < end


def test_adif_utc_midnight_power_reports_and_ft4():
    key, adi = logbooks.record(QSO, "f4nju")
    assert key == "F4NJU|DL1ABC|20261220235945|20m|FT8"
    assert "<QSO_DATE:8>20261220<TIME_ON:6>235945<QSO_DATE_OFF:8>20261221<TIME_OFF:6>000030" in adi
    assert "<BAND:3>20m<FREQ:9>14.075123<MODE:3>FT8" in adi
    assert "<RST_SENT:3>+02<RST_RCVD:3>-12" in adi
    assert "<TX_PWR:2>10<NAME:4>Jorg" in adi
    assert adi.isascii() and adi.count("<EOR>") == 1
    assert "<MODE:4>MFSK<SUBMODE:3>FT4" in logbooks.record(replace(QSO, mode="FT4"), "F4NJU")[1]


@pytest.mark.parametrize("changes", [
    {"my_call": ""}, {"my_call": "F0XXX"}, {"dx_call": ""}, {"tx_frequency": 0},
    {"time_off": START - timedelta(seconds=10)}, {"dx_call": "DL1<EOR>"},
])
def test_bad_or_foreign_qso_never_reaches_a_logbook(changes):
    with pytest.raises(ValueError):
        logbooks.record(replace(QSO, **changes), "F4NJU")


def test_online_requests_and_responses_do_not_overwrite_or_expose_keys():
    s = UserSettings(autolog_qrz=True, autolog_qrz_api_key="secret+key&", autolog_wave=True,
                     wavelog_api_url="https://example.test/radio/index.php/api/v2", wavelog_api_token="private",
                     autolog_wave_profile=7)
    assert logbooks.validate(s) is None
    qrz, wave = logbooks.destinations(s)
    adi = logbooks.record(QSO, s.local_callsign)[1]
    with patch.object(logbooks, "build_opener") as build:
        send = build.return_value.open
        send.side_effect = [
            BytesIO(b"RESULT=OK&COUNT=1&LOGID=38"), BytesIO(b"RESULT=FAIL&REASON=duplicate"),
            BytesIO(b"RESULT=AUTH"), BytesIO(b'{"data":{"imported":1,"skipped":0}}'),
            BytesIO(b'{"data":{"imported":0,"skipped":1}}'), BytesIO(b"not-json"), TimeoutError("private"),
        ]
        assert logbooks.deliver(qrz, adi) == "ok"
        request = send.call_args.args[0]
        assert request.full_url == "https://logbook.qrz.com/api"
        assert request.get_method() == "POST" and request.get_header("User-agent").startswith("FT8-AutoPilot/")
        assert parse_qs(request.data.decode()) == {"ACTION": ["INSERT"], "ADIF": [adi], "KEY": ["secret+key&"]}
        assert logbooks.deliver(qrz, adi) == "rejected"
        assert logbooks.deliver(qrz, adi) == "auth"
        assert logbooks.deliver(wave, adi) == "ok"
        request = send.call_args.args[0]
        assert request.full_url == "https://example.test/radio/index.php/api/v2/qso"
        assert request.get_header("Authorization") == "Bearer private"
        assert json.loads(request.data) == {"station_profile_id": 7, "import_type": "adif", "adif": adi}
        assert logbooks.deliver(wave, adi) == "duplicate"
        assert logbooks.deliver(wave, adi) == "invalid"
        assert logbooks.deliver(wave, adi) == "offline"
    assert "private" not in repr(wave) and "secret+key" not in repr(qrz)
    assert "private" not in str(sanitize(s)) and "secret+key" not in str(sanitize(s))
    assert logbooks._NoRedirect().redirect_request(None, None, 307, "", {}, "https://example.test") is None


@pytest.mark.parametrize("code", [408, 429, 500, 503])
def test_wavelog_transient_error_leaves_upload_unconfirmed(code):
    wave = logbooks.Destination("wave", "https://example.test/api/v2/qso", "secret", "7")
    with patch.object(logbooks, "build_opener") as build:
        send = build.return_value.open
        send.side_effect = HTTPError(wave.address, code, "temporary", {}, None)
        assert logbooks.deliver(wave, logbooks.record(QSO, "F4NJU")[1]) == "offline"
        assert send.call_count == 1


def test_log4om_loopback_sends_a_single_adif_record():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(2)
        dest = logbooks.Destination("udp", str(receiver.getsockname()[1]))
        adi = logbooks.record(QSO, "F4NJU")[1]
        assert logbooks.deliver(dest, adi) == "sent"
        assert receiver.recv(8192) == adi.encode("ascii")


def test_tqsl_uses_selected_location_and_no_cleartext_password(tmp_path, monkeypatch):
    # No TQSL process, private certificate or network is used.
    monkeypatch.setattr(logbooks.tempfile, "tempdir", str(tmp_path))
    adi = logbooks.record(QSO, "F4NJU")[1]
    target = logbooks.Destination("lotw", "C:/Program Files/TrustedQSL/tqsl.exe", profile="Home QTH")
    paths = []

    def run(args, **kwargs):
        assert args[:-1] == [target.address, "-d", "-u", "-a", "compliant", "-x", "-l", "Home QTH"]
        paths.append(Path(args[-1]))
        assert paths[-1].read_text().strip() == adi
        assert kwargs["timeout"] and not kwargs.get("shell")
        return SimpleNamespace(returncode=0)

    with patch.object(logbooks.subprocess, "run", run):
        assert logbooks.deliver(target, adi) == "ok"
    assert not paths[0].exists()


@pytest.mark.parametrize(("code", "result"), [(2, "rejected"), (3, "offline"), (8, "skipped"), (11, "offline")])
def test_tqsl_status_distinguishes_connection_and_rejection(tmp_path, monkeypatch, code, result):
    monkeypatch.setattr(logbooks.tempfile, "tempdir", str(tmp_path))
    target = logbooks.Destination("lotw", "tqsl.exe", profile="Home")
    with patch.object(logbooks.subprocess, "run", return_value=SimpleNamespace(returncode=code)):
        assert logbooks.deliver(target, logbooks.record(QSO, "F4NJU")[1]) == result


def test_log_settings_validation_and_windows_secret_storage(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    s = UserSettings()
    assert not logbooks.destinations(s)
    assert logbooks.validate(replace(s, autolog_udp=True, autolog_udp_port=s.udp_port))[0] == "autolog_udp_port"
    for url in ("http://example.test", "https://user:pw@example.test", "https://[bad", ""):
        assert logbooks.validate(replace(s, autolog_wave=True, wavelog_api_url=url))[0] == "wavelog_api_url"
    assert logbooks.validate(replace(s, autolog_adif=True, autolog_adif_path=str(tmp_path / "wsjtx_log.adi")))
    s.autolog_qrz = True
    s.autolog_qrz_api_key = "private-qrZ"
    s.wavelog_api_token = "private-wave"
    store.save(s)
    assert store.load() == s
    if sys.platform == "win32":
        assert "private-" not in store.path.read_text()
    store.path.write_text('{"autolog_qrz":"false", "autolog_qrz_api_key":"dpapi:broken"}')
    assert not store.load().autolog_qrz and not store.load().autolog_qrz_api_key


def test_queue_restarts_without_replay_or_sending_to_another_account(tmp_path):
    db = tmp_path / "queue.sqlite"
    key, adi = logbooks.record(QSO, "F4NJU")
    old = logbooks.Destination("qrz", "https://example.test", "private-key")
    new = replace(old, token="other")
    original, changed = old.identity("F4NJU"), new.identity("F4NJU")
    out = Outbox(db)
    out.enqueue([original, "adif"], key, adi)
    out = Outbox(db)
    assert not out.take([changed])
    first = out.take([original])
    assert first == DeliveryJob(original, key, 1, adi)
    assert not out.take([original])
    assert out.finish(first, "offline")
    local = out.take(["adif"])
    assert local == DeliveryJob("adif", key, 1, adi)
    assert out.finish(local, "ok")
    out.enqueue([original, "adif"], key, adi)
    assert not out.take([original, "adif"])
    assert out.failures([changed], retry=True) == 0
    assert out.failures([original], retry=True) == 1
    retry = out.take([original])
    assert retry == DeliveryJob(original, key, 2, adi)
    assert out.finish(retry, "ok")
    assert not out.take([original, "adif"])
    assert b"private-key" not in db.read_bytes()


def test_only_new_local_qsos_are_delivered_and_failure_is_independent(tmp_path, app):
    queue = LogbookQueue(tmp_path / "out.sqlite", Language())
    settings = UserSettings(autolog_adif=True, autolog_adif_path=str(tmp_path / "out.adi"),
                            autolog_qrz=True, autolog_qrz_api_key="not-real")
    queue.configure(UserSettings())
    queue.received(QSO, "127.0.0.1")
    assert not queue.outbox.path.exists()
    queue.configure(settings)
    queue.received(QSO, "192.0.2.15")
    queue.received(replace(QSO, my_call="OTHER"), "127.0.0.1")
    with patch.object(logbooks, "_post", side_effect=["offline", "ok"]) as post:
        queue.received(QSO, "127.0.0.1")
        queue.received(QSO, "127.0.0.1")
        drain(app, queue)
        assert post.call_count == queue.failure_count == 1
        assert "non confirmé" in queue.summary()
        queue.language.choose("en")
        assert "unconfirmed" in queue.summary()
        queue.retry()
        drain(app, queue)
        assert post.call_count == 2 and queue.failure_count == 0
    assert (tmp_path / "out.adi").read_text().count("<EOR>") == 1
    assert queue.stop()


def test_preferences_validate_credentials_and_retranslate(app):
    dialog = SettingsDialog(UserSettings())
    dialog.show_page("journal")
    dialog.show()
    try:
        assert dialog.autolog_qrz_api_key.isHidden()
        dialog.autolog_qrz.click()
        with patch.object(Prompt, "warning") as warn:
            assert not dialog._apply()
            assert warn.called
        dialog.autolog_qrz_api_key.setText("not-real")
        assert dialog.autolog_qrz_api_key.echoMode() == QLineEdit.EchoMode.Password
        s = dialog.settings()
        dialog.language.choose("en")
        assert dialog.settings() == s and dialog.autolog_adif.text() == "Separate ADIF file"
        assert dialog._apply()
    finally:
        dialog.close()


def test_worker_to_file_without_radio_restart_or_duplicate(tmp_path, monkeypatch, app):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(BackendWorker, "start", lambda self: None)
    for name in ("_refresh_special_calls", "_start_pskreporter_mqtt", "_refresh_space_weather", "_check_for_updates"):
        monkeypatch.setattr(MainWindow, name, lambda self: None)
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, discord_presence_enabled=False))
    main = MainWindow(store)
    restarts = []
    main.apply_settings_requested.connect(restarts.append)
    path = tmp_path / "output.adi"
    try:
        main._apply_settings(replace(main._settings, autolog_adif=True, autolog_adif_path=str(path)))
        assert not restarts
        source = BackendWorker(UserSettings(udp_port=0, discord_presence_enabled=False,
                                            launch_wsjtx_with_autopilot=False, sync_adif_on_startup=False))
        source.logbook_qso.connect(main.logbooks.received)
        source._open_backend()
        try:
            for _ in range(2):
                packet = ReceivedPacket(QSO, ("127.0.0.1", 2222))
                source._publish_runtime_state(packet, START)
        finally:
            source._close_backend()
        drain(app, main.logbooks)
        assert path.read_text().count("<EOR>") == 1
        assert main.logbooks.summary().startswith("ADIF DL1ABC")
    finally:
        main.close()
        app.processEvents()


def test_missing_tqsl_does_not_block_another_logbook(tmp_path, app):
    queue = LogbookQueue(tmp_path / "out.sqlite", Language())
    queue.configure(UserSettings(autolog_lotw=True, autolog_adif=True, autolog_adif_path=str(tmp_path / "other.adi")))
    queue.received(QSO, "127.0.0.1")
    drain(app, queue)
    assert (tmp_path / "other.adi").read_text().endswith("<EOR>\n")
    assert queue.stop()


def test_radio_profile_write_preserves_logbook_configuration(tmp_path, monkeypatch, app):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    backend = BackendWorker(UserSettings())
    store = SettingsStore()
    store.save(UserSettings(autolog_qrz=True, autolog_qrz_api_key="new-key"))
    backend._persist_ftx1_band_profiles({"20m": {"tx_audio_attenuation": 25}})
    assert store.load().autolog_qrz_api_key == "new-key"


def test_history_migrates_old_queue_and_retries_only_selected_contact(tmp_path, app):
    path = tmp_path / "legacy.sqlite"
    settings = UserSettings(local_callsign="F4NJU", autolog_qrz=True, autolog_qrz_api_key="private")
    dest, = logbooks.destinations(settings)
    target = dest.identity("F4NJU")
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE jobs(target TEXT,contact TEXT,adif TEXT,state TEXT DEFAULT 'pending',
                    updated INTEGER DEFAULT 0, PRIMARY KEY(target,contact))''')
        for call in ("DL1ABC", "EA1ABC"):
            key, adif = logbooks.record(replace(QSO, dx_call=call), "F4NJU")
            db.execute("INSERT INTO jobs VALUES (?,?,?,'failed',0)", (target, key, adif))
    queue = LogbookQueue(path, Language())
    queue.configure(settings)
    drain(app, queue)
    parent = SettingsDialog(settings)
    dialog = HistoryDialog(parent, queue)
    try:
        dialog.show()
        app.processEvents()
        assert dialog.table.rowCount() == 2 and not dialog.retry.isEnabled()
        assert dialog.table.item(0, 3).text() == "QRZ"
        dialog.table.selectRow(0)
        assert dialog.retry.isEnabled()
        with patch.object(Prompt, "question", return_value=QMessageBox.StandardButton.Cancel):
            dialog.retry.click()
        assert queue.failure_count == 2
        with patch.object(Prompt, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch.object(logbooks, "deliver", return_value="ok") as deliver:
            dialog.retry.click()
            drain(app, queue)
            deliver.assert_called_once_with(dest, adif)
        assert not dialog.retry.isEnabled() and queue.failure_count == 1
        assert not queue.outbox.retry_one(target, key)
        dialog.language.choose("en")
        assert dialog.table.item(0, 4).text() == "logged"
        dialog.filter.click()
        assert dialog.table.rowCount() == 1 and dialog.table.item(0, 1).text() == "DL1ABC"
        queue.configure(replace(settings, autolog_qrz_api_key="changed"))
        dialog.table.selectRow(0)
        assert not dialog.retry.isEnabled()
        assert not queue.outbox.history(queue.targets, "OTHER")
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT adif,result FROM jobs WHERE state='done'").fetchone() == (None, "ok")
    finally:
        dialog.close()
        parent.close()
        queue.stop()


def test_history_pagination_and_interrupted_delivery_after_restart(tmp_path, app):
    settings = UserSettings(local_callsign="F4NJU", autolog_qrz=True, autolog_qrz_api_key="my-key")
    queue = LogbookQueue(tmp_path / "jobs.db", Language())
    queue.configure(settings)
    queue.timer.stop()
    target, = queue.targets
    for i in range(52):
        key, adif = logbooks.record(replace(QSO, dx_call=f"F{i}ABC"), "F4NJU")
        queue.outbox.enqueue(queue.targets, key, adif)
    key = queue.outbox.take(queue.targets).key
    resumed = Outbox(queue.outbox.path)
    assert not resumed.retry_one(target, key)
    with resumed.connect() as db:
        db.execute("UPDATE jobs SET updated=0 WHERE contact=?", (key,))
    failures = resumed.history(queue.targets, "F4NJU", failed=True)
    assert len(failures) == 1 and failures[0].state == "interrupted" and failures[0].retryable
    assert resumed.retry_one(target, key) and not resumed.retry_one(target, key)
    parent = SettingsDialog(settings)
    dialog = HistoryDialog(parent, queue)
    try:
        assert dialog.table.rowCount() == 50 and dialog.next.isEnabled()
        dialog.next.click()
        assert dialog.table.rowCount() == 2 and dialog.previous.isEnabled()
        dialog.previous.click()
        assert dialog.table.rowCount() == 50
    finally:
        dialog.close()
        parent.close()
        queue.stop()
