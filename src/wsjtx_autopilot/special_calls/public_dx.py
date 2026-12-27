"""Public DX calendar and cluster. Only dated, explicit FT8 observations count."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from wsjtx_autopilot.worked.bands import BandResolver

from .models import SpecialCallActivity, SpecialCallSnapshot
from .providers import SpecialCallProviderError
from .psk_mqtt import PskReporterSpot

CALENDAR = "https://afu.tools/api/v1/dx/feed.ics"
CLUSTER = "https://www.hamqth.com/api/v2/spots"
_MAX_BYTES = 2_000_000
_CALL = re.compile(r"(?=[A-Z0-9/]{3,24}$)(?=.*\d)(?=.*[A-Z])[A-Z0-9]+(?:/[A-Z0-9]+)*")
_FT8 = re.compile(r"(?<![A-Z0-9])FT[- ]?8(?![A-Z0-9])", re.I)
_OTHER = re.compile(r"\b(?:FT[- ]?4|RTTY|JS8(?:CALL)?|PSK31|MSK144|Q65|JT65|FST4)\b", re.I)


def _unescape(text: str) -> str:
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], text)


def parse_calendar(raw: bytes, now: datetime) -> dict[str, SpecialCallActivity]:
    # Unfold bytes before decoding: iCalendar folds may split UTF-8 characters.
    text = re.sub(rb"\r?\n[ \t]", b"", raw).decode("utf-8-sig").replace("\r\n", "\n")
    if not text.startswith("BEGIN:VCALENDAR\n") or not text.rstrip().endswith("END:VCALENDAR"):
        raise ValueError("Invalid calendar")
    active = {}
    valid = 0
    for block in re.findall(r"^BEGIN:VEVENT\n(.*?)^END:VEVENT$", text, re.M | re.S):
        fields = {}
        for line in block.splitlines():
            if line == "BEGIN:VALARM":
                break
            key, _, value = line.partition(":")
            fields[key.split(";")[0]] = _unescape(value.strip())
        call, _, country = fields.get("SUMMARY", "").partition(" - ")
        call = call.strip().upper()
        if not _CALL.fullmatch(call) or fields.get("STATUS") == "CANCELLED":
            continue
        try:
            start = datetime.strptime(fields["DTSTART"], "%Y%m%d").replace(tzinfo=timezone.utc)
            # RFC 5545: all-day DTEND is exclusive.
            end = datetime.strptime(fields["DTEND"], "%Y%m%d").replace(tzinfo=timezone.utc) - timedelta(microseconds=1)
        except (KeyError, ValueError):
            continue
        if start > end:
            continue
        valid += 1
        if not start <= now <= end:
            continue
        desc = fields.get("DESCRIPTION", "")
        entity = re.search(r"^DXCC: .*?\(([\w/]+)\), Kontinent ([A-Z]{2})", desc)
        sources = {"afu.tools"}
        sources.update(re.findall(r"Quelle: ([^\n]{1,90}?) https?://", desc))
        if old := active.get(call):
            start, end = min(start, old.start), max(end, old.end)
            sources.update(old.sources)
        active[call] = SpecialCallActivity(
            call, fields.get("LOCATION") or country or "—", entity[1] if entity else "",
            entity[2] if entity else "", start, end, (), (), None, tuple(sorted(sources)), (),
        )
    if not valid:
        raise ValueError("No readable DX events")
    return active


def parse_cluster(raw: bytes, bands, now: datetime, minutes: int) -> tuple[PskReporterSpot, ...]:
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("spots"), list):
        raise ValueError("Invalid cluster response")
    newest = {}
    resolver = BandResolver()
    for row in data["spots"][:200]:
        if not isinstance(row, dict):
            continue
        mode = str(row.get("mode") or "").upper()
        comment = str(row.get("comment") or "")
        if (mode not in {"DIGI", "FT8"} or (mode != "FT8" and not _FT8.search(comment))
                or _OTHER.search(comment)):
            continue
        call = str(row.get("dxcall") or "").strip().upper()
        band = str(row.get("band") or "").strip().lower()
        if not _CALL.fullmatch(call) or band not in bands:
            continue
        try:
            freq = round(float(row["freq"]) * 1000)
            when = datetime.fromisoformat(str(row["time"]).replace("Z", "+00:00"))
            if when.tzinfo is None:
                continue
            when = when.astimezone(timezone.utc)
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        if (not 0 <= (now - when).total_seconds() <= minutes * 60
                or resolver.resolve(freq) != band):
            continue
        key = call, band
        if key not in newest or when > newest[key].observed_at:
            newest[key] = PskReporterSpot(call, band, when, freq, source="HamQTH")
    return tuple(newest.values())


def combine(activities, calendar, spots, bands, now, minutes):
    """One row per active call. Calendar membership alone never grants priority."""
    cutoff = now - timedelta(minutes=minutes)
    rows = {}
    for item in activities:
        seen = item.last_ft8_seen
        if (not seen or not seen.tzinfo or not cutoff <= seen <= now
                or (item.start and item.start > seen) or (item.end and item.end < now)):
            continue
        usable = tuple(b for b in item.bands if b in bands)
        if not usable:
            continue
        old = rows.get(item.callsign)
        if old:
            latest, other = sorted((item, old), key=lambda x: x.last_ft8_seen, reverse=True)
            item = replace(latest, bands=tuple(dict.fromkeys((*usable, *old.bands))),
                           sources=tuple(sorted(set(item.sources + old.sources))),
                           evidence=tuple(dict.fromkeys(latest.evidence + other.evidence))[:5],
                           active_hours_utc=tuple(sorted(set(item.active_hours_utc + old.active_hours_utc))))
        else:
            item = replace(item, bands=usable)
        rows[item.callsign] = item
    for spot in sorted(spots, key=lambda x: x.observed_at):
        when, band = spot.observed_at, spot.band
        item = rows.get(spot.callsign) or calendar.get(spot.callsign)
        if (not item or band not in bands or not cutoff <= when <= now
                or (item.start and item.start > when) or (item.end and item.end < now)):
            continue
        proof = f"FT8 {band} {when:%Y-%m-%d %H:%M UTC} ({spot.source})"
        rows[spot.callsign] = replace(
            item, bands=tuple(dict.fromkeys((*item.bands, band))),
            last_ft8_seen=max(item.last_ft8_seen or when, when),
            active_hours_utc=tuple(sorted({*item.active_hours_utc, when.hour})),
            evidence=tuple(dict.fromkeys((proof, *item.evidence)))[:5],
            sources=tuple(sorted({*item.sources, spot.source})),
        )
    return tuple(rows.values())


class DxSources:
    """One background refresh, with isolated failures and no shared HTTP credentials."""

    def __init__(self, path: Path, bands, minutes, *, extra=None, previous=None, opener=urlopen,
                 cancelled=lambda: False, calendar=None):
        self.path = path
        self.bands = tuple(bands)
        self.minutes = minutes
        self.extra = extra
        self.previous = previous
        self.opener = opener
        self.cancelled = cancelled
        self.calendar = calendar
        self.spots = ()
        self.cluster_ok = False

    def _read(self, url):
        if self.cancelled():
            raise SpecialCallProviderError("Actualisation annulée")
        request = Request(url, headers={"User-Agent": "FT8-AutoPilot"})
        with self.opener(request, timeout=5) as response:
            raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("Oversized response")
        return raw

    def _calendar(self, now):
        cached = None
        try:
            age = now.timestamp() - self.path.stat().st_mtime
            if self.path.stat().st_size <= _MAX_BYTES and 0 <= age < 7 * 86400:
                cached = parse_calendar(self.path.read_bytes(), now)
                if age < 12 * 3600:  # Published refresh interval
                    return cached, False
        except (OSError, ValueError):
            pass
        try:
            raw = self._read(CALENDAR)
            result = parse_calendar(raw, now)
        except (OSError, ValueError):
            if cached is None:
                raise
            return cached, True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".ics.tmp")
            temp.write_bytes(raw)
            temp.replace(self.path)
        except OSError:
            pass  # The live answer is still usable.
        return result, False

    def _cluster(self, now):
        if not self.bands:
            return ()
        params = urlencode(dict(bands=",".join(self.bands).upper(), modes="DIGI", limit=200))
        return parse_cluster(self._read(f"{CLUSTER}?{params}"), self.bands, now, self.minutes)

    def fetch(self, now=None):
        now = now or datetime.now(timezone.utc)
        if self.cancelled():
            raise SpecialCallProviderError("Actualisation annulée")
        warnings = []
        self.spots, self.cluster_ok = (), False
        previous = self.previous
        items = list(previous.activities) if previous else []
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="dx-feed") as pool:
            jobs = {"HamQTH": pool.submit(self._cluster, now)}
            if self.calendar is None:
                jobs["afu.tools"] = pool.submit(self._calendar, now)
            if self.extra:
                jobs["API afu.tools"] = pool.submit(self.extra.fetch, now)
            for name, job in jobs.items():
                try:
                    value = job.result()
                    if name == "HamQTH":
                        self.spots, self.cluster_ok = value, True
                    elif name == "afu.tools":
                        self.calendar, stale = value
                        if stale:
                            warnings.append(name)
                    else:
                        items.extend(value.activities)
                except Exception:
                    # Never display a remote body, URL or bearer credential in the UI.
                    warnings.append(name)
        if self.cancelled():
            raise SpecialCallProviderError("Actualisation annulée")
        activities = combine(items, self.calendar or {}, self.spots, self.bands, now, self.minutes)
        names = [name for name in ("afu.tools", "HamQTH") if name not in warnings]

        return SpecialCallSnapshot(now, activities, " · ".join(names),
                                   stale=bool(warnings and not self.cluster_ok and previous and previous.activities),
                                   warning=", ".join(warnings))
