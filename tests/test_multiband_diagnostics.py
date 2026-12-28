from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from test_control import ENDPOINT, NOW
from test_cq_cycle import commands, populate, radio
from test_dx_hunt import station
from test_runtime import NOW as DX_NOW
from test_runtime import decode, status

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.engine.scoring import CandidateScorer, ScoringPreferences
from wsjtx_autopilot.runtime import HuntRemoteSpot
from wsjtx_autopilot.session_replay import ReplayProfile, simulate
from wsjtx_autopilot.tx_incidents import validated_incident
from wsjtx_autopilot.worked.store import WorkedQsoStore


@pytest.mark.parametrize("exclude,expected", [(True, 7074000), (False, 21074000)])
def test_multiband_preserves_fallback_after_swr_exclusion(exclude, expected):
    app = station()
    app.config = replace(app.config, allowed_auto_hop_bands=("20m", "40m", "15m"))
    older = HuntRemoteSpot("EA7CTA", "40m", DX_NOW - timedelta(seconds=3), 7075123)
    newer = HuntRemoteSpot("EA7CTA", "15m", DX_NOW, 21075123)
    assert app.note_dx_spot(newer, DX_NOW)
    assert app.note_dx_spot(older, DX_NOW)
    assert not app.note_dx_spot(older, DX_NOW)
    assert len(app.engine.dx.spots) == 2
    if exclude:
        app._swr_excluded_bands.add("15m")
    app.handle(None, DX_NOW)
    assert app._pending_dial_frequency.frequency_hz == expected
    assert not app.control.actions
    app.engine.dx.finish(DX_NOW)
    assert not app.engine.dx.spots
    assert not app.note_dx_spot(older, DX_NOW)


def test_dx_spot_expires_independently():
    app = station()
    for band, age in (("40m", 12), ("20m", 0)):
        assert app.note_dx_spot(HuntRemoteSpot("EA7CTA", band, DX_NOW - timedelta(seconds=age)), DX_NOW)
    app.engine.dx.prune(DX_NOW + timedelta(seconds=2), 10)
    assert list(app.engine.dx.spots) == [("EA7CTA", "20m")]


def test_tx_capture_cq_missing_and_success():
    for confirmed in (False, True):
        app, wire = radio()
        populate(app)
        app.handle(None, NOW)
        if confirmed:
            tx = replace(status(""), decoding=False, tx_enabled=True, transmitting=True,
                         tx_df=app.cq.pending_audio, tx_message="CQ F4NJU JN18")
            app.handle(tx, NOW + timedelta(seconds=1), ENDPOINT)
        app.handle(None, NOW + timedelta(seconds=5))
        if confirmed:
            assert not app.tx_recorder.incidents and app.tx_recorder.pending is None
        else:
            incident, = app.tx_recorder.incidents
            assert validated_incident(incident)["cause"] == "cq_unconfirmed"
            assert "F4NJU" not in incident and "ON4ABC" not in incident


def test_disarmed_preview_does_not_replace_real_incidents_or_try_to_send(monkeypatch):
    app, wire = radio(mode="off")
    assert not app.control.armed
    monkeypatch.setattr(app.control, "execute", lambda *_: pytest.fail("disarmed preview reached control"))
    app.handle(decode("CQ TA1SW KN41", -10, 1400), NOW, ENDPOINT)
    proposal = app.handle(None, NOW + timedelta(seconds=1))
    assert proposal and proposal.station == "TA1SW"
    assert not app.tx_recorder.incidents and app.tx_recorder.pending is None
    assert not app.engine._pending_actions and not app.session_diagnostics.local_rejections
    assert not app.tx_trace and set(commands(wire)) <= {22}


def test_tx_capture_missing_reply_is_passive():
    app, wire = radio(mode="off")
    assert app.arm_control()
    app.handle(decode("CQ TA1SW KN41", -10, 1400), NOW, ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=1))
    sent = list(wire.sent)
    assert app.tx_recorder.pending
    app.handle(None, NOW + timedelta(seconds=34))
    incident, = app.tx_recorder.incidents
    assert "TA1SW" not in incident
    assert validated_incident(incident)["cause"] == "no_tx"
    # The existing level monitor may query AP1 (type 22), never repeat the reply.
    assert wire.sent[:len(sent)] == sent
    assert set(commands(wire)[len(sent):]) <= {22}


def test_replay_uses_frozen_settings_dx_and_only_earlier_qsos(tmp_path):
    db = tmp_path / "carnet #1.db"
    store = WorkedQsoStore(db)
    at = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
    for call, delay in (("ON4ABC", -60), ("EA7CTA", 60)):
        store.record(at.date(), call, "20m", "FT8", 14074000, at + timedelta(seconds=delay), "test")
    store.close()
    original = db.read_bytes()
    path = tmp_path / "ALL.TXT"
    path.write_text("""261226_100000 14.074 Rx FT8 10 0.1 980 CQ ON4ABC JO20
261226_100000 14.074 Rx FT8 -12 0.1 990 CQ EA7CTA IM66
261226_100000 14.074 Rx FT8 -3 0.1 1400 CQ DL1ABC JO30
""")
    app = station()
    scorer = CandidateScorer(ScoringPreferences(minimum_snr=-15, selection_strategy="signal"))
    profile = ReplayProfile.capture(app, scorer, db)
    scorer.preferences.minimum_snr = -5
    app.engine.dx.configure(False, "", "")
    assert simulate(path, "F4NJU", profile=profile)[0].selected == "EA7CTA"
    assert simulate(path, "F4NJU", profile=replace(profile, dx_targets=None))[0].selected == "DL1ABC"
    assert simulate(path, "F4NJU", profile=replace(profile, preferences=scorer.preferences))[0].selected == "DL1ABC"
    assert db.read_bytes() == original


def test_replay_never_creates_database(tmp_path):
    import sqlite3

    path = tmp_path / "ALL.TXT"
    path.touch()
    db = tmp_path / "missing.db"
    with pytest.raises(sqlite3.OperationalError):
        simulate(path, "F4NJU", profile=ReplayProfile(AppConfig(), ScoringPreferences(), db))
    assert not db.exists()
