from dataclasses import replace
from datetime import datetime, timedelta, timezone
from time import monotonic, sleep
from unittest.mock import Mock
from urllib.parse import parse_qs

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from wsjtx_autopilot import logbooks
from wsjtx_autopilot.config import AppConfig, UserSettings
from wsjtx_autopilot.engine.dxcc import PrefixDxccResolver
from wsjtx_autopilot.gui import operating_tools
from wsjtx_autopilot.gui.language import Language
from wsjtx_autopilot.gui.logbook_queue import LogbookQueue, Outbox
from wsjtx_autopilot.runtime import AutopilotRuntime, WsjtxStatus
from wsjtx_autopilot.station_history import StationHistory
from wsjtx_autopilot.wavelog import reconcile
from wsjtx_autopilot.worked.contacts import parse_contact, read_contacts

NOW = datetime(2026, 12, 21, 12, 15, tzinfo=timezone.utc)
BANDS = ("20m", "40m", "15m")


def contact(call="DL1ABC", day="20261220", at="121500", freq="14.075", mode="FT8"):
    return parse_contact(dict(CALL=call, STATION_CALLSIGN="F4NJU", QSO_DATE=day, TIME_ON=at,
                              GRIDSQUARE="JO61", MY_GRIDSQUARE="JN29", FREQ=freq, MODE=mode), "F4NJU")


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "wsjtx_log.adi"
    path.write_text(contact().adif, encoding="utf-8")
    return UserSettings(local_callsign="F4NJU", wsjtx_log_path=str(path), wavelog_api_token="test",
                        wavelog_api_url="https://example.test/index.php/api/v2")


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_adif_station_filter_midnight_and_literal_tags(tmp_path):
    path = tmp_path / "local.adi"
    one = contact(at="235945", mode="FT4")
    raw = one.adif.replace("<QSO_DATE_OFF:8>20261220<TIME_OFF:6>235945", "<TIME_OFF:4>0001")
    raw = raw.replace("<EOR>", "<COMMENT:5><EOR><EOR>")
    path.write_text("test<EOH>" + raw * 2 + raw.replace("F4NJU", "F0XXX") +
                    raw.replace("235945", "246001") + raw.replace("20m", "40m") +
                    contact("F1ABC").adif[:-5], encoding="utf-8")
    items, skipped = read_contacts(path, "f4nju", NOW - timedelta(days=2), NOW)
    assert len(items) == 1 and skipped == 3
    assert items[0].key == one.key
    assert items[0].packet.time_off == datetime(2026, 12, 21, 0, 1, tzinfo=timezone.utc)


def wave_row(uid=1, **changes):
    return dict(id=uid, station_id=20, call="DL1ABC", mode="FT8", band="20m",
                qso_date="2026-12-20 12:15:00") | changes


def fake_api(monkeypatch, pages, *, scopes=("*",), profiles=(20,), total=None):
    queries = []
    def get(settings, endpoint):
        if endpoint == "token":
            return {"data": {"scopes": scopes}}
        if endpoint == "station":
            return {"data": [{"id": n, "callsign": "F4NJU"} for n in profiles]}
        assert endpoint.startswith("qso?")
        query = parse_qs(endpoint.split("?")[1])
        queries.append(query)
        page = int(query["page"][0])
        rows = pages[page-1]
        return dict(data=rows, meta=dict(page=page, total=sum(map(len, pages)) if total is None else total,
                                         count=len(rows), has_more=page < len(pages)))
    monkeypatch.setattr(reconcile, "_get", get)
    return queries


def test_paginated_read_only_comparison_filters_near_matches_and_local_repeats(settings, monkeypatch):
    from pathlib import Path
    records = [contact(), contact("EA1ABC", at="235945"), contact("K1ABC", at="132000"),
               contact("K1ABC", at="132100"), contact("G1ABC", at="110000", mode="FT4")]
    Path(settings.wsjtx_log_path).write_text("".join(c.adif for c in records), encoding="utf-8")
    queries = fake_api(monkeypatch, [[wave_row(), wave_row(2, call="EA1ABC", qso_date="2026-12-21 00:01:45")],
                                     [wave_row(3, call="G1ABC", mode="MFSK", qso_date="2026-12-20 11:00:00")]],
                       scopes=("station:read", "qso:read"))
    result = reconcile.compare(settings, 7, now=NOW)
    assert result.profile == 20 and not result.can_write
    assert result.matched == 1 and result.uncertain == 3
    assert [c.key for c in result.missing] == [records[3].key]
    assert len(queries) == 2 and queries[1]["station_id"] == ["20"]
    assert queries[1]["qso_until"] == ["2026-12-21"]
    assert not settings.autolog_wave and not settings.autolog_wave_profile


