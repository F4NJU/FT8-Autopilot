"""Raj's CQ and repeat scenarios on an in-memory WSJT-X transport."""
import json
from dataclasses import replace
from datetime import timedelta

import pytest
from PySide6.QtWidgets import QApplication
from test_control import ENDPOINT
from test_cq_cycle import commands, populate, radio
from test_pending_direct import event
from test_runtime import NOW, decode, status

from wsjtx_autopilot.config import SettingsStore, UserSettings, backup
from wsjtx_autopilot.engine.cq_cycle import CqCycle
from wsjtx_autopilot.engine.decision import DecisionEngine
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.gui.cq_panel import CqTimingDialog
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.gui.settings_dialog import SettingsDialog
from wsjtx_autopilot.gui.worker import BackendWorker


def at(seconds):
    return NOW + timedelta(seconds=seconds)


def test_pure_cq_does_not_advertise_general_calls_but_listens_and_replies():
    app, wire = radio()
    events = []
    app.engine.add_event_listener(events.append)
    app.engine.session_priority = "DL9FFM"
    populate(app, "CQ DL9FFM JO20")
    assert 850 in app.cq.heard
    assert not any(e.station == "DL9FFM" and e.kind.name == "CANDIDATE_ADDED" for e in events)
    app.handle(decode("F4NJU ZS6JBZ -08", -8, 1770), at(0), ENDPOINT)
    app.handle(None, at(0.5))
    assert commands(wire).count(4) == 1 and 26 not in commands(wire)
    assert app.engine.state.session.remote_callsign == "ZS6JBZ"


@pytest.mark.parametrize("seconds", (30, 60, 90, 120))
def test_listening_countdown_and_channel_checks(seconds):
    cq = CqCycle(listen_seconds=seconds)
    rx = replace(status(""), decoding=False, tx_df=1500)
    cq.update_status(rx, NOW)
    assert cq.diagnostics(NOW, False)["listen"] == seconds
    for start in range(0, seconds, 15):
        cq.update_status(rx, at(start))
        assert not cq.channel(at(start).timestamp(), False)
        cq.listen(replace(decode("CQ ON4ABC JO20", -4, 850), decode_time=at(start).time()), at(start + 13))
    assert cq.channel(at(seconds).timestamp(), False) == 1500
    cq.heard[1501] = int(at(seconds - 15).timestamp())
    assert cq.channel(at(seconds).timestamp(), False) is None
    cq.periods.remove(int(at(seconds - 15).timestamp()))
    assert cq.channel(at(seconds).timestamp(), True) is None
    cq.update_status(replace(rx, dial_frequency=21074000), at(seconds))
    assert cq.diagnostics(at(seconds), True)["listen"] == seconds


def test_series_pause_and_direct_cancellation():
    cq = CqCycle(series_limit=5, interval_seconds=60, pause_seconds=180)
    for n in range(5):
        slot = int(at(n * 60).timestamp())
        cq.requested(slot, 1500, False)
        assert cq.next_at == slot + (195 if n == 4 else 60)
    assert cq.diagnostics(at(255), True)["opportunity"] == 180
    assert cq.on_parity(slot + 195)
    cq.answered()
    assert cq.attempts == 0 and cq.next_at == slot + 60


def exchange(incoming=False, calls=0, stages=0):
    app, wire = radio(mode="off")
    app.engine.config = app.config = replace(app.config, max_call_repeats=calls, max_exchange_repeats=stages)
    populate(app, "F4NJU S51DD JN76" if incoming else "CQ S51DD JN76")
    app.handle(None, NOW)
    assert 4 in commands(wire)
    return app, wire


def transmit(app, offset, payload, dial=14_074_000):
    tx = replace(status("S51DD", True), transmitting=True, tx_message=f"S51DD F4NJU {payload}", dial_frequency=dial)
    app.handle(tx, at(offset + 0.3), ENDPOINT)
    app.handle(tx, at(offset + 7), ENDPOINT)
    app.handle(replace(tx, transmitting=False), at(offset + 13), ENDPOINT)


