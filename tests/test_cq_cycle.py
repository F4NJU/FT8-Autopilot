"""Session policy and AP1-CQ1 control over a memory-only transport."""
import struct
from dataclasses import replace
from datetime import timedelta

import pytest
from test_control import ENDPOINT, NOW, FakeTransport, qso_logged
from test_hunt import target
from test_runtime import decode, status
from test_scoring import event

from wsjtx_autopilot.config import AppConfig, SettingsStore, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.engine.cq_cycle import CqCycle, audio_channel
from wsjtx_autopilot.engine.decision import DecisionEngine
from wsjtx_autopilot.engine.models import CandidateKind
from wsjtx_autopilot.engine.scoring import CandidateScorer, ScoringPreferences
from wsjtx_autopilot.gui.ap1_version import EXPECTED_REVISION
from wsjtx_autopilot.runtime import AutopilotRuntime, HuntRemoteSpot, SessionDiagnostics
from wsjtx_autopilot.wsjtx.models import HeartbeatPacket, PacketHeader
from wsjtx_autopilot.wsjtx.protocol import MAGIC, ProtocolError, serialize_cq_once


@pytest.mark.parametrize("strategy,winner", [("distance", "JA1XYZ"), ("signal", "ON4ABC"), ("score", "ON4ABC")])
def test_correspondent_ranking(strategy, winner):
    scorer = CandidateScorer(ScoringPreferences(selection_strategy=strategy, local_grid="JN29"))
    engine = DecisionEngine(AppConfig(candidate_collection_seconds=0), scorer=scorer)
    engine.observe(event("CQ JA1XYZ PM95", -19, identity="far"), NOW)
    engine.observe(event("CQ ON4ABC JO20", 2, identity="near"), NOW)
    assert engine.decide(NOW).station == winner


@pytest.mark.parametrize("incoming,outgoing", [(True, False), (False, True), (True, True), (False, False)])
def test_two_directions(incoming, outgoing):
    scorer = CandidateScorer(ScoringPreferences(
        do_not_call={" on4abc "} if outgoing else set(),
        ignore_incoming={"on4abc"} if incoming else set(),
    ))
    assert scorer.evaluate(event("CQ ON4ABC JO20"), CandidateKind.CQ).accepted is not outgoing
    assert scorer.dx_remote_allowed("ON4ABC", NOW) is not outgoing
    assert scorer.evaluate(event("F4NJU ON4ABC -04"), CandidateKind.DIRECT_CALLER).accepted is not incoming


def test_minimum_uses_grids_only():
    scorer = CandidateScorer(ScoringPreferences(local_grid="JN29", minimum_distance_km=2500))
    assert not scorer.evaluate(event("CQ ON4ABC JO20"), CandidateKind.CQ).accepted
    assert scorer.evaluate(event("CQ JA1XYZ PM95"), CandidateKind.CQ).accepted
    assert scorer.evaluate(event("CQ JA1XYZ"), CandidateKind.CQ).reason == "missing grid"
    assert scorer.evaluate(event("F4NJU ON4ABC -04"), CandidateKind.DIRECT_CALLER).accepted
    scorer.update_local_grid("")
    assert not scorer.evaluate(event("CQ JA1XYZ PM95"), CandidateKind.CQ).accepted


def test_session_report_pairs_are_unique():
    ledger = SessionDiagnostics()
    for call, sent, received in [("S51DD", "-11", "-04"), ("S51DD", "-11", "-04"),
                                 ("JA1XYZ", "+01", "-03"), ("ON4ABC", "59", "59"), ("DL1ABC", "-10", "")]:
        ledger.note_reports(replace(qso_logged(call), report_sent=sent, report_received=received))
    values = ledger.snapshot()
    assert values["report_count"] == 2 and values["report_delta"] == 1.5
    assert values["last_reports"] == (1, -3)


def test_settings_round_trip(tmp_path):
    store = SettingsStore(tmp_path / "prefs.json")
    assert store.load().cq_mode == "off"
    store.save(UserSettings(do_not_call={"dl1abc"}, ignore_incoming={"s51dd"}, blacklist={"on4abc"},
                            selection_strategy="distance", minimum_distance_km=5000, cq_mode="alternate", cq_free_audio=True))
    s = store.load()
    assert (s.do_not_call, s.ignore_incoming, s.blacklist) == ({"DL1ABC"}, {"S51DD"}, {"ON4ABC"})
    assert s.selection_strategy == "distance" and s.minimum_distance_km == 5000
    assert s.to_app_config(tmp_path / "log").autocq_enabled and s.cq_free_audio
    s.cq_mode = "invalid"
    assert not s.to_app_config(tmp_path / "log").autocq_enabled


def test_audio_occupied_or_clear():
    assert audio_channel({850}, 1000, True) == 1000
    assert audio_channel({851}, 1000, False) is None
    assert audio_channel({900}, 1000, True) != 1000
    assert audio_channel({901}, 1000, False) is None
    assert audio_channel(set(range(500, 2501, 100)), 1000, True) is None
    assert audio_channel({1000, 2000, 500, 2500}, 1000, True) == 1500


def test_auto_search_centres_in_a_gap_missed_by_the_old_25_hz_grid():
    occupied = set(range(500, 2201, 100)) | {2266, 2461, 2508}
    assert audio_channel(occupied, 1628, True) in (2363, 2364)
    assert audio_channel(occupied, 2363, False) is None
    assert audio_channel(occupied | {2360}, 1628, True) is None


def test_auto_search_clearance_limit_and_passband_edges():
    tones = set(range(500, 2201, 100)) | {2266, 2446, 2508}
    assert audio_channel(tones, 1628, True) == 2356
    assert audio_channel(tones | {2445}, 1628, True) is None
    assert audio_channel(set(range(590, 2501, 100)), 1000, True) == 500
    assert audio_channel(set(range(590, 2501, 100)) | {411}, 1000, True) is None
    assert audio_channel(set(range(500, 2401, 100)), 1000, True) == 2500


def _heard(cycle, seconds_ago, tone, **options):
    start = NOW - timedelta(seconds=seconds_ago)
    pkt = replace(decode("CQ ON4ABC JO20", -12, tone), decode_time=start.time(), **options)
    cycle.listen(pkt, start + timedelta(seconds=12))


