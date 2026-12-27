"""Public feed fixtures. No network, UDP or radio access."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from PySide6.QtWidgets import QApplication
from test_control import NOW
from test_dx_hunt import station, status

from wsjtx_autopilot.gui.hunt import SpecialCallPoller
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.special_calls import PskReporterSpot, SpecialCallCatalog, SpecialCallSnapshot
from wsjtx_autopilot.special_calls.providers import SpecialCallProviderError
from wsjtx_autopilot.special_calls.public_dx import CALENDAR, CLUSTER, DxSources, combine, parse_calendar, parse_cluster

BANDS = ("40m", "20m")
DAY = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261227
DTEND;VALUE=DATE:20261228
SUMMARY:TM35
 ABC - France
DESCRIPTION:DXCC: France (F)\\, Kontinent EU\\nBeschreibung bei der Quelle: DX Calendar (VA3RJ) https://example.org
LOCATION:France
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261228
DTEND;VALUE=DATE:20270101
SUMMARY:TM35ABC - Another activation
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261220
DTEND;VALUE=DATE:20261227
SUMMARY:5H1RK - Tanzania
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261221
DTEND;VALUE=DATE:20261229
SUMMARY:EA7CTA/P - Spain
END:VEVENT
END:VCALENDAR
""".replace(b"\n", b"\r\n")


def row(**overrides):
    data = dict(dxcall="TM35ABC", band="40M", mode="DIGI", comment="FT8 -10 dB 2325 Hz CQ",
                freq=7074.0, time="2026-12-27T11:59:00Z")
    return dict(data, **overrides)


def payload(*rows):
    return json.dumps({"spots": rows}).encode()


def test_exclusive_end_folded_lines_and_source_credits():
    result = parse_calendar(ICS, DAY)
    assert set(result) == {"TM35ABC", "EA7CTA/P"}
    item = result["TM35ABC"]
    assert item.country == "France" and item.dxcc == "F" and item.continent == "EU"
    assert item.end.date() == DAY.date() and item.end.hour == 23
    assert "DX Calendar (VA3RJ)" in item.sources
    assert not item.ft8_verified
    assert not combine([], result, [], BANDS, DAY, 60)
    with pytest.raises(ValueError):
        parse_calendar(b"<html>maintenance</html>", DAY)


@pytest.mark.parametrize("bad", [
    {"mode": "CW"}, {"comment": "RTTY"}, {"comment": "FT4 not FT8"}, {"comment": "FT80"},
    {"comment": ""}, {"freq": 14074}, {"freq": "NaN"}, {"freq": None}, {"dxcall": "Bad+"},
    {"time": "2026-12-27T12:01:00Z"}, {"time": "2026-12-27T09:00:00Z"},
    {"time": "broken"}, {"band": "15M", "freq": 21074},
])
def test_unusable_cluster_data_ignored(bad):
    assert not parse_cluster(payload(None, row(**bad)), BANDS, DAY, 60)


def test_one_call_across_sources_latest_per_band_no_false_special():
    cluster = parse_cluster(payload(row(), row(time=DAY.isoformat()), row(dxcall="DL1ABC")), BANDS, DAY, 60)
    assert len(cluster) == 2 and cluster[0].frequency_hz == 7074000 and cluster[0].observed_at == DAY
    psk = PskReporterSpot("TM35ABC", "20m", DAY, 14075555)
    data = combine([], parse_calendar(ICS, DAY), (*cluster, psk, psk), BANDS, DAY, 60)
    assert len(data) == 1 and set(data[0].bands) == {"20m", "40m"}
    assert {"PSK Reporter", "HamQTH", "afu.tools"} <= set(data[0].sources)
    assert len(data[0].evidence) == 2
    assert not combine(data, {}, [], BANDS, DAY + timedelta(minutes=61), 60)
    assert not combine(data, {}, [], BANDS, DAY + timedelta(hours=12), 1440)
    assert not combine([], parse_calendar(ICS, DAY), (replace(psk, observed_at=DAY - timedelta(hours=13)),),
                       BANDS, DAY, 1440)


def test_no_credentials_public_requests_and_private_failure(tmp_path):
    seen = []

    def opener(request, timeout):
        assert timeout == 5 and not request.has_header("Authorization")
        seen.append(request.full_url)
        if request.full_url == CALENDAR:
            return BytesIO(ICS)
        assert request.full_url.startswith(CLUSTER + "?")
        assert parse_qs(urlsplit(request.full_url).query) == {"bands": ["40M,20M"], "modes": ["DIGI"], "limit": ["200"]}
        return BytesIO(payload(row()))

    def failing(now):
        raise SpecialCallProviderError("must never surface")

    provider = DxSources(tmp_path / "calendar.ics", BANDS, 60, opener=opener, extra=SimpleNamespace(fetch=failing))
    snap = provider.fetch(DAY)
    assert len(seen) == 2 and provider.cluster_ok and snap.activities[0].callsign == "TM35ABC"
    assert snap.warning == "API afu.tools"
    assert provider.path.read_bytes() == ICS
    os.utime(provider.path, (DAY.timestamp(), DAY.timestamp()))
    cached = DxSources(provider.path, BANDS, 60, opener=opener)
    cached.fetch(DAY)
    assert seen.count(CALENDAR) == 1