@pytest.mark.parametrize("pages,options", [
    ([[wave_row()]], {"total": 2}), ([[wave_row()], [wave_row()]], {}),
    ([[wave_row(station_id=19)]], {}), ([[wave_row(station_callsign="DL9XYZ")]], {}),
    ([[]], {"scopes": ("qso:write",)}), ([[]], {"profiles": (19, 20)}),
])
def test_incomplete_or_wrong_profile_never_proposes_upload(settings, monkeypatch, pages, options):
    fake_api(monkeypatch, pages, **options)
    with pytest.raises(reconcile.ComparisonError):
        reconcile.compare(settings, 7, now=NOW)


def test_explicit_profile_empty_remote_and_cancellation(monkeypatch, settings):
    fake_api(monkeypatch, [[]], profiles=(19, 20))
    s = replace(settings, autolog_wave_profile=20)
    result = reconcile.compare(s, 7, now=NOW)
    assert result.can_write and result.missing[0].key == contact().key
    with pytest.raises(reconcile.ComparisonError):
        reconcile.compare(s, 7, now=NOW, cancelled=lambda: True)


def drain(app, predicate):
    until = monotonic() + 4
    while predicate():
        app.processEvents()
        sleep(0.005)
        assert monotonic() < until


@pytest.mark.parametrize("change", ["unchanged", "already_logged", "different_adif", "profile", "readonly"])
def test_confirm_rechecks_only_checked_rows(app, settings, monkeypatch, change):
    parent = QWidget()
    parent.language = Language()
    queue = Mock()
    queue.recover_wave.side_effect = lambda dest, contacts: len(contacts)
    d = operating_tools.CatchUpDialog(parent, settings, queue)
    first, second = contact(), contact("EA1ABC")
    initial = reconcile.Comparison(20, [first, second], 0, 0, 0, True)
    new = {"already_logged": replace(initial, missing=[second]),
           "different_adif": replace(initial, missing=[replace(first, adif="changed"), second]),
           "profile": replace(initial, profile=21), "readonly": replace(initial, can_write=False)}.get(change, initial)
    monkeypatch.setattr(operating_tools, "compare", lambda *a, **k: new)
    d.comparison_done(initial, "")
    assert not d.send.isEnabled()
    d.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    assert d.send.isEnabled()
    monkeypatch.setattr(operating_tools.Prompt, "question", lambda *a: QMessageBox.StandardButton.Cancel)
    d.confirm()
    queue.recover_wave.assert_not_called()
    monkeypatch.setattr(operating_tools.Prompt, "question", lambda *a: QMessageBox.StandardButton.Yes)
    d.confirm()
    drain(app, lambda: not d.scan.isEnabled())
    if change in {"profile", "readonly"}:
        queue.recover_wave.assert_not_called()
    else:
        dest, rows = queue.recover_wave.call_args.args
        assert dest.kind == "wave"
        assert rows == ([first] if change == "unchanged" else [])
    d.reject()
    assert d.stop.is_set()
    parent.close()


def test_manual_upload_uses_only_wave_and_never_replays(settings, tmp_path, app, monkeypatch):
    queue = LogbookQueue(tmp_path / "jobs.db", Language())
    queue.configure(replace(settings, autolog_qrz=True, autolog_qrz_api_key="test"))
    wave, = logbooks.destinations(replace(settings, autolog_wave=True, autolog_wave_profile=20))
    send = Mock(return_value="ok")
    monkeypatch.setattr(logbooks, "deliver", send)
    assert queue.recover_wave(wave, [contact()]) == 1
    assert queue.recover_wave(wave, [contact()]) == 0
    drain(app, lambda: queue.active or queue.timer.isActive())
    assert queue.recover_wave(wave, [contact()]) == 0
    send.assert_called_once_with(wave, contact().adif)
    rows = queue.outbox.history(queue.targets, "F4NJU")
    assert len(rows) == 1 and rows[0].state == "done"
    queue.stop()