def test_qsy_mid_period_does_not_authorize_an_early_cq_on_825_hz():
    cycle = CqCycle()
    rx = replace(status(""), dial_frequency=21_074_000, tx_df=1628, decoding=False)
    cycle.update_status(rx, NOW - timedelta(seconds=25.08))
    for tone in (1556, 2307, 468):
        _heard(cycle, 30, tone)
    for tone in (587, 2648, 1085, 1353, 1756, 276, 1445, 1969, 2227):
        _heard(cycle, 15, tone)
    cycle.update_status(rx, NOW)
    assert cycle.channel(NOW.timestamp(), True) is None
    assert len(cycle.periods) == 1
    assert 1556 in cycle.heard  # Partial RX can veto a frequency, never authorize CQ.


@pytest.mark.parametrize("ages", [(105, 75, 45, 15), (90, 75, 60, 30), (60, 45, 15), (90, 60, 30, 15)])
def test_cq_needs_both_parities_and_the_immediately_preceding_slot(ages):
    cycle = CqCycle()
    cycle.update_status(status(""), NOW - timedelta(seconds=125))
    for age in ages:
        _heard(cycle, age, 1600)
    cycle.update_status(status(""), NOW)
    assert cycle.channel(NOW.timestamp(), True) is None


def test_cq_retains_faint_signals_and_rechecks_before_each_call():
    cycle = CqCycle()
    rx = replace(status(""), tx_df=825)
    cycle.update_status(rx, NOW - timedelta(seconds=135))
    _heard(cycle, 105, 814, low_confidence=True)
    for age in (60, 45, 30, 15):
        _heard(cycle, age, 1756)
    cycle.update_status(rx, NOW)
    stamp = NOW.timestamp()
    assert cycle.channel(stamp, False) is None
    new = cycle.channel(stamp, True)
    assert new and abs(new - 814) >= 150
    cycle.requested(int(stamp), new, False)
    _heard(cycle, -15, new + 70)
    cycle.update_status(replace(rx, tx_df=new), NOW + timedelta(seconds=30))
    assert cycle.channel(stamp + 30, False) is None
    assert abs(cycle.channel(stamp + 30, True) - new - 70) >= 150
    assert 814 not in cycle.heard


def test_cq_late_old_slot_is_a_veto_only_and_ignores_replays():
    cycle = CqCycle()
    cycle.update_status(status(""), NOW - timedelta(seconds=100))
    old = replace(decode("CQ ON4ABC JO20", -12, 820), decode_time=(NOW - timedelta(seconds=45)).time())
    cycle.listen(old, NOW)
    cycle.listen(replace(old, is_new=False, delta_frequency=1500), NOW)
    assert set(cycle.heard) == {820} and not cycle.periods


def test_cq_on_500_hz_avoids_same_sequence_454_hz_heard_90_seconds_ago():
    cycle = CqCycle()
    rx = replace(status(""), tx_df=500)
    cycle.update_status(rx, NOW - timedelta(seconds=125))
    _heard(cycle, 120, 453)
    _heard(cycle, 90, 454)
    for age in (60, 45, 30, 15):
        _heard(cycle, age, 1900)
    cycle.update_status(rx, NOW)
    stamp = NOW.timestamp() + 0.698
    assert cycle.channel(stamp, False) is None
    assert abs(cycle.channel(stamp, True) - 454) >= 150
    assert 453 in cycle.heard


def test_rx_after_transmission_cannot_count_a_partial_slot():
    cycle = CqCycle()
    rx = status("")
    cycle.update_status(rx, NOW - timedelta(seconds=65))
    for age in (60, 45, 30):
        _heard(cycle, age, 1900)
    cycle.update_status(replace(rx, transmitting=True), NOW - timedelta(seconds=16))
    cycle.update_status(rx, NOW - timedelta(seconds=13))
    _heard(cycle, 15, 454)
    cycle.update_status(rx, NOW)
    assert 454 in cycle.heard and len(cycle.periods) == 3
    assert cycle.channel(NOW.timestamp(), True) is None