def test_outages_are_independent_and_cache_never_replayed_as_spots(tmp_path):
    def offline(*args, **kwargs):
        raise OSError("network down")

    path = tmp_path / "calendar.ics"
    path.write_bytes(ICS)
    then = (DAY - timedelta(hours=13)).timestamp()
    os.utime(path, (then, then))
    previous = combine([], parse_calendar(ICS, DAY), parse_cluster(payload(row()), BANDS, DAY, 60), BANDS, DAY, 60)
    feeds = DxSources(path, BANDS, 60, opener=offline, previous=SpecialCallSnapshot(DAY, previous))
    snapshot = feeds.fetch(DAY)
    assert feeds.calendar and feeds.spots == () and not feeds.cluster_ok
    assert snapshot.activities and "HamQTH" in snapshot.warning and "afu.tools" in snapshot.warning

    def only_spots(request, **kwargs):
        return offline() if request.full_url == CALENDAR else BytesIO(payload(row(dxcall="EA7CTA")))

    feeds = DxSources(tmp_path / "missing.ics", BANDS, 60, opener=only_spots)
    result = feeds.fetch(DAY)
    assert feeds.spots and not result.activities and result.warning == "afu.tools"


def test_keyless_poller_and_live_psk_confirm_during_cluster_failure(tmp_path):
    app = QApplication.instance() or QApplication([])
    now = datetime.now(timezone.utc)
    catalog = SpecialCallCatalog(tmp_path / "special.json")
    poller = SpecialCallPoller(catalog, "", 60, list(BANDS))
    assert poller.sources.extra is None
    item = replace(parse_calendar(ICS, DAY)["TM35ABC"], start=now - timedelta(days=1), end=now + timedelta(days=1))
    poller.sources.calendar = {item.callsign: item}
    poller.sources.opener = lambda *_a, **_kw: BytesIO(b"malformed")
    window = MainWindow(preview=True)
    try:
        window.hunt_panel.demo = False
        window.logbooks = SimpleNamespace(closing=False)
        window._settings.allowed_auto_hop_bands = list(BANDS)
        window._special_call_poller = poller
        window._dx_live.clear()
        window._pskreporter_mqtt = None
        poller.completed.connect(window._special_calls_updated)
        poller.run()
        assert "TM35ABC" in window._watched_calls() and not window.hunt_panel.activities()
        spot = PskReporterSpot("TM35ABC", "40m", now, 7075123)
        window._special_psk_spot(replace(spot, frequency_hz=14074000))
        window._special_psk_spot(replace(spot, observed_at=now - timedelta(hours=1)))
        assert not window.hunt_panel.activities()
        window._special_psk_spot(spot)
        window._special_psk_spot(spot)
        assert len(window.hunt_panel.activities()) == 1
        assert "PSK Reporter" in window.hunt_panel.table.item(0, 0).toolTip()
        window.language.choose("en")
        assert "Unavailable" in window.hunt_panel.status.text()
        window.dx_panel.set_mode("start")
        window.dx_panel.set_notice(("listen", item.callsign, "special", now, "HamQTH"))
        assert "HamQTH" in window.dx_panel.status.text()
    finally:
        window.close()
        app.processEvents()


def test_cluster_is_listening_guidance_only_and_obeys_existing_filters():
    radio = station()
    spot, = parse_cluster(payload(row(dxcall="EA7CTA", time=NOW.isoformat())), BANDS, NOW, 60)
    radio._swr_excluded_bands.add("40m")
    assert not radio.note_dx_spot(spot, NOW)
    radio._swr_excluded_bands.clear()
    assert not radio.note_dx_spot(replace(spot, observed_at=NOW - timedelta(minutes=10)), NOW)
    assert radio.note_dx_spot(spot, NOW)
    assert not radio.note_dx_spot(replace(spot, source="PSK Reporter"), NOW)
    assert radio.handle(status(), NOW) is None
    assert radio._pending_dial_frequency.frequency_hz == 7074000
    assert radio.engine.dx.notice[-1] == "HamQTH"
    assert radio.handle(replace(status(), dial_frequency=7074000), NOW + timedelta(seconds=2)) is None
    assert not radio.control.actions


def test_no_bands_or_cancelled_never_start_network(tmp_path):
    poller = SpecialCallPoller(SpecialCallCatalog(tmp_path / "cache.json"), "", 60, [])
    poller.sources.opener = lambda *_a, **_kw: pytest.fail("unexpected request")
    results = []
    poller.completed.connect(results.append)
    poller.run()
    assert results[0].warning == "no-bands" and not results[0].activities
    provider = DxSources(tmp_path / "calendar.ics", BANDS, 60, cancelled=lambda: True, opener=poller.sources.opener)
    with pytest.raises(SpecialCallProviderError):
        provider.fetch(DAY)


def test_quick_poll_does_not_repeat_calendar_or_keyed_api(tmp_path):
    catalog = SpecialCallCatalog(tmp_path / "cache.json")
    poller = SpecialCallPoller(catalog, "", 60, list(BANDS), calendar=parse_calendar(ICS, DAY))
    seen = []

    def opener(request, **_kwargs):
        seen.append(request.full_url)
        return BytesIO(payload(row()))

    poller.sources.opener = opener
    result = poller.sources.fetch(DAY)
    assert len(seen) == 1 and seen[0].startswith(CLUSTER)
    assert len(result.activities) == 1


def test_keyed_history_and_public_spots_merge_without_replaying_history(tmp_path):
    current = parse_calendar(ICS, DAY)
    historic = replace(current["TM35ABC"], last_ft8_seen=DAY - timedelta(minutes=45),
                       bands=("20m",), active_hours_utc=(11,), evidence=("FT8 20m",))
    extra = SimpleNamespace(fetch=lambda now: SpecialCallSnapshot(now, (historic,)))
    feeds = DxSources(tmp_path / "calendar.ics", BANDS, 60, calendar=current, extra=extra,
                      opener=lambda *_a, **_kw: BytesIO(payload(row())))
    result = feeds.fetch(DAY)
    assert len(result.activities) == 1 and set(result.activities[0].bands) == set(BANDS)
    assert len(feeds.spots) == 1 and feeds.spots[0].band == "40m"
