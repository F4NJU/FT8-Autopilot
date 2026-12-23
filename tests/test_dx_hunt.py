from dataclasses import replace
from datetime import timedelta
from itertools import permutations

import pytest
from PySide6.QtWidgets import QApplication
from test_runtime import NOW, CollectingControl, decode, status

from wsjtx_autopilot.config import AppConfig, SettingsStore, UserSettings
from wsjtx_autopilot.engine.dx_hunt import DEFAULT_ORDER, DxHunt
from wsjtx_autopilot.gui.dx import Notes
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.runtime import AutopilotRuntime, HuntRemoteSpot
from wsjtx_autopilot.wavelog.client import WavelogApiError
from wsjtx_autopilot.wavelog.dx import DxLog, read_dx_log

LOG = DxLog(20, frozenset({"F5ABC", "K1ABC"}), frozenset({"F5ABC"}))


def station(**values):
    control = CollectingControl()
    control.armed = True
    control.set_dial_frequency = lambda *_: True
    config = replace(AppConfig(), candidate_collection_seconds=1, allowed_auto_hop_bands=("20m", "40m"), **values)
    radio = AutopilotRuntime(config, control=control)
    radio.handle(status(), NOW)
    radio.engine.dx.configure(True, "EA7CTA", DEFAULT_ORDER)
    return radio


@pytest.mark.parametrize("order", list(permutations(("personal", "dxcc", "special"))))
def test_priority_order(order):
    dx = DxHunt()
    dx.configure(True, " ea7cta, TM*, Japan, EA8 ", ",".join(order))
    dx.special = {"ZZ9ZZ"}
    dx.sync(LOG)
    calls = {"personal": "TM85VGC", "dxcc": "DL1ABC", "special": "ZZ9ZZ"}
    assert sorted(calls, key=lambda group: dx.priority(calls[group])[0], reverse=True) == list(order)
    for call in ("EA7CTA", "TM85VGC", "JA1XYZ", "EA8AAA"):
        assert dx.priority(call)[1] == ("new" if order.index("dxcc") < order.index("personal") and call != "TM85VGC" else "personal")
    assert dx.priority("DL1ABC")[0] > dx.priority("W7XYZ")[0] > dx.priority("F6XYZ")[0] == 0
    assert dx.priority("ZZ8ZZ")[0] == 0
    dx.sync(None)
    assert dx.priority("DL1ABC")[0] == 0
    assert dx.priority("EA7CTA")[1] == "personal"


@pytest.mark.parametrize("direct", [True, False])
def test_local_priority_over_score_but_direct_first(direct):
    radio = station()
    radio.handle(decode("CQ DL1ABC JO60", 10, 1000), NOW)
    radio.handle(decode("CQ EA7CTA IM66", -22, 1050), NOW)
    if direct:
        radio.handle(decode("F4NJU ON4ABC -12", -20, 1200), NOW)
    assert radio.handle(None, NOW + timedelta(seconds=2)).station == ("ON4ABC" if direct else "EA7CTA")


def test_normal_traffic_when_no_target_and_on_pause():
    for paused in (False, True):
        radio = station()
        radio.engine.dx.paused = paused
        radio.handle(decode("CQ DL1ABC JO60", 10, 1000), NOW)
        if paused:
            radio.handle(decode("CQ EA7CTA IM66", -22, 1050), NOW)
        assert radio.handle(None, NOW + timedelta(seconds=2)).station == "DL1ABC"


def test_remote_spot_waits_for_rx_never_sends_and_resumes_rotation():
    radio = station(forced_band_hopping_enabled=True, forced_band_hop_bands=("20m", "40m"),
                    forced_band_hop_interval_minutes=10)
    spot = HuntRemoteSpot("EA7CTA", "40m", NOW, 7075123)
    assert radio.note_dx_spot(spot, NOW)
    radio.handle(status(tx_enabled=True), NOW)
    assert radio._pending_dial_frequency is None
    radio.handle(status(), NOW + timedelta(seconds=3))
    assert radio._pending_dial_frequency.frequency_hz == 7074000
    arrival = NOW + timedelta(seconds=4)
    radio.handle(replace(status(), dial_frequency=7074000), arrival)
    assert radio.engine.dx.started == arrival
    radio.handle(None, arrival + timedelta(seconds=59))
    assert radio._pending_dial_frequency is None
    radio.handle(None, arrival + timedelta(seconds=60))
    assert radio._pending_dial_frequency.frequency_hz == 14074000
    assert not radio.control.actions
    for seconds, allowed in ((61, False), (359, False), (360, True)):
        now = arrival + timedelta(seconds=seconds)
        assert radio.note_dx_spot(replace(spot, observed_at=now), now) == allowed


