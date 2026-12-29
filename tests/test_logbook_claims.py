"""Synthetic outbox races only. No logbook, radio, or network access."""
from dataclasses import replace
from datetime import timedelta, timezone

import pytest
from test_operating_tools import NOW, contact, fake_api, wave_row

from wsjtx_autopilot import logbooks
from wsjtx_autopilot.config import UserSettings
from wsjtx_autopilot.gui.logbook_queue import Outbox
from wsjtx_autopilot.wavelog import reconcile


def test_replayed_utc_instant_shares_a_job_but_real_contacts_stay_separate(tmp_path):
    out = Outbox(tmp_path / "jobs.db")
    first = contact(at="235945").packet
    local = first.time_on.astimezone(timezone(timedelta(hours=2)))
    packets = (
        first, replace(first, time_on=local, time_off=local, tx_frequency=14_076_321, dx_call=" dl1abc "),
        replace(first, mode="FT4"), replace(first, tx_frequency=7_075_123),
        replace(first, time_on=first.time_on + timedelta(minutes=5), time_off=first.time_off + timedelta(minutes=5)),
    )
    for packet in packets:
        out.enqueue(["one", "two"], *logbooks.record(packet, "F4NJU"))
    rows = out.history({}, "F4NJU")
    assert len(rows) == 8
    assert len({r.contact for r in rows}) == 4


@pytest.mark.parametrize("old_result,new_result", [("offline", "ok"), ("ok", "offline")])
def test_interrupted_attempt_cannot_finish_the_replacement(tmp_path, old_result, new_result):
    path = tmp_path / "jobs.db"
    first, second = Outbox(path), Outbox(path)
    c = contact()
    first.enqueue(["wave"], c.key, c.adif)
    job = first.take(["wave"])
    assert job and not second.take(["wave"])
    with first.connect() as db:
        db.execute("UPDATE jobs SET updated=0")
    assert second.retry_one("wave", c.key)
    replacement = second.take(["wave"])
    assert replacement
    assert not first.finish(job, old_result)
    row, = second.history({}, "F4NJU")
    assert row.state == "sending"
    assert second.finish(replacement, new_result)
    row, = first.history({}, "F4NJU")
    assert row.result == new_result
    with first.connect() as db:
        payload, = db.execute("SELECT adif FROM jobs").fetchone()
    assert payload == (None if new_result == "ok" else c.adif)


def test_one_manual_reservation_per_key(tmp_path):
    out = Outbox(tmp_path / "jobs.db")
    c = contact()
    reserved = out.reserve_wave("wave", [c, c])
    assert len(reserved) == 1


def test_stale_selection_never_picks_up_another_approved_payload(tmp_path):
    a = Outbox(tmp_path / "jobs.db")
    b = Outbox(a.path)
    original, edited = contact(), contact(freq="14.076")
    assert edited.key == original.key and edited.adif != original.adif
    key = original.key
    old = a.reserve_wave("wave", [original])[key]
    new = b.reserve_wave("wave", [edited])[key]
    assert not a.take_wave("wave", key, old)
    job = b.take_wave("wave", key, new)
    assert job.adif == edited.adif
    assert not b.take_wave("wave", key, new)
    assert b.finish(job, "duplicate")
    assert not a.reserve_wave("wave", [original])


@pytest.mark.parametrize("old_manual", [False, True])
def test_live_and_manual_attempts_share_the_same_counter(tmp_path, old_manual):
    a = Outbox(tmp_path / "jobs.db")
    b = Outbox(a.path)
    c = contact()
    if old_manual:
        old = a.take_wave("wave", c.key, a.reserve_wave("wave", [c])[c.key])
    else:
        a.enqueue(["wave"], c.key, c.adif)
        old = a.take(["wave"])
    assert not b.reserve_wave("wave", [c])
    with a.connect() as db:
        db.execute("UPDATE jobs SET updated=0")
    if old_manual:
        assert b.retry_one("wave", c.key)
        new = b.take(["wave"])
    else:
        new = b.take_wave("wave", c.key, b.reserve_wave("wave", [c])[c.key])
    assert new.attempt > old.attempt
    assert not a.finish(old, "ok")
    assert b.finish(new, "offline")
    assert not a.finish(old, "ok")
    assert b.retry_one("wave", c.key)
    assert b.take(["wave"]).adif == c.adif


@pytest.mark.parametrize("mode,submode,local", [
    (" FT8 ", "", "FT8"), ("FT8", "  ", "FT8"), ("MFSK", " ft4 ", "FT4"),
])
def test_padded_wavelog_modes_cannot_offer_a_duplicate(tmp_path, monkeypatch, mode, submode, local):
    path = tmp_path / "synthetic.adi"
    path.write_text(contact(mode=local).adif, encoding="ascii")
    settings = UserSettings(local_callsign="F4NJU", wsjtx_log_path=str(path), wavelog_api_token="test",
                            wavelog_api_url="https://example.test/index.php/api/v2")
    fake_api(monkeypatch, [[wave_row(mode=mode, submode=submode)]])
    result = reconcile.compare(settings, 7, now=NOW)
    assert not result.missing and result.matched == 1
