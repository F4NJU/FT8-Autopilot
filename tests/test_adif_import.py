"""Startup duplicate index built from synthetic, local ADIF only."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from test_logbooks import QSO

from wsjtx_autopilot.logbooks import record
from wsjtx_autopilot.worked import adif
from wsjtx_autopilot.worked.adif import import_adif
from wsjtx_autopilot.worked.contacts import read_contacts
from wsjtx_autopilot.worked.service import WorkedTodayService
from wsjtx_autopilot.worked.store import WorkedQsoStore
from wsjtx_autopilot.worked.sync import synchronize_adif

MIDNIGHT = datetime(2026, 12, 21, tzinfo=timezone.utc)
DAY = MIDNIGHT.date()


def tag(name, value):
    return f"<{name}:{len(value)}>{value}"


def item(call="ON1ABC", *, day="20261221", at="1200", extra=""):
    return (tag("call", call) + tag("QSO_DATE", day) + tag("TIME_ON", at)
            + "<BAND:3>20M<MODE:3>FT8" + extra + "<eor>\n")


def test_only_complete_records_and_no_tags_in_headers_or_comments(tmp_path):
    path = tmp_path / "input.adi"
    fake = "<EOR>" + item("DL1ABC") + "<CALL:6>EA1ABC"
    header = "<CALL:6>TA1ABC<QSO_DATE:8>20261221<BAND:3>40m<EOH>"
    partial = item("F1ABC").split("<eor>")[0]
    content = header + item(extra=tag("COMMENT", fake)) + item("I1ABC", extra="<CALL:6>SP1ABC") + partial
    path.write_text(content, encoding="utf-8-sig")
    with WorkedQsoStore(":memory:") as store:
        first = import_adif(path, store)
        assert store.callsigns() == {"ON1ABC"}
        assert first.records_added == 1
        with path.open("a", encoding="ascii") as output:
            output.write("<EOR>")
        second = import_adif(path, store)
        assert (second.records_added, second.records_existing) == (1, 1)
        assert store.callsigns() == {"ON1ABC", "F1ABC"}


@pytest.mark.parametrize("block", [1, 2, 5, 13, 64, 127, 256, 511, 4096])
def test_streaming_reader_handles_split_tags_values_and_unfinished_tails(tmp_path, monkeypatch, block):
    monkeypatch.setattr(adif, "_BLOCK", block)
    path = tmp_path / "input.adi"
    comment = "café\n<EOH><EOR><CALL:6>SP1ABC" * 25
    content = ("header<eoh>" + item(extra=tag("COMMENT", comment))
               + item("F1ABC", extra="<name:4:S>Jean") + "<call:5>TA1AB<comment:30>bad<EOR>")
    path.write_text(content, encoding="utf-8-sig")
    one, two = adif.iter_adif_records(path)
    assert one["CALL"] == "ON1ABC" and one["COMMENT"] == comment
    assert two["CALL"] == "F1ABC" and two["NAME"] == "Jean"


def test_import_interruption_rolls_back_only_the_uncommitted_batch(tmp_path):
    row = (DAY, "TA1ABC", "20m", "FT8", 14_074_000, MIDNIGHT, "test")
    with WorkedQsoStore(tmp_path / "test.sqlite") as store:
        with pytest.raises(ValueError):
            store.record_many([row, (DAY, " ", *row[2:])])
        assert store.count_for_date(DAY) == 0
        assert store.record(*row)


@pytest.mark.parametrize("bad", [
    item("   "), item("G1ABC", at="2460"), item("G1ABC", at="240000"), item("G1ABC", day="2026121"),
    item("G1ABC", extra="<FREQ:4>7.05"), item("G1ABC", extra="<FREQ:3>inf"),
    item("G1ABC", extra="<FREQ:5>1e200"), item("G1ABC", extra="<FREQ:3>NaN"),
    item("G1ABC", extra="<COMMENT:" + "0" * 4500 + ">"),
], ids=["blank", "clock", "midnight24", "date", "band", "infinity", "oversize", "nan", "length"])
def test_one_corrupt_record_cannot_abort_startup_or_create_a_duplicate(tmp_path, bad):
    path = tmp_path / "input.adi"
    path.write_text(item("TA1ABC") + bad + item("DL1ABC"), encoding="ascii")
    with WorkedQsoStore(":memory:") as store:
        result = synchronize_adif(path, WorkedTodayService(store))
        assert result.records_added == 2
        assert store.callsigns() == {"TA1ABC", "DL1ABC"}


@pytest.mark.parametrize("explicit_day", [True, False])
def test_adif_crossing_midnight_matches_live_duplicate_date_and_preserves_export_key(tmp_path, explicit_day):
    key, text = record(QSO, "F4NJU")
    if not explicit_day:
        text = text.replace("<QSO_DATE_OFF:8>20261221", "")
    path = tmp_path / "input.adi"
    path.write_text(text, encoding="ascii")
    before = path.read_bytes()
    with WorkedQsoStore(":memory:") as store:
        service = WorkedTodayService(store)
        assert service.record_qso_logged(QSO)
        result = synchronize_adif(path, service)
        assert (result.records_added, result.records_existing) == (0, 1)
        assert service.count(DAY - timedelta(days=1)) == 0
        assert service.count(DAY) == 1
        assert store.source_for(DAY, QSO.dx_call, "20m") == "WSJTX_QSOLOGGED"
    with WorkedQsoStore(":memory:") as clean:
        import_adif(path, clean)
        assert clean.keys_for_date(DAY) == {(QSO.dx_call, "20m")}
    contacts, skipped = read_contacts(path, "F4NJU", MIDNIGHT - timedelta(days=1), MIDNIGHT)
    assert not skipped and [c.key for c in contacts] == [key]
    assert before == path.read_bytes()


@pytest.mark.parametrize("at,expected", [("1234", "12:34:00"), ("121530", "12:15:30"), ("0001", "00:01:00")])
def test_four_and_six_digit_times_in_reverse_order(tmp_path, at, expected):
    path = tmp_path / "input.adi"
    path.write_text(item(at="160000") + item(at=at), encoding="ascii")
    with WorkedQsoStore(":memory:") as store:
        result = import_adif(path, store)
        assert (result.records_added, result.records_existing) == (1, 1)
        assert import_adif(path, store).records_existing == 2
        stamp, = store._connection.execute("SELECT logged_at_utc FROM worked_qso").fetchone()
        assert stamp == f"2026-12-21T{expected}+00:00"


def test_bulk_import_does_not_commit_per_contact_and_live_qso_is_immediately_persisted(tmp_path):
    path = tmp_path / "input.adi"
    path.write_text("".join(item(f"ON{i}ABC") for i in range(1200)), encoding="ascii")
    db = tmp_path / "test.sqlite"
    with WorkedQsoStore(db) as store:
        commits = []
        store._connection.set_trace_callback(lambda s: commits.append(s) if s == "COMMIT" else None)
        assert import_adif(path, store).records_added == 1200
        assert 1 <= len(commits) <= 4
        assert WorkedTodayService(store).record_qso_logged(replace(QSO, dx_call="TA1ABC"))
        with WorkedQsoStore(db) as reader:
            assert reader.count_for_date(DAY) == 1201