@pytest.mark.parametrize("block", ["swr", "band", "mismatch", "stale", "future", "pause", "disarmed", "profile", "mode"])
def test_remote_guards(block):
    radio = station(ftx1_auto_apply_band_profiles=block == "profile")
    when = NOW + timedelta(seconds={"future": 1, "stale": -200}.get(block, 0))
    spot = HuntRemoteSpot("EA7CTA", "10m" if block == "band" else "40m", when, 14074000 if block == "mismatch" else None)
    radio.engine.dx.paused = block == "pause"
    radio.control.armed = block != "disarmed"
    radio.note_dx_spot(spot, NOW)
    if block == "swr":
        radio._swr_excluded_bands.add("40m")
    radio.handle(replace(status(), mode="FT4" if block == "mode" else "FT8"), NOW)
    assert radio._pending_dial_frequency is None and not radio.control.actions


def test_local_decode_required_on_target_band():
    radio = station()
    assert radio.note_dx_spot(HuntRemoteSpot("EA7CTA", "40m", NOW), NOW)
    radio.handle(None, NOW)
    radio.handle(decode("CQ EA7CTA IM66", -4, 1000), NOW)
    radio.handle(replace(status(), dial_frequency=7074000), NOW + timedelta(seconds=1))
    now = NOW + timedelta(seconds=20)
    packet = decode("CQ EA7CTA IM66", -4, 1000)
    for bad in (replace(packet, off_air=True), replace(packet, is_new=False), replace(packet, low_confidence=True),
                replace(packet, header=replace(packet.header, instance_id="another"))):
        radio.handle(bad, now)
    assert radio.engine.dx.listening and not radio.control.actions
    radio.handle(packet, now)
    assert radio.engine.dx.listening is None
    assert radio.handle(None, now + timedelta(seconds=2)).station == "EA7CTA"


class FakeLog:
    def _get_json(self, endpoint, query):
        if endpoint == "station":
            return {"data": [{"id": 20, "callsign": "F4NJU"}]}
        assert query["station_id"] == 20
        assert "type" not in query
        if endpoint == "qso":
            rows = [{"id": i, "station_id": 20, "call": call, "qsl_rcvd": "Y" if i == 2 else "N"}
                    for i, call in enumerate(("DL1ABC", "DL1ABC", "EA7CTA", "K1ABC", "K1ABC", "JA1ABC"))]
        else:
            rows = [{"qso_id": 0, "callsign": "DL1ABC", "type": "eQSL"},
                    {"qso_id": 5, "callsign": "JA1ABC", "type": "QRZ"},
                    {"qso_id": 99, "callsign": "K1ABC", "type": "LoTW"}]
        page = query["page"]
        return {"data": [rows[page - 1]], "meta": {"page": page, "count": 1, "total": len(rows),
                                                  "has_more": page < len(rows)}}


def test_full_station_log_all_confirmations_and_partial_failure():
    s = UserSettings(local_callsign="F4NJU", autolog_wave_profile=20)
    log = read_dx_log(s, client=FakeLog())
    assert log.pending == ["K1ABC"]
    assert log.confirmed == {"DL1ABC", "EA7CTA", "JA1ABC"}
    with pytest.raises(WavelogApiError):
        read_dx_log(s, lambda: True, client=FakeLog())
    with pytest.raises(WavelogApiError):
        read_dx_log(replace(s, autolog_wave_profile=21), client=FakeLog())