def test_waiting_catchup_ignores_repeated_selection_and_rejects_mixed_stations(settings, tmp_path, app, monkeypatch):
    queue = LogbookQueue(tmp_path / "jobs.db", Language())
    queue.configure(settings)
    monkeypatch.setattr(queue, "pump", lambda: None)
    wave, = logbooks.destinations(replace(settings, autolog_wave=True, autolog_wave_profile=20))
    a, b = contact(), contact("EA1ABC")
    foreign = replace(a, packet=replace(a.packet, my_call="F0XXX"))
    assert queue.recover_wave(wave, [a, a]) == 1
    assert queue.recover_wave(wave, [foreign, b]) == 0
    assert queue.recover_wave(wave, [a, b]) == 1
    assert queue.recover_wave(wave, [b, a]) == 0
    assert len(queue.manual) == 2
    assert queue.stop()


def test_manual_jobs_do_not_override_pending_or_resume_on_restart(tmp_path):
    out = Outbox(tmp_path / "jobs.db")
    a, b = contact(), contact("EA1ABC")
    out.enqueue(["wave"], a.key, a.adif)
    assert out.reserve_wave("wave", [a, b]) == {b.key: 1}
    assert out.take(["wave"]).key == a.key
    assert out.take(["wave"]) is None
    row, = out.history({}, "F4NJU", failed=True)
    assert row.state == "manual" and not row.retryable
    assert not out.retry_one("wave", b.key)
    assert out.failures(["wave"], retry=True) == 0


@pytest.fixture
def history(tmp_path):
    db = StationHistory(tmp_path / "report.db", "F4NJU", "session", PrefixDxccResolver())
    yield db
    db.close()


def test_history_dedup_session_utc_and_success(history, tmp_path):
    path = tmp_path / "file.adi"
    old = contact()
    path.write_text(old.adif * 2 + contact(at="123000").adif, encoding="utf-8")
    history.seed(path, NOW)
    history.logged(old.packet)
    history.logged(contact("EA1ABC", "20261221", "121000").packet)
    history.sent("DL1ABC", 14074000, "FT8", NOW)
    history.completed("EA1ABC", NOW)
    history.sent("EA1ABC", 14074000, "FT8", NOW)
    history.completed("EA1ABC", NOW)
    history.completed("EA1ABC", NOW)
    r = history.report(NOW, 7)
    assert (r.total, r.attempts, r.completed) == (3, 2, 1)
    assert r.countries == [("Germany", 2), ("Spain", 1)]
    assert r.openings[0] == ("2026-12-20 12", "20m", 2)
    assert r.hours == [("12", 3)] and r.farthest[0] > 100
    assert history.report(NOW, 0).total == history.report(NOW, 1).total == 1
    history.sent("EA1ABC", 14074000, "FT8", NOW)
    history.disconnected()
    history.completed("EA1ABC", NOW)
    assert history.report(NOW, 0).completed == 1


def test_learning_respects_modes_hour_order_and_exclusions(history):
    history.logged(contact(freq="21.075").packet)
    config = AppConfig(automatic_band_hopping_enabled=True, allowed_auto_hop_bands=BANDS,
                       propagation_band_filter_enabled=False)
    runtime = AutopilotRuntime(config)
    runtime.station_history = history
    runtime.status = WsjtxStatus(dial_frequency=14074000, mode="FT8", instance_id="WSJT-X")
    runtime._last_runtime_at = NOW
    history.visit("20m", BANDS)
    assert runtime._next_auto_hop_destination() == ("20m", 14090000)
    runtime.status = WsjtxStatus(dial_frequency=14090000, mode="FT8", instance_id="WSJT-X")
    assert runtime._next_auto_hop_destination() == ("15m", 21074000)
    assert runtime._next_forced_band_hop_band() == "15m"
    runtime._swr_excluded_bands.add("15m")
    assert runtime._next_auto_hop_band() == "40m"
    assert runtime._next_forced_band_hop_band() == "40m"
    runtime._swr_excluded_bands.clear()
    runtime.config = replace(config, forced_band_hopping_enabled=True, forced_band_hop_bands=BANDS)
    assert runtime._next_forced_band_hop_band() == "40m"
    runtime.config = replace(config, learn_band_activity=False)
    assert runtime._next_auto_hop_band() == "40m"
    assert history.choose(BANDS, "20m", NOW, "FT4", {}) == "40m"
    assert history.choose(BANDS, "20m", NOW + timedelta(hours=1), "FT8", {}) == "40m"