def test_call_limit_counts_real_transmissions_and_waits_for_rx():
    app, wire = exchange(calls=1)
    transmit(app, 0, "JN18")
    app.handle(None, at(29.6))
    assert app.engine.state.session.tx_count == 1 and 8 not in commands(wire)
    transmit(app, 30, "JN18")
    app.handle(None, at(59))
    assert app.engine.state.session.tx_count == 2 and 8 not in commands(wire)
    app.handle(None, at(59.6))
    assert commands(wire).count(8) == 1
    assert app.engine.state.session.state == QsoState.IDLE


def test_empty_rx_message_keeps_count_but_a_different_station_is_protected():
    app, wire = exchange()
    transmit(app, 0, "JN18")
    app.handle(status("DL9FFM", True), at(29.6), ENDPOINT)
    assert 8 not in commands(wire)
    app.handle(status("S51DD", True), at(29.7), ENDPOINT)
    assert 8 in commands(wire)


def test_progress_just_before_limit_starts_a_new_budget():
    app, wire = exchange()
    transmit(app, 0, "JN18")
    report = replace(decode("F4NJU S51DD -08", -8, 850), decode_time=at(15).time())
    app.handle(report, at(29.45), ENDPOINT)
    app.handle(None, at(29.7))
    assert app.engine.state.session.state == QsoState.QSO_ACTIVE
    assert 8 not in commands(wire)
    transmit(app, 30, "R-09")
    app.handle(None, at(59.6))
    assert 8 in commands(wire)


def test_reply_to_incoming_uses_exchange_budget_not_initial_call():
    app, wire = exchange(incoming=True, calls=0, stages=1)
    transmit(app, 0, "-09")
    app.handle(None, at(29.7))
    assert 8 not in commands(wire)
    transmit(app, 30, "-09")
    app.handle(None, at(59.7))
    assert 8 in commands(wire)


def test_failed_halt_does_not_release_next_call(monkeypatch):
    app, _ = exchange()
    transmit(app, 0, "JN18")
    monkeypatch.setattr(app, "_halt_tx", lambda *_: False)
    app.handle(None, at(29.6))
    assert not app.control.armed and app.engine.state.session.remote_callsign == "S51DD"


