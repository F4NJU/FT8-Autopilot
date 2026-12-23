"""Read the complete active station before making any absence claim."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from wsjtx_autopilot.engine.dxcc import CtyDatResolver, FallbackDxccResolver, PrefixDxccResolver
from wsjtx_autopilot.wsjtx_process import bundled_wsjtx_executable

from .client import WavelogApiError, WavelogV2Client

CALL = re.compile(r"[A-Z0-9]+(?:/[A-Z0-9]+)*")


@dataclass(frozen=True)
class DxLog:
    profile: int
    worked: frozenset[str]
    confirmed: frozenset[str]
    # One row per entity/band. A callsign confirmed on a different band is insufficient.
    entities: tuple[tuple[str, str, bool], ...] = ()
    unclassified: int = 0

    def progress(self):
        worked, verified = {}, {}
        for country, band, ok in self.entities:
            for key in ("*", band):
                worked.setdefault(key, set()).add(country)
                if ok:
                    verified.setdefault(key, set()).add(country)
        return {key: (len(values), len(verified.get(key, ()))) for key, values in worked.items()}

    @property
    def pending(self):
        return sorted(self.worked - self.confirmed)


def _rows(client, endpoint, cancelled, **filters):
    total = None
    count = 0
    for page in range(1, 10001):
        if cancelled():
            raise WavelogApiError("Synchronisation annulée")
        payload = client._get_json(endpoint, dict(filters, per_page=1000, page=page))
        rows, meta = payload["data"], payload["meta"]
        if total is None:
            total = int(meta["total"])
        count += len(rows)
        if (not isinstance(rows, list) or type(meta["has_more"]) is not bool
                or int(meta["page"]) != page or int(meta["total"]) != total
                or int(meta["count"]) != len(rows) or count > total
                or meta["has_more"] != (count < total) or (not rows and count < total)):
            raise WavelogApiError("Pagination Wavelog incohérente")
        yield from rows
        if not meta["has_more"]:
            return
    raise WavelogApiError("Pagination Wavelog trop longue")


def read_dx_log(settings, cancelled=lambda: False, *, client=None):
    client = client or WavelogV2Client(settings.wavelog_api_url, settings.wavelog_api_token, timeout_seconds=8)
    local = settings.local_callsign.strip().upper()
    profile = settings.autolog_wave_profile
    stations = client._get_json("station", {})["data"]
    matches = [int(row["id"]) for row in stations if row["callsign"].upper() == local
               and (not profile or int(row["id"]) == profile)]
    if not local or len(matches) != 1 or matches[0] <= 0:
        raise WavelogApiError("Profil Wavelog ambigu")
    profile = matches[0]
    contacts = {}
    confirmed = set()
    bands = {}
    verified = set()
    for row in _rows(client, "qso", cancelled, station_id=profile):
        uid, call = int(row["id"]), row["call"].strip().upper()
        if (uid in contacts or int(row["station_id"]) != profile
                or (row.get("station_callsign") and row["station_callsign"].upper() != local)
                or not CALL.fullmatch(call)):
            raise WavelogApiError("QSO Wavelog incohérent")
        contacts[uid] = call
        bands[uid] = str(row.get("band") or "").strip().lower()
        if str(row.get("qsl_rcvd")).upper() in {"Y", "V"}:
            verified.add(uid)
            confirmed.add(call)
    # No type filter. A confirmation may belong to another station on this account.
    for row in _rows(client, "confirmation", cancelled, station_id=profile):
        call = contacts.get(int(row["qso_id"]))
        if call:
            if row["callsign"].strip().upper() != call:
                raise WavelogApiError("Confirmation Wavelog incohérente")
            confirmed.add(call)
            verified.add(int(row["qso_id"]))
    path = Path(settings.cty_dat_path) if settings.cty_dat_path else None
    if not path and (exe := bundled_wsjtx_executable()):
        path = exe.parents[1] / "share/wsjtx/cty.dat"
    resolver = PrefixDxccResolver()
    if path and path.is_file():
        resolver = FallbackDxccResolver(CtyDatResolver(path))
    entities = {}
    skipped = 0
    for uid, call in contacts.items():
        band = bands[uid]
        meta = resolver.resolve(call)
        country = meta.country_name
        if not re.fullmatch(r"\d+(?:\.\d+)?(?:m|cm|mm)", band) or country == "unknown":
            skipped += 1
            continue
        key = (country, band)
        entities[key] = entities.get(key, False) or uid in verified
    return DxLog(profile, frozenset(contacts.values()), frozenset(confirmed),
                 tuple(sorted((c, b, ok) for (c, b), ok in entities.items())), skipped)