@pytest.mark.parametrize("alternate, step", [(False, 30), (True, 60)])
def test_cq_changes_parity_only_after_three_unanswered_calls(alternate, step):
    cq = CqCycle()
    start = int(NOW.timestamp())
    for i in range(7):
        slot = start + i * step + (i // 3) * 15
        assert cq.on_parity(slot)
        assert not cq.on_parity(slot + 15)
        cq.requested(slot, 1000, alternate)
        assert cq.next_at == slot + step + (15 if i % 3 == 2 else 0)
    assert cq.attempts == 1


def test_cq_keeps_previous_automatic_tone_until_it_is_occupied():
    cq = CqCycle()
    rx = replace(status(""), tx_df=1618)
    cq.update_status(rx, NOW - timedelta(seconds=130))
    cq.requested(int(NOW.timestamp()) - 90, 1618, False)
    for age in (60, 45, 30, 15):
        _heard(cq, age, 1528)
    cq.update_status(rx, NOW)
    assert cq.channel(NOW.timestamp(), True) == 1618
    assert cq.channel(NOW.timestamp(), False) is None
    _heard(cq, 15, 1529)
    assert cq.channel(NOW.timestamp(), True) == 500
    cq.update_status(replace(rx, dial_frequency=21_074_000), NOW)
    assert cq.attempts == 0 and cq.next_at == 0 and not cq.pending_audio


@pytest.mark.parametrize("audio,call", [(499, "F4NJU"), (2501, "F4NJU"), (1500, ""), (1500, "F4NJU/P")])
def test_protocol_rejects_bad_values(audio, call):
    with pytest.raises(ProtocolError):
        serialize_cq_once(3, "WSJT-X", 14074000, audio, int(NOW.timestamp()), call)


def radio(mode="cq", revision=EXPECTED_REVISION, endpoint=ENDPOINT, search=True):
    transport = FakeTransport()
    ctl = WsjtxUdpControl(transport, 15, local_callsign="F4NJU", armed=False)
    app = AutopilotRuntime(AppConfig(autocq_enabled=mode != "off", cq_mode=mode, cq_free_audio=search,
                                     adaptive_operation_enabled=False, candidate_collection_seconds=0.25), control=ctl)
    at = NOW - timedelta(seconds=65)
    app.handle(HeartbeatPacket(PacketHeader(2, 0, "WSJT-X"), 3, "3.2.0", revision), at, endpoint)
    app.handle(replace(status(""), decoding=False), at, endpoint)
    return app, transport


def populate(app, message="CQ ON4ABC JO20", *, revision=EXPECTED_REVISION):
    assert app.arm_control()
    for i in (60, 45, 30, 15):
        pkt = replace(decode(message, -1, 850), decode_time=(NOW - timedelta(seconds=i)).time())
        app.handle(pkt, NOW - timedelta(seconds=i - 12), ENDPOINT)
    app.handle(HeartbeatPacket(PacketHeader(2, 0, "WSJT-X"), 3, "3.2.0", revision),
               NOW - timedelta(seconds=2), ENDPOINT)
    app.handle(replace(status(""), decoding=False), NOW - timedelta(seconds=1), ENDPOINT)


def commands(transport):
    return [int.from_bytes(data[8:12], "big") for data, _ in transport.sent]


@pytest.mark.parametrize("revision,endpoint", [
    ("260818-AP1", ENDPOINT),
    ("260818-AP1-CQ1-R3", ENDPOINT),
    ("AP1-CQ1", ("192.0.2.1", 2237)),
    (EXPECTED_REVISION, ("192.0.2.1", 2237)),
])
def test_incompatible_engine_cannot_arm(revision, endpoint):
    app, wire = radio(revision=revision, endpoint=endpoint)
    assert not app.arm_control()
    assert not app.control.armed and 26 not in commands(wire)


@pytest.mark.parametrize("revision", ["260818-AP1-CQ1", "260818-AP1-CQ1-R1", EXPECTED_REVISION])
def test_cq_wire_single_shot_until_return_to_rx(revision):
    app, wire = radio(revision=revision)
    populate(app, revision=revision)
    app.handle(None, NOW)
    assert commands(wire).count(26) == 1
    data = next(raw for raw, _ in wire.sent if int.from_bytes(raw[8:12], "big") == 26)
    audio = app.cq.pending_audio
    assert 500 <= audio <= 2500 and abs(audio - 850) >= 150
    assert data == struct.pack(">IIII6sQHII5s", MAGIC, 2, 26, 6, b"WSJT-X", 14074000, audio,
                               int(NOW.timestamp()), 5, b"F4NJU")
    app.handle(None, NOW + timedelta(milliseconds=200))
    tx = replace(status(""), decoding=False, tx_enabled=True, transmitting=True, tx_df=audio, tx_message="CQ F4NJU JN18")
    app.handle(tx, NOW + timedelta(seconds=1), ENDPOINT)
    assert app.cq.tx_seen
    app.handle(replace(tx, tx_enabled=False, transmitting=False), NOW + timedelta(seconds=13), ENDPOINT)
    assert not app.cq.pending_slot and app.control.armed and commands(wire).count(26) == 1


@pytest.mark.parametrize("block", ["expired", "swr", "other_band", "busy", "watchdog", "wrong_call", "disarm",
                                   "clear", "stale", "scheduled", "audio", "tx", "incomplete", "profile"])
def test_cq_blockers(block):
    app, wire = radio(search=block != "audio")
    populate(app)
    update = dict(busy={"decoding": True}, watchdog={"tx_watchdog": True}, wrong_call={"de_call": "K1ABC"},
                  other_band={"dial_frequency": 7074000}, tx={"transmitting": True})
    if block in update:
        app.handle(replace(app.cq.status, **update[block]), NOW - timedelta(seconds=1), ENDPOINT)
    if block == "swr":
        app._swr_excluded_bands.add("20m")
    if block == "expired":
        app._last_heartbeat_at = NOW - timedelta(seconds=36)
    if block == "disarm":
        app.control.disarm()
    if block == "clear":
        app.cq.heard.clear()
        app.cq.periods.clear()
    if block == "stale":
        app.cq.status_at -= 100
    if block == "scheduled":
        app.config = replace(app.config, forced_band_hopping_enabled=True, forced_band_hop_bands=("20m",),
                             rotation_windows={"20m": "13:00-14:00"})
    if block == "incomplete":
        app.cq.periods.pop()
    if block == "profile":
        app.control.profile_pending = True
    app.handle(None, NOW)
    assert 26 not in commands(wire)


def test_busy_band_wait_is_logged_once_then_clear_gap_sends_one_cq(caplog):
    app, wire = radio()
    populate(app)
    stamp = int(NOW.timestamp())
    app.cq.heard = dict.fromkeys(set(range(500, 2201, 100)) | {2266, 2360, 2461, 2508}, stamp - 15)
    with caplog.at_level("INFO"):
        app.handle(None, NOW)
        app.handle(None, NOW + timedelta(milliseconds=100))
    assert 26 not in commands(wire)
    assert caplog.text.count("[CQ] wait") == 1
    assert "90 Hz" in app.cq.notice
    del app.cq.heard[2360]
    app.handle(None, NOW + timedelta(milliseconds=250))
    assert commands(wire).count(26) == 1
    assert app.cq.pending_audio in (2363, 2364)


def test_missing_cq_confirmation_halts_and_disarms():
    app, wire = radio()
    populate(app)
    app.handle(None, NOW)
    app.handle(None, NOW + timedelta(seconds=4))
    assert not app.control.armed and 8 in commands(wire)
    assert commands(wire).count(26) == 1


def test_direct_precedes_cq():
    app, wire = radio()
    populate(app)
    app.handle(decode("F4NJU S51DD -10", -10, 1700), NOW - timedelta(milliseconds=500), ENDPOINT)
    app.handle(None, NOW)
    assert 26 not in commands(wire) and 4 in commands(wire)


def _spot_on_15m(app, kind):
    spot = HuntRemoteSpot("TM85VGC", "15m", NOW, 21_075_900, transmitter_grid="IO91AA", receiver_grid="JN28AA")
    if kind == "rare":
        app.set_reply_rare_targets((target("TM85VGC", "15m"),))
        app.set_remote_hunt_enabled(True)
        assert app.note_hunt_remote_spot(spot)
    else:
        app.set_unconfirmed_dxcc_follow_enabled(True)
        assert app.note_unconfirmed_dxcc_remote_spot(spot)


@pytest.mark.parametrize("kind", ["rare", "dxcc"])
@pytest.mark.parametrize("mode", ["cq", "alternate", "off"])
def test_passive_spots_never_retune_cq_only(mode, kind, monkeypatch):
    monkeypatch.setattr("wsjtx_autopilot.runtime_support.hunt.mqtt_path_probability", lambda *_: 85)
    app, wire = radio(mode=mode)
    app.config = replace(app.config, allowed_auto_hop_bands=("20m", "15m"))
    assert app.arm_control()
    app.handle(HeartbeatPacket(PacketHeader(2, 0, "WSJT-X"), 3, "3.2.0", EXPECTED_REVISION),
               NOW - timedelta(seconds=2), ENDPOINT)
    app.handle(replace(status(""), decoding=False), NOW - timedelta(seconds=1), ENDPOINT)
    _spot_on_15m(app, kind)
    app.handle(None, NOW + timedelta(seconds=1))
    if mode != "cq":
        assert app._pending_dial_frequency.frequency_hz == 21_074_000
        return
    assert app._pending_dial_frequency is None and not app._unconfirmed_dxcc_target
    assert not set(commands(wire)) & {4, 20, 26}
    app.handle(decode("F4NJU TM85VGC -08", -8, 1600), NOW + timedelta(seconds=2), ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=3))
    assert 4 in commands(wire) and 20 not in commands(wire)