def test_reception_counts_per_minute_and_fairness_with_excluded_band(history):
    yesterday = NOW - timedelta(days=1)
    for call in ["K1ABC", "K1ABC", "DL1ABC", "F4NJU"]:
        history.heard("15m", "FT8", call, yesterday)
    history.flush()
    assert history.db.execute("SELECT heard FROM reception").fetchone() == (2,)
    current = "20m"
    route = []
    for _ in range(6):
        history.visit(current, BANDS + ("80m",))
        current = history.choose(BANDS, current, NOW, "FT8", {"20m": 10})
        route.append(current)
    assert route == ["15m", "40m", "20m"] * 2


def test_learning_responds_to_completed_replies_without_waiting_for_tomorrow(history):
    for i in range(6):
        history.sent("DL1ABC", 7_074_000, "FT8", NOW - timedelta(seconds=70 - i))
    assert history.choose(BANDS, "20m", NOW, "FT8", {"40m": 1}) == "15m"
    history.sent("EA1ABC", 7_074_000, "FT8", NOW)
    history.completed("EA1ABC", NOW, 21_074_000, "FT8")
    assert history.report(NOW, 0).completed == 0
    for _ in range(5):
        history.sent("EA1ABC", 7_074_000, "FT8", NOW)
        history.completed("EA1ABC", NOW, 7_074_000, "FT8")
    assert history.choose(BANDS, "20m", NOW, "FT8", {}) == "40m"
    history.visit("40m", BANDS)
    assert history.choose(BANDS, "20m", NOW, "FT8", {}) == "15m"


def test_recent_success_outranks_equal_old_results_with_mode_and_hour_isolation(history):
    for frequency, days in [(7_074_000, 20), (21_074_000, 2)]:
        when = NOW - timedelta(days=days)
        for _ in range(4):
            history.sent("DL1ABC", frequency, "FT8", when)
            history.completed("DL1ABC", when)
    history.visit("20m", BANDS)
    assert history.choose(BANDS, "20m", NOW, "FT8", {}) == "15m"
    assert history.choose(BANDS, "20m", NOW, "FT4", {}) == "40m"
    assert history.choose(BANDS, "20m", NOW + timedelta(hours=1), "FT8", {}) == "40m"


def test_report_distinguishes_contacts_calls_and_successful_replies(history, app):
    from PySide6.QtCore import QObject, Signal

    history.logged(contact().packet)
    history.logged(contact(at="123000").packet)
    history.logged(contact(at="130000", mode="FT4").packet)
    history.sent("DL1ABC", 14_074_000, "FT8", NOW)
    history.completed("DL1ABC", NOW)
    history.sent("DL2ABC", 14_074_000, "FT8", NOW)
    history.sent("K1ABC", 7_074_000, "FT4", NOW - timedelta(hours=1))
    report = history.report(NOW, 0)
    assert report.unique_calls == 1 and report.total == 3
    assert report.modes == [("FT4", 1, 1, 1, 0), ("FT8", 2, 1, 2, 1)]
    assert report.efficiency == [("11", 0, 1, 0), ("12", 2, 2, 1), ("13", 1, 0, 0)]

    class Worker(QObject):
        report_ready = Signal(int, object)

        def station_report(self, days):
            self.report_ready.emit(days, report)

    parent, worker = QWidget(), Worker()
    parent.language = Language()
    dialog = operating_tools.ReportDialog(parent, worker)
    dialog.group.setCurrentIndex(dialog.group.findData("efficiency"))
    assert [dialog.table.item(i, 4).text() for i in range(3)] == ["0%", "50%", "—"]
    parent.language.choose("en")
    dialog.group.setCurrentIndex(dialog.group.findData("modes"))
    assert dialog.table.horizontalHeaderItem(2).text() == "Unique calls"
    assert dialog.table.item(1, 5).text() == "50%"
    dialog.close()
    parent.close()


