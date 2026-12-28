from datetime import datetime, timezone

from wsjtx_autopilot.session_replay import exchanges


def test_local_exchange_history_chronological_without_inventing_a_log(tmp_path):
    path = tmp_path / "ALL.TXT"
    path.write_text("""261227_102000 14.074 Tx FT8 0 0.1 780 CQ F4NJU JN29
261227_102015 14.074 Rx FT8 -12 0.2 600 F4NJU DL1ABC JO30
261227_102015 14.074 Rx FT8 -12 0.2 600 F4NJU DL1ABC JO30
261227_102015 14.074 Rx FT8 -12 0.2 610 CQ DL1DEF JO30
261227_102030 14.074 Tx FT8 0 0.1 780 DL1ABC F4NJU -12
261227_102045 14.074 Rx FT8 -12 0.2 610 F4NJU EA1AAA IN73
261227_102100 14.074 Tx FT8 0 0.1 780 DL1ABC F4NJU -12
261227_102115 14.074 Rx FT8 -12 0.2 600 F4NJU RR73; EA1BBB <DL1ABC> -07
261227_102130 14.074 Tx FT8 0 0.1 780 DL1ABC <F4NJU> 73
261227_102200 7.074 Tx FT8 0 0.1 780 DL1ABC F4NJU JN29
""")
    original = path.read_bytes()
    rows = exchanges(path, "f4nju")
    assert len(rows) == 8
    assert rows[4].repeat == 1
    assert rows[1].attempt == rows[2].attempt == rows[4].attempt == rows[6].attempt
    assert rows[5].phase == "RR73" and rows[6].phase == "SEVENTY_THREE"
    assert rows[7].attempt != rows[6].attempt
    assert len(exchanges(path, "F4NJU", datetime(2026, 12, 27, 10, 21, tzinfo=timezone.utc))) == 5
    assert not exchanges(path, "F4NJP")
    assert path.read_bytes() == original