def test_cq_only_does_not_call_a_prioritized_spotted_station():
    app, wire = radio()
    app.config = replace(app.config, allowed_auto_hop_bands=("20m", "15m"))
    populate(app)
    app.engine.session_priority = "TM85VGC"
    app.set_reply_rare_targets((target("TM85VGC", "20m"),))
    app.set_remote_hunt_enabled(True)
    assert app.note_hunt_remote_spot(HuntRemoteSpot("TM85VGC", "20m", NOW))
    app.handle(decode("CQ TM85VGC JN18", -10, 1600), NOW - timedelta(milliseconds=500), ENDPOINT)
    app.handle(None, NOW)
    assert 4 not in commands(wire) and 26 in commands(wire)


def test_explicit_dx_hunt_suspends_cq_and_stopping_it_restores_direct_only():
    app, wire = radio()
    app.config = replace(app.config, allowed_auto_hop_bands=("20m", "15m"))
    populate(app)
    app.engine.dx.configure(True, "TM85VGC", "personal,dxcc,special")
    assert app.note_dx_spot(HuntRemoteSpot("TM85VGC", "15m", NOW), NOW)
    app.handle(None, NOW)
    assert app._pending_dial_frequency.source == "dx"
    assert 26 not in commands(wire)
    app.handle(replace(status(""), dial_frequency=21_074_000, decoding=False), NOW + timedelta(seconds=1), ENDPOINT)
    app.engine.dx.configure(False, "", "personal,dxcc,special")
    app.set_reply_rare_targets((target("TM85VGC", "20m"),))
    app.set_remote_hunt_enabled(True)
    assert app.note_hunt_remote_spot(HuntRemoteSpot("TM85VGC", "20m", NOW + timedelta(seconds=2)))
    app.handle(None, NOW + timedelta(seconds=3))
    assert app._pending_dial_frequency is None and app._cq_turn(NOW + timedelta(seconds=3))


def test_cq_only_keeps_scheduled_rotation_when_a_spot_is_pending():
    app, wire = radio()
    app.config = replace(app.config, allowed_auto_hop_bands=("20m", "40m", "15m"),
                         forced_band_hopping_enabled=True, forced_band_hop_bands=("20m", "40m"),
                         forced_band_hop_interval_minutes=20, propagation_band_filter_enabled=False)
    populate(app)
    _spot_on_15m(app, "rare")
    app._start_forced_band_hop_dwell("20m", NOW - timedelta(minutes=20))
    app.handle(None, NOW)
    assert app._pending_dial_frequency.source == "forced"
    assert app._pending_dial_frequency.frequency_hz == 7_074_000
    assert 26 not in commands(wire)


def test_alternate_reserves_only_cq_sequence():
    app, _ = radio(mode="alternate")
    assert app._cq_turn(NOW - timedelta(seconds=3))
    assert not app._cq_turn(NOW + timedelta(seconds=26))
    assert app._cq_turn(NOW + timedelta(seconds=59))


def test_alternate_reserves_the_new_parity_and_keeps_a_reply_cycle():
    app, _ = radio(mode="alternate")
    for offset in (0, 60, 120):
        app.cq.requested(int(NOW.timestamp()) + offset, 1500, True)
    assert not app._cq_turn(NOW + timedelta(seconds=176))
    assert app._cq_turn(NOW + timedelta(seconds=192))
    assert not app._cq_turn(NOW + timedelta(seconds=221))
    assert app._cq_turn(NOW + timedelta(seconds=252))


def test_direct_after_third_cq_cancels_the_pending_parity_change():
    app, wire = radio()
    populate(app)
    for offset in (-90, -60, -30):
        app.cq.requested(int(NOW.timestamp()) + offset, 1500, False)
        app.cq.pending_slot = 0
    assert app.cq.on_parity(int(NOW.timestamp()) + 15)
    pkt = replace(decode("F4NJU S51DD -10", -10, 1700), decode_time=(NOW - timedelta(seconds=15)).time())
    app.handle(pkt, NOW - timedelta(milliseconds=500), ENDPOINT)
    app.handle(None, NOW)
    assert 4 in commands(wire) and 26 not in commands(wire)
    assert app.cq.attempts == 0 and app.cq.on_parity(int(NOW.timestamp()))


