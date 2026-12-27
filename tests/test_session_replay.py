from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget
from test_control import ENDPOINT, NOW
from test_cq_cycle import populate, radio
from test_runtime import decode, status

from wsjtx_autopilot.engine.models import ActionOutcome
from wsjtx_autopilot.gui.hunt import HuntPanel
from wsjtx_autopilot.gui.language import Language
from wsjtx_autopilot.gui.simulation import SimulationDialog
from wsjtx_autopilot.session_replay import simulate
from wsjtx_autopilot.special_calls import PskReporterSpot, SpecialCallActivity, SpecialCallSnapshot
from wsjtx_autopilot.station_history import StationHistory
from wsjtx_autopilot.tx_trace import TxTrace


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "ALL.TXT"
    path.write_text("""garbage
261226_235930 14.074 Rx FT8 -12 0.1 980 CQ ON4ABC JO20
261226_235945 14.074 Rx FT8 -10 0.2 1500 CQ DL1ABC JO30
261226_235945 14.074 Rx FT8 -20 0.1 1170 F4NJU RA4Y LO55
261226_235945 14.074 Rx FT4 -20 0.1 1170 F4NJU S51DD -10
261227_000000 14.074 Tx FT8 0 0.0 1170 RA4Y F4NJU -20
261227_000000 7.074 Tx FT8 0 0.0 1200 CQ F4NJU JN29
261227_000015 7.074 Rx FT8 -10 0.2 1220 CQ TA1SW KN41
261227_000015 7.074 Rx FT8 -10 0.2 1220 K1ABC TA1SW -10
261227_000030 NaN Rx FT8 0 0.1 1200 CQ S51DD JN75
""", encoding="ascii")
    return path


def test_replay_is_offline_and_pairs_next_tx_on_same_dial(log, monkeypatch):
    def forbidden(*args):
        pytest.fail("No network or control adapters in offline simulation")
    monkeypatch.setattr("socket.socket", forbidden)
    monkeypatch.setattr("wsjtx_autopilot.control.wsjtx_udp.WsjtxUdpControl.execute", forbidden)
    original = log.read_bytes()
    rows = simulate(log, "f4nju")
    assert len(rows) == 3 and rows[0].selected == "ON4ABC" and not rows[0].recorded_tx
    assert (rows[1].heard, rows[1].selected, rows[1].audio, rows[1].recorded_tx) == (2, "RA4Y", 1170, "RA4Y F4NJU -20")
    assert not rows[2].selected and rows[2].refusals
    assert [r.selected for r in simulate(log, "F4NJU", True, rows[1].utc)] == ["", "RA4Y"]
    assert log.read_bytes() == original


def test_replay_dialog_handles_invalid_and_empty_ranges(app, log):
    parent = QWidget()
    parent.language = Language()
    parent._settings = SimpleNamespace(local_callsign="F4NJU")
    dialog = SimulationDialog(parent)
    dialog.path = log
    dialog.until.setText("bad")
    dialog.replay()
    assert "invalide" in dialog.note.text()
    dialog.ready(simulate(log, "F4NJU"))
    assert dialog.grid.item(1, 3).text() == "RA4Y"
    parent.language.choose("en")
    assert dialog.grid.horizontalHeaderItem(3).text() == "Proposed reply"
    dialog.until.clear()
    dialog.replay()
    from PySide6.QtCore import QThreadPool
    assert QThreadPool.globalInstance().waitForDone(4000)
    app.processEvents()
    assert dialog.grid.rowCount() == 3 and dialog.run_button.isEnabled()
    dialog.close()
    parent.close()


def test_only_completed_cq_counts_and_two_direct_callers_are_one_answer(tmp_path):
    runtime, _ = radio()
    db = StationHistory(tmp_path / "station.db", "F4NJU", "test", None)
    runtime.station_history = db
    try:
        populate(runtime)
        runtime.handle(None, NOW)
        assert not db.report(NOW, 0).yield_by_band
        tx = replace(status(""), decoding=False, transmitting=True, tx_enabled=True, tx_df=runtime.cq.pending_audio,
                     tx_message="CQ F4NJU JN29")
        runtime.handle(tx, NOW + timedelta(seconds=1), ENDPOINT)
        assert runtime.tx_trace.transmitting
        runtime.handle(replace(tx, transmitting=False, tx_enabled=False), NOW + timedelta(seconds=13), ENDPOINT)
        assert runtime.tx_trace.finished
        assert db.report(NOW, 0).yield_by_band == [("20m", 1, 0, 0, 0)]
        for call in ("S51DD", "ON4XY"):
            packet = replace(decode(f"F4NJU {call} -12", -10, 1700), decode_time=(NOW + timedelta(seconds=15)).time())
            runtime.handle(packet, NOW + timedelta(seconds=28), ENDPOINT)
        assert db.report(NOW, 0).yield_by_band == [("20m", 1, 1, 0, 0)]
    finally:
        db.close()