def test_restore_dialog_only_requests_selected_confirmed_band(app, monkeypatch):
    from PySide6.QtCore import QObject, Signal

    from wsjtx_autopilot.gui.drive_profiles import ProfilesDialog

    class Worker(QObject):
        profile_result = Signal(bool)
        ftx1_band_profiles_changed = Signal(object)
        armed_changed = Signal(bool)
        restored = []
        resets = []

        def restore_profile(self, band, expected):
            self.restored.append((band, expected))

        def reset_all_ftx1_band_profiles(self):
            self.resets.append(True)

    parent, worker = QWidget(), Worker()
    parent.language = Language()
    parent._armed = False
    parent._settings = UserSettings(ftx1_band_profiles={
        "20m": {"tx_audio_attenuation": 45, "validated_attenuation": 42},
        "40m": {"tx_audio_attenuation": 12},
    })
    dialog = ProfilesDialog(parent, worker)
    dialog.table.selectRow(0)
    assert not dialog.restore.isEnabled()
    dialog.table.selectRow(1)
    assert dialog.restore.isEnabled()
    worker.armed_changed.emit(True)
    assert not dialog.restore.isEnabled() and not dialog.reset.isEnabled()
    worker.armed_changed.emit(False)
    monkeypatch.setattr(dialog, "approved", lambda *_: False)
    dialog.restore.click()
    dialog.reset.click()
    assert not worker.restored and not worker.resets
    parent.language.choose("en")
    assert dialog.table.horizontalHeaderItem(2).text() == "Verified ATT"
    monkeypatch.setattr(dialog, "approved", lambda *_: True)
    dialog.restore.click()
    assert worker.restored == [("20m", 42)] and not dialog.restore.isEnabled()
    worker.profile_result.emit(False)
    assert dialog.restore.isEnabled() and "refused" in dialog.status.text()
    dialog.close()
    parent.close()


def test_first_station_without_profile_never_suggests_default_call(tmp_path, monkeypatch, app):
    from wsjtx_autopilot.gui.first_run import SetupDialog, detect_station
    from wsjtx_autopilot.gui.settings_dialog import SettingsDialog

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("wsjtx_autopilot.gui.first_run.list_ports.comports", lambda: [])
    parent = SettingsDialog(UserSettings())
    dialog = SetupDialog(parent, UserSettings(), first=True)
    assert not dialog.call.text()
    dialog.accept()
    assert not dialog.result() and dialog.warning.text()
    parent.language.choose("en")
    assert dialog.details[1].text().startswith("Profile") and "callsign" in dialog.warning.text()
    dialog.reject()
    for name in ("WSJT-X", "WSJT-X - AP1"):
        (tmp_path / name).mkdir()
        (tmp_path / name / (name + ".ini")).write_text("[Configuration]\nUDPServerPort=99999\n")
    filepath = tmp_path / "WSJT-X/WSJT-X.ini"
    filepath.write_text("[Configuration]\nMyCall=G4ABC\nRig=Example\nCATSerialPort=COM4\nUDPServerPort=2242\n"
                        "UDPServer=127.0.0.1\nAcceptUDPRequests=true\n")
    info = detect_station()
    assert (info.name, info.serial, info.rig, info.port, info.accepts) == ("WSJT-X", "COM4", "Example", 2242, True)
    dialog = SetupDialog(parent, UserSettings(), first=True)
    assert dialog.call.text() == "G4ABC" and dialog.port.value() == 2242
    dialog.accept()
    assert dialog.result()
    filepath.write_text("[Configuration]\nMyCall=G4ABC\nUDPServer=192.0.2.1\nUDPServerPort=99999\n")
    assert not detect_station().local and detect_station().port == 2237
    parent.close()


def test_learning_rewards_yield_and_recent_listening(history):
    for band, freq, duration in (("40m", "7.075", 24), ("15m", "21.075", 3)):
        history.logged(contact(freq=freq).packet)
        for minute in range(duration):
            history.heard(band, "FT8", "DL1ABC", NOW - timedelta(days=1) + timedelta(minutes=minute))
    history.flush()
    assert history.choose(BANDS, "20m", NOW, "FT8", {}) == "15m"
    assert history.observations["15m"] == (3, 1.0)