def test_fresh_profile_limits_and_explicit_unlimited_roundtrip(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    prefs = store.load()
    cfg = prefs.to_app_config(tmp_path / "test.sqlite")
    assert (cfg.max_call_repeats, cfg.max_exchange_repeats) == (2, 3)
    prefs.max_call_repeats, prefs.max_exchange_repeats = -1, 0
    store.save(prefs)
    saved = store.load()
    assert (saved.max_call_repeats, saved.max_exchange_repeats) == (-1, 0)


@pytest.mark.parametrize("cooldown", [300, 60])
def test_three_unanswered_calls_stop_and_only_the_peer_cools_down(cooldown):
    app, wire = exchange(calls=2, stages=3)
    app.engine.config = app.config = replace(app.config, stalled_qso_cooldown_seconds=cooldown)
    app.handle(status("S51DD", True), at(0.1), ENDPOINT)
    assert app.engine.state.session.tx_count == 0
    for offset in (0, 30, 60):
        transmit(app, offset, "JN18")
        app.handle(None, at(offset + 29.4))
        assert 8 not in commands(wire)
    app.handle(None, at(89.5))
    assert commands(wire).count(8) == 1
    assert app._pending_watchdog_halt is not None
    assert app.engine.cooldown_for("S51DD", at(89.4 + cooldown)) is not None
    assert app.engine.cooldown_for("S51DD", at(89.5 + cooldown)) is None
    assert app.engine.cooldown_for("ON4ABC", at(90)) is None
    app.handle(status("S51DD"), at(89.6), ("127.0.0.1", 9999))
    assert app._pending_watchdog_halt is not None
    app.handle(status("S51DD", True), at(89.7), ENDPOINT)
    assert app._pending_watchdog_halt is not None
    app.handle(replace(decode("CQ ON4ABC JO20", -5, 930), decode_time=at(75).time()), at(89.75), ENDPOINT)
    assert commands(wire).count(4) == 1
    app.handle(status("S51DD"), at(89.8), ENDPOINT)
    assert app._pending_watchdog_halt is None and app.control.armed
    assert app.engine.state.session.state == QsoState.IDLE
    app.handle(replace(decode("CQ S51DD JN76", 2, 850), decode_time=at(90).time()), at(102), ENDPOINT)
    app.handle(replace(decode("CQ ON4ABC JO20", -5, 930), decode_time=at(90).time()), at(102.1), ENDPOINT)
    app.handle(None, at(104))
    assert commands(wire).count(4) == 2
    assert app.engine.state.session.remote_callsign == "ON4ABC"


@pytest.mark.parametrize("shift", [0, 500, -500])
def test_third_call_answer_then_four_reports_even_if_snr_changes(shift):
    app, wire = exchange(calls=2, stages=3)
    for offset in (0, 30, 60):
        transmit(app, offset, "JN18")
    report = replace(decode("F4NJU S51DD -08", -8, 850), decode_time=at(75).time())
    app.handle(report, at(89.45), ENDPOINT)
    app.handle(None, at(89.7))
    assert app.engine.state.session.state == QsoState.QSO_ACTIVE
    for index, value in enumerate(("R-14", "R-16", "R-16", "R-15")):
        offset = 90 + index * 30
        transmit(app, offset, value, 14_074_000 + max(0, index - 1) * shift)
        app.handle(replace(report, decode_time=at(offset + 15).time()), at(offset + 27), ENDPOINT)
        assert app.engine.state.session.tx_count == index + 1
        assert 8 not in commands(wire)
    app.handle(None, at(209.6))
    assert commands(wire).count(8) == 1 and app.control.armed


@pytest.mark.parametrize("delta,stop", [(-1000, True), (2000, True), (125, False), (3000, False),
                                        (7_000_000, False)])
def test_repeat_limit_after_rx_dial_change_never_retunes(delta, stop):
    app, wire = exchange(calls=2, stages=3)
    for offset in (0, 30, 60):
        transmit(app, offset, "JN18")
    dial = 14_074_000 + delta
    before = len(wire.sent)
    app.handle(replace(status("S51DD", True), dial_frequency=dial), at(77), ENDPOINT)
    app.handle(None, at(89.6))
    assert (8 in commands(wire)) is stop
    assert app.status.dial_frequency == dial
    # Replay, HaltTx and the existing audio level query are the only allowed commands.
    assert set(commands(wire)[before:]) <= {7, 8, 22}


def test_last_allowed_report_can_still_progress_to_final():
    app, wire = exchange(calls=2, stages=3)
    transmit(app, 0, "JN18")
    app.handle(replace(decode("F4NJU S51DD -08", -8, 850), decode_time=at(15).time()), at(28), ENDPOINT)
    for offset in (30, 60, 90, 120):
        transmit(app, offset, "R-09")
    app.handle(replace(decode("F4NJU S51DD RR73", -8, 850), decode_time=at(135).time()), at(149.4), ENDPOINT)
    app.handle(None, at(149.6))
    assert 8 not in commands(wire)
    assert app.engine.state.session.state == QsoState.WAITING_FINAL_TX


def test_late_status_cannot_extend_limit_and_missing_confirmation_disarms():
    app, wire = exchange(calls=2, stages=3)
    for offset in (0, 30, 60):
        transmit(app, offset, "JN18")
    late = replace(status("S51DD", True), transmitting=True, tx_message="S51DD F4NJU JN18")
    app.handle(late, at(90.1), ENDPOINT)
    assert commands(wire).count(8) == 1 and app._pending_watchdog_halt is not None
    app.handle(late, at(90.3), ENDPOINT)
    assert commands(wire).count(4) == 1
    app.handle(None, at(92.2))
    assert not app.control.armed


def test_late_tx_text_counts_once_and_timer_does_not_invent_transmissions():
    app, wire = exchange(calls=1)
    tx = replace(status("S51DD", True), transmitting=True)
    app.handle(tx, at(0.1), ENDPOINT)
    assert app.engine.state.session.tx_count == 0
    tx = replace(tx, tx_message="S51DD F4NJU JN18")
    app.handle(tx, at(0.3), ENDPOINT)
    app.handle(tx, at(14.1), ENDPOINT)
    app.handle(None, at(30.1))
    assert app.engine.state.session.tx_count == 1
    app.handle(tx, at(30.3), ENDPOINT)
    app.handle(replace(tx, transmitting=False), at(43), ENDPOINT)
    app.handle(None, at(59.6))
    assert commands(wire).count(8) == 1


def test_long_queue_never_replies_to_a_stale_decode(tmp_path):
    cfg = UserSettings(pending_direct_ttl_seconds=120).to_app_config(tmp_path / "test.sqlite")
    engine = DecisionEngine(replace(cfg, local_callsign="F4NJU", autocall_enabled=True))
    caller = event("F4NJU S51DD +01", df=1200, identity="first")
    t = caller.observed_at
    engine.pending_direct_calls.offer(caller, t, "20m")
    assert engine.decide(t + timedelta(seconds=90), direct_only=True) is None
    assert engine.pending_direct_snapshot(t + timedelta(seconds=90))[0]["waiting_for_refresh"]
    assert not engine.pending_direct_snapshot(t + timedelta(seconds=121))


def test_pre_timing_archive_and_incomplete_group(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_unprotect", lambda raw: raw)
    payload = json.loads(backup._payload(UserSettings(), "en"))
    for name in ("cq_listen_seconds", "cq_interval_seconds", "cq_pause_seconds", "cq_series_limit",
                 "max_call_repeats", "max_exchange_repeats"):
        del payload["settings"][name]
    path = tmp_path / "legacy"
    path.write_bytes(backup._HEADER + json.dumps(payload, sort_keys=True).encode())
    saved, _ = backup.read_backup(path)
    assert saved.max_call_repeats == saved.max_exchange_repeats == -1
    assert saved.cq_series_limit == 3 and saved.cq_pause_seconds == 30
    payload["settings"]["cq_series_limit"] = 3
    path.write_bytes(backup._HEADER + json.dumps(payload, sort_keys=True).encode())
    with pytest.raises(ValueError):
        backup.read_backup(path)


def test_preferences_and_live_cq_timing(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr("wsjtx_autopilot.gui.main_window.list_supported_radios", lambda *_: [])
    qt = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "profile.json")
    window = MainWindow(store, preview=True)
    window.language.choose("en")
    panel = window.cq_panel
    window.operation_tabs.setCurrentWidget(panel)
    window.resize(820, 540)
    window.show()
    qt.processEvents()
    prefs = SettingsDialog(window._settings, window)
    try:
        assert prefs.call_repeats.specialValueText() == "No limit"
        prefs.direct_age.setValue(120)
        prefs.call_repeats.setValue(3)
        prefs.exchange_repeats.setValue(2)
        prefs.max_final_retries.setValue(1)
        cfg = prefs.settings().to_app_config(tmp_path / "test.sqlite")
        assert (cfg.max_call_repeats, cfg.max_exchange_repeats, cfg.max_final_retries) == (3, 2, 1)
        assert cfg.pending_direct_ttl_seconds == 120
        assert panel.timing.text() == "CQ timing"
        worker = BackendWorker(window._settings)
        worker._runtime, _ = radio()
        worker._runtime._swr_excluded_bands.add("10m")
        window.cq_timing_requested.connect(worker.set_cq_timing)

        def edit(dialog):
            assert dialog.windowTitle() == "CQ timing"
            dialog.limit.setValue(5)
            dialog.pause.setCurrentIndex(5)
            return True

        monkeypatch.setattr(CqTimingDialog, "exec", edit)
        panel.modes["mix"].click()
        window._preview = False
        window._edit_cq_timing()
        assert panel.dirty and panel.selection[0] == "mix"
        assert store.load().cq_series_limit == 5
        assert worker._runtime.cq.pause_seconds == 180
        assert "10m" in worker._runtime._swr_excluded_bands
        window._show_armed(True)
        assert not panel.timing.isEnabled()
        snapshot = dict(cq=("CQ · pause", 1500), cq_limit=5, cq_series=(5, True),
                        cq_stats=dict(outcomes=[], gaps=[], decode_ms=None, listen=0, opportunity=123))
        panel.show_session(snapshot)
        assert panel.values[2].text() == "5 / 5" and panel.countdown.text() == "02:03"
        snapshot["cq_stats"]["opportunity"] = None
        panel.show_session(snapshot)
        assert panel.countdown.text() == "—"
    finally:
        window._preview = True
        prefs.close()
        window.close()
        qt.processEvents()