def test_qsl_local_notes_filter_retention_and_translation(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    panel = window.dx_panel
    notes = Notes(tmp_path / "notes.db", "example", 20, "F4NJU")
    panel.set_log(LOG, notes)
    panel.setCurrentIndex(2)
    assert panel.table.rowCount() == 1
    panel.table.selectRow(0)
    app.processEvents()
    panel.table.item(0, 1).setText("2026-12-23")
    panel.table.item(0, 1).setText("2026-13-05")
    assert panel.table.item(0, 1).text() == "2026-12-23"
    panel.table.item(0, 2).setText("Via bureau")
    assert notes.load()["K1ABC"] == ("2026-12-23", "Via bureau")
    assert not Notes(tmp_path / "notes.db", "example", 21, "F4NJU").load()
    urls = []
    monkeypatch.setattr("wsjtx_autopilot.gui.dx.QDesktopServices.openUrl", lambda url: urls.append(url.toString()))
    panel.qrz.click()
    assert urls == ["https://www.qrz.com/db/K1ABC"]
    panel.search.setText("F5")
    assert panel.table.isRowHidden(0) and not panel.qrz.isEnabled()
    panel.set_log(replace(LOG, confirmed=LOG.worked), notes)
    assert not panel.table.rowCount()
    panel.set_log(LOG, notes)
    assert panel.table.item(0, 2).text() == "Via bureau"
    window.language.choose("en")
    assert panel.tabText(2) == "Pending QSLs" and "Watchlist" in panel.order.currentText()
    window.close()


def test_save_dx_without_saving_session_activation(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(dx_targets="ea*, ja", dx_order="special,dxcc,personal"))
    s = store.load()
    assert (s.dx_targets, s.dx_order) == ("EA*, JA", "special,dxcc,personal")
    assert not DxHunt().active


def test_previous_backup_keeps_valid_settings(tmp_path, monkeypatch):
    import json

    from wsjtx_autopilot.config import backup

    monkeypatch.setattr(backup, "_unprotect", lambda data: data)
    old = json.loads(backup._payload(UserSettings(local_callsign="F4NJU"), "fr"))
    for name in ("dx_targets", "dx_order"):
        del old["settings"][name]
    path = tmp_path / "previous.ft8backup"
    path.write_bytes(backup._HEADER + json.dumps(old, sort_keys=True).encode())
    restored, language = backup.read_backup(path)
    assert restored.dx_order == DEFAULT_ORDER and restored.local_callsign == "F4NJU" and language == "fr"


def test_dx_has_no_tune_and_requires_correct_ap1_confirmation():
    import test_ftx1 as f

    transport = f.FakeTransport()
    cat = f.FakeHamlibCat()
    drive = f.FTX1BandDriveController(cat, {"40m": {"tx_audio_attenuation": 25}})
    radio = AutopilotRuntime(
        AppConfig(allowed_auto_hop_bands=("40m", "20m"), ftx1_auto_apply_band_profiles=True, atu100_tune_on_band_change=True),
        control=f.WsjtxUdpControl(transport, 15, armed=True), ftx1_band_drive=drive,
    )
    radio.current_tx_audio_attenuation = 25
    radio.handle(f.heartbeat(), NOW, f.ENDPOINT)
    radio.handle(f.status(14074000), NOW, f.ENDPOINT)
    radio.engine.dx.configure(True, "EA7CTA", DEFAULT_ORDER)
    assert radio.note_dx_spot(HuntRemoteSpot("EA7CTA", "40m", NOW), NOW)
    radio.handle(None, NOW)
    assert cat.frequency_requests == [7074000]
    radio.handle(f.status(7074000), NOW, f.ENDPOINT)
    assert radio.pending_tx_audio_attenuation == 25
    for instance, value in (("other", 25), ("WSJT-X", 26), ("WSJT-X", 25)):
        radio.handle(f.TxAudioAttenuationStatePacket(f.PacketHeader(3, 23, instance), value), NOW, f.ENDPOINT)
        assert radio._band_transition_pending() == (instance != "WSJT-X" or value != 25)
    assert not cat.tune_started and not radio._pending_atu100_tune
    assert [f.parse_datagram(buf).header.packet_type for buf, _ in transport.sent] == [21]


def test_dx_buttons_do_not_arm_or_restart(tmp_path, monkeypatch):
    from wsjtx_autopilot.gui.worker import BackendWorker

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(BackendWorker, "start", lambda self: None)
    for name in ("_refresh_special_calls", "_start_pskreporter_mqtt", "_refresh_space_weather", "_check_for_updates"):
        monkeypatch.setattr(MainWindow, name, lambda self: None)
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(launch_wsjtx_with_autopilot=False, allowed_auto_hop_bands=["20m", "40m"]))
    window = MainWindow(store)
    commands = []
    window.apply_settings_requested.connect(lambda _: commands.append("restart"))
    window.arm_requested.connect(lambda: commands.append("arm"))
    window.dx_mode_requested.connect(lambda mode, *_: commands.append(mode))
    try:
        panel = window.dx_panel
        panel.targets.setText("ea7cta, TM*")
        panel.order.setCurrentIndex(4)
        panel.start.click()
        assert panel.running and panel.state == "missing"
        assert set(window._unconfirmed_dxcc_discovery_bands()) == {"20m", "40m"}
        panel.pause.click()
        assert not panel.running and not window._unconfirmed_dxcc_discovery_bands()
        panel.start.click()
        panel.stop.click()
        assert commands == ["start", "pause", "start", "stop"]
        assert store.load().dx_targets == "EA7CTA, TM*"
    finally:
        window.close()
        app.processEvents()


