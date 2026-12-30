"""Local SQLite and ALL.TXT regressions with generated data only."""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from wsjtx_autopilot import logbooks, session_replay
from wsjtx_autopilot.engine.dxcc import PrefixDxccResolver
from wsjtx_autopilot.station_history import StationHistory
from wsjtx_autopilot.worked.contacts import parse_contact, read_contacts

NOW = datetime(2026, 3, 1, 12, 15, 30, tzinfo=timezone.utc)


@pytest.fixture
def history(tmp_path):
    history = StationHistory(tmp_path / "synthetic.db", "F4NJU", "test", Mock(wraps=PrefixDxccResolver()))
    try:
        yield history
    finally:
        history.close()


def test_history_and_export_share_identity_across_midnight_without_reencoding(tmp_path, monkeypatch):
    log = tmp_path / "contacts.adi"
    fields = dict(CALL="DL1ABC", STATION_CALLSIGN="F4NJU", QSO_DATE="20260228", TIME_ON="2359",
                  TIME_OFF="000030", FREQ="14.075", MODE="MFSK", SUBMODE="FT4")
    item = parse_contact(fields, "F4NJU")
    assert item.packet.time_off == datetime(2026, 3, 1, 0, 0, 30, tzinfo=timezone.utc)
    assert item.key == "F4NJU|DL1ABC|20260228235900|20m|FT4"
    log.write_text(item.adif + item.adif.replace("DL1ABC", "DL ABC"), encoding="ascii")
    args = (log, "F4NJU", NOW - timedelta(days=1), NOW)
    assert read_contacts(*args) == ([item], 1)
    monkeypatch.setattr(logbooks, "_tag", lambda *_: pytest.fail("unexpected serialization"))
    entries, skipped = read_contacts(*args, history_only=True)
    assert skipped == 1 and len(entries) == 1
    assert (entries[0].key, entries[0].packet) == (item.key, item.packet)


@pytest.mark.parametrize("clock", ["240000", "2370", "121260", "100", "12:02"])
def test_bad_import_time_rejected_by_both_paths(clock):
    for history_only in (False, True):
        fields = dict(CALL="DL1ABC", STATION_CALLSIGN="F4NJU", QSO_DATE="20260228",
                      TIME_ON=clock, FREQ="14.075", MODE="FT8")
        with pytest.raises(ValueError):
            parse_contact(fields, "F4NJU", history_only=history_only)


def test_reopening_log_skips_known_ids_but_resolves_new_call_at_identical_time(history, tmp_path):
    def contact(call, at):
        return parse_contact(dict(CALL=call, STATION_CALLSIGN="F4NJU", QSO_DATE="20260228", TIME_ON=at,
                                  FREQ="14.075", MODE="FT8"), "F4NJU")

    log = tmp_path / "synthetic.adi"
    first, last = contact("DL1ABC", "121500"), contact("K1ABC", "121600")
    history.logged(first.packet)
    log.write_text(first.adif + last.adif, encoding="ascii")
    history.seed(log, NOW)
    history.resolver.resolve.reset_mock()
    history.seed(log, NOW)
    history.resolver.resolve.assert_not_called()
    log.write_text(last.adif + contact("ON1ABC", "121500").adif + first.adif, encoding="ascii")
    history.seed(log, NOW)
    history.resolver.resolve.assert_called_once_with("ON1ABC")
    assert history.report(NOW, 7).total == 3
    assert history.report(NOW, 0).total == 1


def test_reply_totals_combine_abandonments_across_modes_and_hours_within_session(history):
    with history.db as db:
        db.executemany("INSERT INTO replies VALUES(?,?,?,?,?,?,?,?)", [
            ("F4NJU", "test", "2026-03-01 10:00:01", "20m", "FT8", "DL1ABC", 0, 1),
            ("F4NJU", "test", "2026-03-01 10:00:02", "20m", "FT8", "K1ABC", 1, 0),
            ("F4NJU", "test", "2026-03-01 11:00:01", "20m", "FT4", "ON1ABC", 0, 1),
            ("F4NJU", "test", "2026-03-01 11:00:02", "40m", "FT4", "F1ABC", 0, 0),
            ("F4NJU", "old", "2026-03-01 10:00:03", "20m", "FT8", "K1ABC", 0, 1),
            ("F4NJP", "test", "2026-03-01 11:00:03", "20m", "FT4", "K1ABC", 0, 1),
        ])
    report = history.report(NOW, 0)
    assert report.yield_by_band == [("20m", 0, 0, 1, 2), ("40m", 0, 0, 0, 0)]
    assert report.efficiency == [("10", 0, 2, 1), ("11", 0, 2, 0)]
    assert history.report(NOW, 1).yield_by_band[0] == ("20m", 0, 0, 1, 3)


