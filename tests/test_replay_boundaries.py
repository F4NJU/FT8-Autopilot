"""Synthetic ALL.TXT logs and temporary SQLite histories only."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from wsjtx_autopilot import session_replay as replay
from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.engine.scoring import ScoringPreferences
from wsjtx_autopilot.worked.store import WorkedQsoStore

END = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)


def line(stamp, text="F4NJU ON1ABC -07"):
    return f"{stamp} 14.074 Rx FT8 -12 0.1 1420 {text}\n"


@pytest.mark.parametrize("offset", [-5, 0, 9])
def test_timeline_uses_selected_utc_end_even_across_a_gap(tmp_path, offset):
    path = tmp_path / "synthetic.txt"
    path.write_text(line("261219_235945") + line("261220_000000") + line("261220_235945")
                    + line("261221_000015"), encoding="ascii")
    end = END.astimezone(timezone(timedelta(hours=offset)))
    assert [row.utc for row in replay.exchanges(path, "F4NJU", end)] == [
        END - timedelta(days=1), END - timedelta(seconds=15),
    ]
    assert not replay.exchanges(path, "F4NJU", end + timedelta(days=2))
    assert len(replay.exchanges(path, "F4NJU")) == 2


def test_timeline_window_without_end_starts_at_last_valid_ft8_even_when_not_local(tmp_path):
    path = tmp_path / "synthetic.txt"
    path.write_text(line("261219_235945") + line("261220_000000") + line("261221_000000", "CQ EA1ABC IN73")
                    + line("261222_000000").replace("14.074", "NaN"), encoding="ascii")
    row, = replay.exchanges(path, "F4NJU")
    assert row.utc == END - timedelta(days=1)


def test_next_slot_can_follow_utc_end_on_another_local_date(tmp_path):
    path = tmp_path / "synthetic.txt"
    path.write_text(line("261221_000000") + "261221_000017 14.074 Tx FT8 0 0.0 1420 ON1ABC F4NJU -12\n"
                    + line("261221_000030"), encoding="ascii")
    row, = replay.simulate(path, "F4NJU", end=END.astimezone(timezone(timedelta(hours=-6))))
    assert row.utc == END and row.recorded_tx == "ON1ABC F4NJU -12"


def test_repeated_timestamps_parse_once_without_reusing_invalid_rows(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.txt"
    path.write_text(line("261220_235945") * 60 + line("261221_250000") * 2
                    + line("261221_000000") * 80 + line("261221_000000").replace("14.074", "bad"),
                    encoding="ascii")
    calls = []

    class Count(datetime):
        @classmethod
        def strptime(cls, stamp, fmt):
            calls.append(stamp)
            return datetime.strptime(stamp, fmt)

    monkeypatch.setattr(replay, "datetime", Count)
    monkeypatch.setattr(replay, "BLOCK", 29)
    rows = replay.simulate(path, "F4NJU")
    assert [(r.utc, r.heard) for r in rows] == [(END - timedelta(seconds=15), 60), (END, 80)]
    assert len(calls) <= 5


@pytest.mark.parametrize("history", [False, True])
def test_repeated_calls_use_one_lookup_per_scope_and_compare_each_instant(tmp_path, history):
    path = tmp_path / "fiction.sqlite"
    at = END + timedelta(minutes=5)
    with WorkedQsoStore(path) as store:
        store.record(at.date(), "ON1ABC", "20m", "FT8", 14_075_410, at, "test")
    before = path.read_bytes()
    cfg = AppConfig(exclude_previously_worked_calls=history)
    profile = replay.ReplayProfile(cfg, ScoringPreferences(), path)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        selection = replay.ReplaySelection(profile, db)
        queries = []
        db.set_trace_callback(queries.append)
        for seconds in (30, 0, -15, 15, 60):
            now = at + timedelta(seconds=seconds)
            assert selection.lookup("on1abc", 14_074_000, now).duplicate == (seconds > 0)
            assert selection.lookup("ON1ABC", 7_074_000, now).duplicate == (history and seconds > 0)
            assert not selection.lookup("DL1ABC", 14_074_000, now).duplicate
        assert selection.lookup("ON1ABC", 14_074_000, at + timedelta(days=1)).duplicate == history
        assert len(queries) == (2 if history else 4)
    assert path.read_bytes() == before


def test_new_replay_refreshes_misses_and_never_uses_a_future_qso(tmp_path):
    log = tmp_path / "synthetic.txt"
    log.write_text("".join(line(stamp, "CQ ON1ABC JO20") for stamp in (
        "261220_235945", "261221_000000", "261221_000015",
    )), encoding="ascii")
    db = tmp_path / "synthetic.sqlite"
    profile = replay.ReplayProfile(AppConfig(allow_dupes=False), ScoringPreferences(allow_dupes=False), db)
    with WorkedQsoStore(db) as store:
        rows = replay.simulate(log, "F4NJU", profile=profile)
        assert [r.selected for r in rows] == ["ON1ABC"] * 3
        store.record(END.date(), "ON1ABC", "20m", "FT8", 14_075_420, END, "test")
    rows = replay.simulate(log, "F4NJU", profile=profile)
    assert [r.selected for r in rows] == ["ON1ABC", "ON1ABC", ""]
    assert rows[-1].refusals