def test_spots_wait_until_qso_ends_then_follow_best_fresh_target():
    from wsjtx_autopilot.engine.state import QsoState

    radio = station()
    radio.engine.dx.special = {"TM85VGC"}
    radio.engine.state.session.state = QsoState.QSO_ACTIVE
    radio.engine.state.session.last_activity = NOW
    assert radio.note_dx_spot(HuntRemoteSpot("EA7CTA", "40m", NOW), NOW)
    later = NOW + timedelta(seconds=2)
    assert radio.note_dx_spot(HuntRemoteSpot("TM85VGC", "40m", later), later)
    radio.handle(None, later)
    assert not radio._pending_dial_frequency
    radio.engine.state.reset()
    radio.handle(None, later)
    assert radio.engine.dx.listening.callsign == "EA7CTA"
    assert not radio.control.actions


def test_local_direct_blocks_spot_for_entire_decision_window():
    radio = station()
    radio.handle(decode("F4NJU ON4ABC -12", -20, 1200), NOW)
    assert radio.note_dx_spot(HuntRemoteSpot("EA7CTA", "40m", NOW), NOW)
    assert radio.handle(None, NOW + timedelta(seconds=2)).station == "ON4ABC"
    assert not radio._pending_dial_frequency


def test_bad_pagination_never_looks_like_an_empty_station():
    class Incomplete(FakeLog):
        def _get_json(self, endpoint, query):
            data = super()._get_json(endpoint, query)
            if endpoint == "confirmation":
                data["meta"]["has_more"] = False
            return data

    with pytest.raises(WavelogApiError):
        read_dx_log(UserSettings(local_callsign="F4NJU"), client=Incomplete())


def test_cty_exact_and_longest_prefix_win_in_large_band_batches(tmp_path):
    from wsjtx_autopilot.engine.dxcc import CtyDatResolver

    path = tmp_path / "cty.dat"
    path.write_text("Spain:14:37:EU:40:4:1:EA:281:\n EA,EB;\nCanary Islands:33:36:AF:28:15:0:EA8:29:\n EA8,=EA1TEST;\n")
    resolver = CtyDatResolver(path)
    assert resolver.resolve("EA8ABC").primary_prefix == resolver.resolve("EA1TEST").primary_prefix == "EA8"
    assert resolver.resolve("EB1TEST").primary_prefix == "EA"


def test_band_counts_share_entities_but_never_confirm_another_band(tmp_path):
    class Bands(FakeLog):
        def _get_json(self, endpoint, query):
            page = super()._get_json(endpoint, query)
            if endpoint == "qso":
                row = page["data"][0]
                row["band"] = ("20M", "40m", "20m", "20m", "20m", "")[row["id"]]
            return page

    log = read_dx_log(UserSettings(local_callsign="F4NJU"), client=Bands())
    assert log.progress() == {"*": (3, 2), "20m": (3, 2), "40m": (1, 0)}
    assert log.unclassified == 1
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    panel = window.dx_panel
    panel.set_log(log, Notes(tmp_path / "dx.db", "test", 20, "F4NJU"))
    panel.setCurrentIndex(3)
    panel.dx_table.selectRow(1)
    app.processEvents()
    assert "Germany" in panel.dx_detail.text()
    window.language.choose("en")
    assert panel.dx_table.horizontalHeaderItem(2).text() == "Confirmed"
    assert "Germany" in panel.dx_detail.text()
    window.close()