def test_report_never_confuses_active_reply_and_abandonment(tmp_path):
    db = StationHistory(tmp_path / "test.db", "F4NJU", "test", None)
    try:
        db.sent("EA1ABC", 7074000, "FT8", NOW)
        assert db.report(NOW, 0).yield_by_band == [("40m", 0, 0, 0, 0)]
        db.completed("EA1ABC", NOW)
        db.sent("S51DD", 14074000, "FT8", NOW)
        db.abandon()
        db.abandon()
        assert db.report(NOW, 1).yield_by_band == [("20m", 0, 0, 0, 1), ("40m", 0, 0, 1, 0)]
    finally:
        db.close()


def test_trace_needs_matching_status_and_does_not_infer_ptt():
    trace = TxTrace(NOW, "S51DD", "WSJT-X", 14074000, ActionOutcome.SENT)
    tx = replace(status(""), dx_call="S51DD", tx_message="S51DD F4NJU -12", tx_enabled=True, transmitting=True)
    trace.observe(replace(tx, dial_frequency=7074000), NOW)
    trace.observe(replace(tx, dx_call="ON4XY"), NOW)
    assert not trace.transmitting
    trace.observe(replace(tx, transmitting=False), NOW)
    assert trace.enabled and not trace.transmitting
    assert "31 s" in trace.snapshot(NOW + timedelta(seconds=32))[2]
    trace.observe(tx, NOW + timedelta(seconds=65))
    assert not trace.transmitting and trace.ptt == "—"


def test_dx_local_and_remote_age_independently(app):
    panel = HuntPanel()
    now = datetime.now(timezone.utc)
    item = SpecialCallActivity("TM1ABC", "France", "F", "EU", None, None, ("20m", "40m"), (), now, (), ())
    panel.set_snapshot(SpecialCallSnapshot(now, (item,)))
    panel.note_remote_spot(PskReporterSpot("TM1ABC", "40m", now))
    panel.note_remote_spot(PskReporterSpot("TM1ABC", "20m", now - timedelta(seconds=190)))
    assert len(panel._remote_spots) == 1
    panel.note_local_decode("TM1ABC", now, "20m")
    assert "ICI 20m" in panel.table.item(0, 2).text()
    panel.clear_local()
    assert "MQTT 40m" in panel.table.item(0, 2).text()
    panel.note_local_decode("TM1ABC", now - timedelta(seconds=61), "20m")
    assert "MQTT 40m" in panel.table.item(0, 2).text()
    panel.close()


def test_history_replay_reads_earlier_slots_and_crosses_blocks(log, monkeypatch):
    monkeypatch.setattr("wsjtx_autopilot.session_replay.BLOCK", 33)
    data = log.read_bytes().replace(b"000000 14.074 Tx", b"000002 14.074 Tx")
    log.write_bytes(data + b"bad line" * 1400)
    end = datetime(2026, 12, 26, 23, 59, 45, tzinfo=timezone.utc)
    rows = simulate(log, "F4NJU", end=end)
    assert len(rows) == 2 and rows[-1].recorded_tx == "RA4Y F4NJU -20"


def test_trace_distinguishes_idle_and_missing_tx():
    runtime, wire = radio(mode="off")
    assert runtime.arm_control()
    snap = runtime.session_diagnostic_snapshot()
    assert snap["tx_mode"] == "off" and snap["tx_wait"] == "Aucun décodage sur cette fréquence"
    runtime.handle(decode("CQ TA1SW KN41", -10, 1400), NOW, ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=1))
    seen = runtime.session_diagnostic_snapshot()
    assert seen["tx_trace"][1:3] == ("TA1SW", "En attente du TX")
    before = len(wire.sent)
    runtime._last_runtime_at = NOW + timedelta(seconds=35)
    assert "31 s" in runtime.session_diagnostic_snapshot()["tx_trace"][2]
    assert len(wire.sent) == before
    runtime.control.disarm()
    runtime.engine.dx.notice = ("local", "TA1SW", "personal", NOW)
    runtime.handle(replace(status(""), dial_frequency=7074000), NOW + timedelta(seconds=36), ENDPOINT)
    assert runtime.engine.dx.notice is None
    assert runtime.last_live_decode is None
    runtime.wsjtx_disconnected()
    assert "tx_trace" not in runtime.session_diagnostic_snapshot()


def test_upgrade_remains_neutral_for_unknown_old_abandonments(tmp_path):
    import sqlite3

    path = tmp_path / "existing.db"
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE replies(station, session, utc, band, mode, call, success INTEGER DEFAULT 0)")
        old.execute("INSERT INTO replies VALUES('F4NJU', 'session', '2026-12-27 12:00:00', '20m', 'FT8', 'S51DD', 0)")
    old.close()
    db = StationHistory(path, "F4NJU", "session", None)
    try:
        assert db.report(NOW, 0).yield_by_band == [("20m", 0, 0, 0, 0)]
    finally:
        db.close()