@pytest.mark.parametrize("offset", [-8, 0, 9])
def test_rotation_seeks_full_utc_hours_and_clips_today_at_current_second(history, offset):
    now = NOW.astimezone(timezone(timedelta(hours=offset)))
    rows = [
        ("2026-01-29 12:15:30", "10m"),  # outside the 30-day lookback
        ("2026-01-30 11:59:59", "10m"),
        ("2026-01-30 12:00:00", "20m"),
        ("2026-01-30 12:59:59", "20m"),
        ("2026-01-30 13:00:00", "10m"),
        ("2026-02-22 12:15:29", "20m"),
        ("2026-02-22 12:15:30", "20m"),
        ("2026-03-01 12:15:30", "20m"),
        ("2026-03-01 12:15:31", "10m"),
    ]
    with history.db as db:
        for utc, band in rows:
            db.execute("INSERT INTO contacts VALUES('F4NJU',?,'test',?,'K1ABC',?,'FT8','USA',6000)", (utc, utc, band))
            db.execute("INSERT INTO replies VALUES('F4NJU','test',?,?,'FT8','K1ABC',1,0)", (utc, band))
        db.executemany("INSERT INTO reception VALUES(?,?,?,?,?,?)", [
            ("F4NJU", "old", "2026-01-30 12:00", "20m", "FT8", 5),
            ("F4NJU", "old", "2026-02-22 12:15", "20m", "FT8", 0),
            ("F4NJU", "test", "2026-03-01 12:15", "20m", "FT8", 7),
            ("F4NJU", "test", "2026-03-01 12:16", "10m", "FT8", 10),
            ("F4NJU", "test", "2026-03-01 12:15", "10m", "FT4", 10),
            ("F4NJP", "test", "2026-03-01 12:15", "10m", "FT8", 10),
        ])
    history._learn(now, "FT8")
    # The seven-day boundary includes the exact second for replies and contacts.
    # A minute-only reception at 12:15 still precedes 12:15:30.
    contacts = 3 * 0.35 + 2
    minutes = 2 * 0.35 + 1
    heard = 5 * 0.35 + 7
    score = 8 * contacts / (16 + minutes) + heard / (minutes + 3) / 5 + 16 * 0.75 * contacts / (contacts + 4)
    assert history.observations == {"20m": (3, 4.0)}
    assert history.weights == pytest.approx({"20m": score})


def test_busy_slot_keeps_local_messages_and_validates_anchor_across_blocks(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.txt"
    monkeypatch.setattr(session_replay, "BLOCK", 23)
    stamp = "260301_121530"
    nonlocal_row = f"{stamp} 14.074 Rx FT8 -12 0.1 1420 CQ ON1ABC JO20\n"
    path.write_text(
        "260228_121515 14.074 Rx FT8 -12 0.1 1420 F4NJU ON1ABC JO20\n"
        "260228_121530 14.074 Rx FT8 -12 0.1 1420 F4NJU ON1ABC JO20\n"
        + nonlocal_row * 50
        + f"{stamp} 14.074 Rx FT8 -12 0.1 1420 <f4nju> ON1ABC -07\n"
        + nonlocal_row * 50
        + f"{stamp} 14.074 Rx FT8 -12 NaN 1420 F4NJU K1ABC -03\n"
        + nonlocal_row * 50
        + "260302_121530 NaN Rx FT8 -12 0.1 1420 CQ ON1ABC JO20",
        encoding="ascii",
    )
    rows = session_replay.exchanges(path, "f4nju")
    assert [row.utc for row in rows] == [NOW - timedelta(hours=24), NOW]
    assert rows[-1].remote == "ON1ABC"
    assert session_replay.simulate(path, "F4NJU")[-1].heard == 151