@pytest.mark.parametrize("mode, expected", [
    ("cq", [0, 30, 60, 105, 135, 165, 210]),
    ("alternate", [0, 60, 120, 195, 255, 315, 390]),
])
def test_two_parity_changes_with_only_actual_rx_slots_on_memory_transport(mode, expected):
    app, wire = radio(mode=mode)
    populate(app)
    offsets = []
    rx = replace(status(""), decoding=False)
    for offset in range(0, expected[-1] + 15, 15):
        begin = NOW + timedelta(seconds=offset)
        app.handle(HeartbeatPacket(PacketHeader(2, 0, "WSJT-X"), 3, "3.2.0", EXPECTED_REVISION),
                   begin, ENDPOINT)
        app.handle(rx, begin, ENDPOINT)
        app.handle(None, begin + timedelta(milliseconds=150))
        if app.cq.pending_slot:
            offsets.append(offset)
            assert app.cq.pending_slot == int(begin.timestamp())
            attempts, odd = app.session_diagnostic_snapshot()["cq_series"]
            assert attempts == (len(offsets) - 1) % 3 + 1 and odd == bool((len(offsets) // 3) % 2)
            rx = replace(rx, tx_df=app.cq.pending_audio)
            tx = replace(rx, transmitting=True, tx_enabled=True, tx_message="CQ F4NJU JN18")
            app.handle(tx, begin + timedelta(seconds=1), ENDPOINT)
            app.handle(rx, begin + timedelta(seconds=14), ENDPOINT)
        else:
            pkt = replace(decode("ON4ABC S51DD -12", -12, 850), decode_time=begin.time())
            app.handle(pkt, begin + timedelta(seconds=13), ENDPOINT)
    assert offsets == expected
    assert commands(wire).count(26) == 7 and app.control.armed
    assert [int.from_bytes(raw[-13:-9], "big") - int(NOW.timestamp()) for raw, _ in wire.sent
            if int.from_bytes(raw[8:12], "big") == 26] == offsets


def test_odd_cq_still_needs_a_fresh_decode_and_a_primary_dial():
    app, wire = radio()
    populate(app)
    for offset in (-90, -60, -30):
        app.cq.requested(int(NOW.timestamp()) + offset, 1500, False)
        app.cq.pending_slot = 0
    app.handle(None, NOW)
    app.handle(None, NOW + timedelta(seconds=15))
    assert 26 not in commands(wire)
    app.handle(replace(status(""), dial_frequency=14090000, decoding=False),
               NOW + timedelta(seconds=15.1), ENDPOINT)
    assert not app.control.armed and 26 not in commands(wire)


def test_disarm_blocks_pending_cq():
    app, wire = radio()
    populate(app)
    app.handle(None, NOW)
    app.request_stop_after_qso()
    assert not app.control.armed and commands(wire).count(8) == 1
    assert not app.cq.pending_slot
    app.handle(None, NOW + timedelta(seconds=30))
    assert commands(wire).count(26) == 1


def test_change_during_cq_faults_immediately():
    app, wire = radio()
    populate(app)
    app.handle(None, NOW)
    app.handle(replace(app.cq.status, dial_frequency=7074000), NOW + timedelta(seconds=1), ENDPOINT)
    assert not app.control.armed and 8 in commands(wire)


def test_tx_does_not_finish():
    app, wire = radio()
    populate(app)
    app.handle(None, NOW)
    tx = replace(app.cq.status, tx_enabled=True, transmitting=True, tx_df=app.cq.pending_audio, tx_message="CQ F4NJU JN18")
    app.handle(tx, NOW + timedelta(seconds=1), ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=17))
    assert not app.control.armed and 8 in commands(wire)


def test_no_auto_cq_by_default():
    app, wire = radio(mode="off")
    assert app.arm_control()
    for i in range(120):
        app.handle(None, NOW + timedelta(seconds=i))
    assert not app.cq.pending_slot and 26 not in commands(wire)


def test_invalid_or_replayed_packets_cannot_supply_a_free_channel():
    cycle = CqCycle()
    cycle.update_status(status(""), NOW)
    packet = decode("CQ ON4ABC JO20", 0, 1000)
    for changes in ({"is_new": False}, {"off_air": True}, {"mode": "+"}, {"low_confidence": True},
                    {"header": PacketHeader(2, 2, "Other")}):
        cycle.listen(replace(packet, **changes), NOW)
    assert not cycle.periods
    assert cycle.channel(NOW.timestamp(), True) is None


def test_old_settings_archive_still_opens(tmp_path, monkeypatch):
    import json

    from wsjtx_autopilot.config import backup
    monkeypatch.setattr(backup, "_unprotect", lambda data: data)
    previous = json.loads(backup._payload(UserSettings(blacklist={"S51DD"}), "en"))
    for name in ("cq_mode", "cq_free_audio", "minimum_distance_km", "selection_strategy", "do_not_call", "ignore_incoming"):
        del previous["settings"][name]
    path = tmp_path / "old"
    path.write_bytes(backup._HEADER + json.dumps(previous, sort_keys=True).encode())
    s, lang = backup.read_backup(path)
    assert s.blacklist == {"S51DD"} and lang == "en" and s.cq_mode == "off"


def test_preview_features_are_translated_and_qrz_is_click_only(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from wsjtx_autopilot.gui.main_window import MainWindow, SettingsDialog

    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr("wsjtx_autopilot.gui.main_window.list_supported_radios", lambda *_: [])
    qt = QApplication.instance() or QApplication([])
    ui = MainWindow(preview=True)
    opened = []
    monkeypatch.setattr("wsjtx_autopilot.gui.main_window.QDesktopServices.openUrl", lambda url: opened.append(url.toString()))
    prefs = SettingsDialog(UserSettings(cq_mode="alternate", cq_free_audio=True), ui)
    try:
        assert not hasattr(prefs, "cq_mode") and not hasattr(prefs, "cq_free_audio")
        panel = ui.cq_panel
        ui.operation_tabs.setCurrentWidget(panel)
        assert panel.free_audio.isEnabled()
        assert set(panel.modes) == {"cq", "alternate", "mix"}
        assert all(b.isEnabled() for b in panel.modes.values())
        assert panel.group.checkedButton() is panel.modes["cq"]
        panel.modes["alternate"].click()
        panel.free_audio.click()
        panel.apply.click()
        assert ui._settings.cq_mode == "alternate" and ui._settings.cq_free_audio
        prefs.strategy.setCurrentIndex(2)
        prefs.min_km.setValue(3500)
        prefs.ignore_incoming.setText("on4abc")
        prefs.do_not_call.setText("DL1ABC, EA1XYZ")
        saved = prefs.settings()
        assert saved.cq_mode == "alternate" and saved.cq_free_audio
        assert saved.selection_strategy == "distance" and saved.minimum_distance_km == 3500
        assert saved.do_not_call == {"DL1ABC", "EA1XYZ"} and saved.ignore_incoming == {"ON4ABC"}
        ui.language.choose("en")
        ui.language.apply(prefs)
        assert prefs.strategy.currentText() == "Farthest first"
        assert panel.modes["alternate"].text() == "Alternate CQ and replies"
        assert panel.selection == ("alternate", True) and not panel.dirty
        ui._show_session_diagnostics({"waiting": (("ON4ABC", 17, "20m", True),),
                                      "last_reports": (-14, -2), "report_count": 1, "report_delta": 12})
        assert "17 s" in ui.pending_direct_label.text() and "fresh decode" in ui.pending_direct_label.text()
        assert "+12 dB" in ui.session_diagnostics.text()
        ui._show_qso("QSO_ACTIVE", "S51DD", "-", "-", 0, 0, 0, 0, "")
        assert not ui.qrz_button.isHidden() and not opened
        ui.qrz_button.click()
        assert opened == ["https://www.qrz.com/db/S51DD"]
        ui._show_qso("IDLE", "-", "-", "-", 0, 0, 0, 0, "")
        assert ui.qrz_button.isHidden()
    finally:
        prefs.close()
        ui.close()
        qt.processEvents()


def test_cq_main_tab_apply_cancel_restore_and_arming(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from wsjtx_autopilot.gui.main_window import MainWindow

    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    qt = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "profile.json")
    ui = MainWindow(store, preview=True)
    panel = ui.cq_panel
    restarts, arms = [], []
    ui.apply_settings_requested.connect(restarts.append)
    ui.arm_requested.connect(lambda: arms.append(True))
    for name in ("_restart_special_refresh_timer", "_restart_wavelog_refresh_timer", "_refresh_special_calls",
                 "_refresh_wavelog_lotw", "_reconcile_reply_pollers"):
        monkeypatch.setattr(ui, name, lambda *_: None)
    monkeypatch.setattr("wsjtx_autopilot.gui.main_window.set_file_log_level", lambda *_: None)
    try:
        ui.resize(820, 540)
        ui.show()
        ui.operation_tabs.setCurrentWidget(panel)
        qt.processEvents()
        assert ui.operation_tabs.tabText(ui.operation_tabs.currentIndex()) == "CQ"
        assert not store.path.exists() and not panel.dirty
        panel.free_audio.click()
        assert panel.selection == ("cq", True) and panel.dirty
        ui.operation_tabs.setCurrentIndex(0)
        assert not arms and panel.dirty
        panel.cancel.click()
        assert panel.selection == ("cq", False) and not panel.dirty
        ui.operation_tabs.setCurrentWidget(panel)
        ui._preview = False  # Exercise the real save path without a worker or radio.
        panel.free_audio.click()
        panel.apply.click()
        assert not panel.dirty and not restarts
        assert store.load().cq_mode == "cq" and store.load().cq_free_audio
        assert "CQ et appels directs" in ui.reply_mode_summary.text()
        ui._show_armed(True)
        ui._show_session_diagnostics({"cq": ("CQ · pause", 2364), "cq_series": (3, True)})
        assert [label.text() for label in panel.values] == ["CQ · pause", "2364 Hz", "3 / 3", "Impaire"]
        assert not panel.modes["mix"].isEnabled()
        panel.modes["mix"].click()
        assert not panel.free_audio.isEnabled() and not panel.apply.isEnabled()
        assert panel.selection == ("cq", True)
        ui.language.choose("en")
        assert panel.values[-1].text() == "Odd" and panel.values[0].text() == "CQ · paused"
        ui._show_armed(False)
        ui._show_session_diagnostics({})
        assert panel.values[0].text() == "Disarmed"
        ui._apply_settings(replace(ui._settings, cq_mode="alternate"), restoring=True)
        assert panel.selection == ("alternate", True) and not arms
        assert not ui._armed and len(restarts) == 1
        panel.modes["mix"].click()
        assert panel.selection == ("mix", True) and panel.dirty
        panel.cancel.click()
        assert panel.selection == ("alternate", True) and not panel.dirty
        assert ui._apply_cq("off", True)
        saved = store.load()
        assert saved.cq_mode == "off" and saved.cq_free_audio
        assert not saved.to_app_config(tmp_path / "log").autocq_enabled and not arms
        assert len(restarts) == 1 and not panel.dirty
        assert panel.selection == ("alternate", True)
    finally:
        ui._preview = True
        ui.close()
        qt.processEvents()


@pytest.mark.parametrize("mode", ["cq", "alternate"])
@pytest.mark.parametrize("band,dial", [
    ("80m", 3567000), ("40m", 7056000), ("30m", 10131000), ("20m", 14090000),
    ("17m", 18095000), ("15m", 21091000), ("12m", 24911000), ("10m", 28091000), ("6m", 50323000),
])
def test_secondary_dials_never_become_cq_primaries(mode, band, dial):
    from wsjtx_autopilot.engine.adaptive import PRIMARY_FT8_DIALS

    app, wire = radio(mode=mode)
    app.config = replace(app.config, auto_hop_band_frequencies={band: {"FT8": dial}})
    assert app._scan_frequencies(band, "FT8") == (PRIMARY_FT8_DIALS[band],)
    assert app._band_frequency(band, "FT8") != dial
    app.handle(replace(status(""), dial_frequency=dial), NOW - timedelta(seconds=2), ENDPOINT)
    assert not app.arm_control()
    assert not app.control.armed and "principales" in app.arm_failure
    assert not app._request_band_change(band, dial, NOW, "dx")
    assert not set(commands(wire)) & {4, 20, 24, 26}


@pytest.mark.parametrize("mode", ["cq", "alternate"])
def test_secondary_manual_qsy_disarms_and_blocks_direct_reply(mode):
    app, wire = radio(mode=mode)
    populate(app)
    app.handle(replace(status(""), dial_frequency=14090000), NOW, ENDPOINT)
    app.handle(decode("F4NJU ON4ABC -04", -2, 1000), NOW, ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=1))
    assert not app.control.armed
    assert not set(commands(wire)) & {4, 24, 26}


def test_cq_start_qsy_uses_actual_primary_even_with_override():
    app, wire = radio()
    app.config = replace(app.config, auto_hop_band_frequencies={"20m": {"FT8": 14090000}})
    secondary = replace(status(""), dial_frequency=14090000, decoding=False)
    app.handle(secondary, NOW - timedelta(seconds=2), ENDPOINT)
    assert app.arm_control("20m")
    assert app._pending_dial_frequency.frequency_hz == 14074000
    app.handle(secondary, NOW - timedelta(seconds=1), ENDPOINT)
    assert app.control.armed and app.control.profile_pending
    app.handle(replace(secondary, dial_frequency=14074000), NOW, ENDPOINT)
    assert app.control.armed and not app.control.profile_pending
    assert not set(commands(wire)) & {4, 24, 26}


def test_cq_adapter_rejects_non_primary_even_when_armed():
    app, wire = radio()
    assert app.arm_control()
    assert not app.control.send_cq_once("WSJT-X", 14090000, 1200, int(NOW.timestamp()), NOW)
    app.control.observe(replace(status(""), dial_frequency=14090000), ENDPOINT)
    assert not app.control.send_cq_once("WSJT-X", 14074000, 1200, int(NOW.timestamp()), NOW)
    assert not app.control.set_tune("WSJT-X", True)
    assert 26 not in commands(wire)


def test_reply_only_keeps_existing_scan_channels():
    app, _ = radio(mode="off")
    assert app._scan_frequencies("20m", "FT8") == (14074000, 14090000)


def test_cq_checks_live_cat_dial():
    from types import SimpleNamespace
    app, wire = radio()
    populate(app)
    app.ftx1_band_drive = SimpleNamespace(cat=SimpleNamespace(read_frequency=lambda: 14090000))
    app._try_cq(NOW)
    assert not app.control.armed and 26 not in commands(wire)


def test_ra4y_reply_to_confirmed_cq_clears_only_passive_busy():
    app, wire = radio()
    populate(app)
    prior = replace(decode("SY1BKQ RA4Y 73", -3, 1814), decode_time=(NOW - timedelta(seconds=15)).time())
    app.handle(prior, NOW - timedelta(seconds=1), ENDPOINT)
    assert app.engine.cooldown_for("RA4Y", NOW).passive
    app.handle(None, NOW)
    assert commands(wire).count(26) == 1
    tx = replace(status(""), decoding=False, tx_enabled=True, transmitting=True,
                 tx_df=app.cq.pending_audio, tx_message="CQ F4NJU JN29")
    app.handle(tx, NOW + timedelta(seconds=1), ENDPOINT)
    app.handle(replace(tx, tx_enabled=False, transmitting=False), NOW + timedelta(seconds=13), ENDPOINT)
    assert app.cq.last_tx_slot == NOW.timestamp()
    answer = replace(decode("F4NJU RA4Y LO35", -1, 1813), decode_time=(NOW + timedelta(seconds=15)).time())
    at = NOW + timedelta(seconds=27)
    assert not app.cq.is_reply_period(prior, at)
    app.handle(answer, at, ENDPOINT)
    chosen = app.handle(None, at + timedelta(milliseconds=550))
    assert chosen.station == "RA4Y" and commands(wire).count(4) == 1
    assert commands(wire).count(26) == 1
    assert app.cq.diagnostics(at, True)["outcomes"] == ["TX confirmé"]


@pytest.mark.parametrize("reason", ["busy", "aborted", "ignored"])
def test_direct_reply_does_not_override_other_guards(reason):
    from wsjtx_autopilot.engine.models import CooldownKind
    scorer = CandidateScorer(ScoringPreferences(ignore_incoming={"RA*"} if reason == "ignored" else set()))
    engine = DecisionEngine(AppConfig(candidate_collection_seconds=0), scorer=scorer)
    busy = event("SY1BKQ RA4Y 73", -3, identity="busy")
    answer = event("F4NJU RA4Y LO35", -1, identity="answer")
    engine.note_station_working_other(busy)
    if reason == "aborted":
        engine._set_station_cooldown("RA4Y", NOW, 180, CooldownKind.REMOTE_BUSY_OTHER_QSO, "abandoned")
        engine.note_station_working_other(busy)
    if reason != "busy":
        answer = replace(answer, observed_at=NOW + timedelta(seconds=30), period=answer.period + 2)
    assert engine.observe(answer, answer.observed_at, answering_cq=True) is None


@pytest.mark.parametrize("text,expected", [("CQ EA7CTA IM66", 4), ("F4NJU RA4Y LO35", 4), ("S51DD DL1ABC -04", 26)])
def test_mix_selects_before_cq_and_never_sends_both(text, expected):
    app, wire = radio("mix")
    populate(app, "K1ABC ON4ABC -08")
    pkt = replace(decode(text, -5, 1510), decode_time=(NOW - timedelta(seconds=15)).time())
    app.handle(pkt, NOW - timedelta(milliseconds=100), ENDPOINT)
    app.handle(None, NOW)
    assert 26 not in commands(wire)
    app.handle(None, NOW + timedelta(milliseconds=450))
    assert [cmd for cmd in commands(wire) if cmd in (4, 26)] == [expected]


def test_cq_diagnostics_count_each_slot_once_and_measure_end():
    from wsjtx_autopilot.engine.cq_cycle import audio_gaps
    assert audio_gaps({400, 800, 980, 2540}, 90) == [(500, 710), (890, 890), (1070, 2450)]
    app, wire = radio()
    populate(app)
    app.handle(replace(status(""), decoding=True), NOW - timedelta(seconds=2), ENDPOINT)
    for ms in (0, 150, 500, 900):
        app.handle(None, NOW + timedelta(milliseconds=ms))
    app.handle(replace(status(""), decoding=False), NOW + timedelta(milliseconds=1100), ENDPOINT)
    stats = app.session_diagnostic_snapshot()["cq_stats"]
    assert stats["decode_ms"] == 1100 and stats["outcomes"] == ["Décodage en cours"]
    assert 26 not in commands(wire)
    assert not app.cq.diagnostics(NOW + timedelta(minutes=5), True)["outcomes"]


@pytest.mark.parametrize("rule", ["EA*", "DXCC:EA8", "DXCC:Canary Islands", "CONT:AF"])
def test_advanced_exclusions_preserve_direction_and_block_remote(rule):
    from wsjtx_autopilot.engine.dxcc import PrefixDxccResolver
    scorer = CandidateScorer(ScoringPreferences(do_not_call={rule}), PrefixDxccResolver())
    assert not scorer.dx_remote_allowed("EA8ABC", NOW)
    assert not scorer.evaluate(event("CQ EA8ABC IL18"), CandidateKind.CQ).accepted
    assert scorer.evaluate(event("F4NJU EA8ABC IL18"), CandidateKind.DIRECT_CALLER).accepted
    assert scorer.dx_remote_allowed("F5ABC", NOW)


def test_suffix_and_continent_exclusions():
    from wsjtx_autopilot.engine.scoring import valid_exclusion
    scorer = CandidateScorer(ScoringPreferences(blacklist={"*/R"}))
    assert not scorer.dx_remote_allowed("F5ABC/R", NOW)
    assert scorer.excluded("F5ABC/R", incoming=True)
    assert not scorer.excluded("F5ABC/P", incoming=True)
    assert all(valid_exclusion(k) for k in ("F5ABC", "RA*", "*/R", "CONT:AF", "DXCC:CANARY ISLANDS"))
    assert not any(valid_exclusion(k) for k in ("*", "CONT:XX", "DXCC:", "F*ABC", "*/"))


@pytest.mark.parametrize("kind", ["rare", "dxcc"])
def test_exclusion_prevents_spot_retune(kind, monkeypatch):
    monkeypatch.setattr("wsjtx_autopilot.runtime_support.hunt.mqtt_path_probability", lambda *_: 85)
    app, wire = radio("mix")
    app.config = replace(app.config, allowed_auto_hop_bands=("20m", "15m"))
    populate(app, "K1ABC ON4ABC -08")
    _spot_on_15m(app, kind)
    app.engine._scorer = CandidateScorer(ScoringPreferences(do_not_call={"TM*"}))
    app.handle(None, NOW)
    assert app._pending_dial_frequency is None and 20 not in commands(wire)


def test_mix_saved_and_secondary_blocked(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(cq_mode="mix"))
    assert store.load().cq_mode == "mix"
    app, wire = radio("mix")
    app.handle(replace(status(""), dial_frequency=14_090_000), NOW, ENDPOINT)
    assert not app.arm_control() and 26 not in commands(wire)


def test_separate_parities_prefer_wider_slot_and_recheck_before_cq():
    cycle = CqCycle()
    rx = replace(status(""), tx_df=1500)
    cycle.update_status(rx, NOW - timedelta(seconds=70))
    for age in (60, 45, 30, 15):
        tones = range(500, 2501, 200) if age % 30 == 0 else [t for t in range(600, 2201, 200) if t != 1600]
        for tone in tones:
            _heard(cycle, age, tone)
        if age == 30:
            _heard(cycle, age, 1600)
    cycle.update_status(rx, NOW)
    stamp = NOW.timestamp()
    assert cycle.diagnostics(NOW, True)["margins"] == (100, 300)
    # Force the joint gap below 90 Hz while retaining a larger odd gap.
    _heard(cycle, 15, 2400)
    assert audio_channel(set(cycle.heard), -1, True) is None
    assert cycle.channel(stamp, True) is None and cycle.next_at == stamp + 15
    assert cycle.blocked_since is None
    _heard(cycle, 0, 1700)
    later = NOW + timedelta(seconds=15)
    cycle.update_status(rx, later)
    assert cycle.channel(stamp + 15, False) is None
    assert cycle.channel(stamp + 15, True) == 1600
    assert cycle.diagnostics(later, True)["margin"] == 200
    # A weak, uncertain decode must veto the same tone on either parity.
    _heard(cycle, 0, 1600, low_confidence=True)
    assert all(1600 in seq for seq in cycle.occupancy(stamp + 15))
    assert cycle.channel(stamp + 15, True) != 1600


def test_identical_tone_on_two_parities_expires_independently():
    cycle = CqCycle()
    cycle.update_status(status(""), NOW - timedelta(seconds=125))
    _heard(cycle, 120, 1575)
    _heard(cycle, 15, 1575)
    assert cycle.occupancy(NOW.timestamp()) == ({1575}, {1575})
    cycle.prune(NOW.timestamp() + 2)
    assert cycle.occupancy(NOW.timestamp() + 2) == (set(), {1575})
    cycle.start_band(NOW)
    assert cycle.occupancy(NOW.timestamp()) == (set(), set())


@pytest.mark.parametrize("rotation", ["off", "auto", "timed", "excluded"])
def test_busy_cq_hops_only_after_two_minutes_of_measured_congestion(rotation):
    app, wire = radio()
    populate(app)
    bands = ("20m", "17m", "15m")
    app.config = replace(app.config, automatic_band_hopping_enabled=rotation == "auto",
                         allowed_auto_hop_bands=bands, forced_band_hopping_enabled=rotation in ("timed", "excluded"),
                         forced_band_hop_bands=bands, forced_band_hop_interval_minutes=12)
    app._swr_excluded_bands.add("17m")
    if rotation == "excluded":
        app._swr_excluded_bands.add("15m")
    for step in range(5):
        now = NOW + timedelta(seconds=step * 30)
        for age in (60, 45, 30, 15):
            for tone in range(500, 2501, 150):
                _heard(app.cq, age - step * 30, tone)
        app.cq.update_status(replace(status(""), decoding=False), now)
        app._last_heartbeat_at = now
        app._try_cq(now)
        if step < 4:
            assert app._pending_dial_frequency is None
    pending = app._pending_dial_frequency
    assert 26 not in commands(wire)
    if rotation in ("timed", "auto"):
        assert pending and pending.frequency_hz == 21_074_000
    else:
        assert pending is None
    assert "17m" in app._swr_excluded_bands


def test_congestion_clock_needs_continuous_observation_and_resets_on_qso():
    app, _ = radio()
    populate(app)
    cycle = app.cq
    cycle.heard = dict.fromkeys(range(500, 2501, 100), int(NOW.timestamp()) - 15)
    assert cycle.channel(NOW.timestamp(), True) is None
    assert cycle.blocked_since == NOW.timestamp()
    stats = cycle.diagnostics(NOW, True)
    assert stats["margin"] == 50 and stats["gaps"] == []
    cycle.channel(NOW.timestamp() + 30, True)
    assert cycle.blocked_since is None
    cycle.channel(NOW.timestamp(), True)
    cycle.answered()
    assert cycle.blocked_since is None


def test_countdown_and_recent_refusals_do_not_change_selection():
    from wsjtx_autopilot.engine.models import EngineEvent, EngineEventKind

    app, wire = radio()
    assert app.arm_control()
    for call in ("F1AAA", "F2AAA", "F3AAA", "F4AAA", "F3AAA"):
        app.note_engine_event(EngineEvent(EngineEventKind.CANDIDATE_REFUSED, call, "worked today band=20m"))
    app.handle(replace(status(""), decoding=False), NOW - timedelta(seconds=60), ENDPOINT)
    data = app.session_diagnostic_snapshot()
    assert [row[0] for row in data["refusals"]] == ["F3AAA", "F4AAA", "F2AAA"]
    assert data["cq_stats"]["listen"] == 60 and data["cq_stats"]["opportunity"] == 60
    assert 26 not in commands(wire)
