"""Read-only, fail-closed comparison of one local log with one Wavelog station."""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request

from wsjtx_autopilot import logbooks
from wsjtx_autopilot.config import AppPaths
from wsjtx_autopilot.station_checks import _read
from wsjtx_autopilot.worked.contacts import Contact, read_contacts

from .client import WavelogV2Client


class ComparisonError(Exception):
    pass


@dataclass(frozen=True)
class Comparison:
    profile: int
    missing: list[Contact]
    matched: int
    uncertain: int
    skipped: int
    can_write: bool = False


def _get(s, endpoint):
    base = WavelogV2Client._normalize_base_url(s.wavelog_api_url)
    request = Request(base + "/" + endpoint, headers={
        "Authorization": "Bearer " + s.wavelog_api_token, "Accept": "application/json",
    })
    return json.loads(_read(request))


def _profile(s):
    one = replace(s, autolog_wave=True, autolog_wave_profile=s.autolog_wave_profile or 1,
                  autolog_adif=False, autolog_qrz=False, autolog_lotw=False, autolog_udp=False)
    if error := logbooks.validate(one):
        raise ComparisonError(error[1])
    scopes = set(_get(s, "token")["data"]["scopes"])
    if "*" not in scopes and not {"qso:read", "station:read"} <= scopes:
        raise ComparisonError("Droits Wavelog requis pour la comparaison · qso:read et station:read.")
    rows = _get(s, "station")["data"]
    matches = [int(row["id"]) for row in rows if row["callsign"].upper() == s.local_callsign.upper()
               and (not s.autolog_wave_profile or int(row["id"]) == s.autolog_wave_profile)]
    if len(matches) != 1 or matches[0] <= 0:
        raise ComparisonError("Vérifie l’indicatif et le numéro du profil Wavelog.")
    return matches[0], bool({"qso:write", "*"} & scopes)


def _remote(s, profile, first, last, cancelled):
    page, total, seen = 1, None, set()
    times = defaultdict(set)
    while True:
        if cancelled():
            raise ComparisonError("Comparaison annulée.")
        query = urlencode(dict(station_id=profile, qso_since=first.isoformat(), qso_until=last.isoformat(),
                               per_page=100, page=page))
        payload = _get(s, "qso?" + query)
        rows, meta = payload["data"], payload["meta"]
        if total is None:
            total = int(meta["total"])
        if (not isinstance(rows, list) or type(meta["has_more"]) is not bool
                or int(meta["page"]) != page or int(meta["total"]) != total
                or int(meta["count"]) != len(rows) or (not rows and meta["has_more"])):
            raise ComparisonError("Réponse Wavelog incomplète. Relance la comparaison.")
        for row in rows:
            uid = int(row["id"])
            if (uid in seen or int(row["station_id"]) != profile
                    or (row.get("station_callsign") and row["station_callsign"].upper() != s.local_callsign.upper())):
                raise ComparisonError("Réponse Wavelog incohérente. Relance la comparaison.")
            seen.add(uid)
            mode = ((row.get("submode") or "").strip() or row["mode"].strip()).upper()
            call, band = row["call"].strip().upper(), row["band"].strip().lower()
            stamp = datetime.strptime(row["qso_date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            if not call or not band or not mode or not first <= stamp.date() <= last:
                raise ComparisonError("Réponse Wavelog incohérente. Relance la comparaison.")
            times[call, band, mode].add(stamp)
        if not meta["has_more"]:
            break
        if len(seen) >= total:
            raise ComparisonError("Réponse Wavelog incohérente. Relance la comparaison.")
        page += 1
    if len(seen) != total:
        raise ComparisonError("Réponse Wavelog incomplète. Relance la comparaison.")
    return times


def compare(s, days, *, now=None, cancelled=lambda: False):
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    path = AppPaths.from_environment().resolve_adif_path(s.wsjtx_log_path)
    if not path.is_file():
        raise ComparisonError("Journal ADIF de WSJT-X introuvable.")
    contacts, skipped = read_contacts(path, s.local_callsign, since, now)
    if not contacts:
        return Comparison(s.autolog_wave_profile, [], 0, 0, skipped)
    profile, can_write = _profile(s)
    tolerance = timedelta(minutes=2)
    times = _remote(s, profile, (contacts[-1].packet.time_on - tolerance).date(),
                    (contacts[0].packet.time_on + tolerance).date(), cancelled)
    matched = uncertain = 0
    missing = []
    for item in contacts:
        q = item.packet
        existing = times[q.dx_call, item.band, q.mode]
        if q.time_on in existing:
            matched += 1
        elif (any(abs(t - q.time_on) <= tolerance for t in existing)
              or (q.mode == "FT4" and any(abs(t - q.time_on) <= tolerance
                                         for t in times[q.dx_call, item.band, "MFSK"]))):
            uncertain += 1
        else:
            missing.append(item)
            existing.add(q.time_on)
    return Comparison(profile, missing, matched, uncertain, skipped, can_write)
