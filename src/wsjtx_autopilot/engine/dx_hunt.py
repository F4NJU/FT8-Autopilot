"""Priority shared by local CQ selection and receive-only PSK Reporter guidance."""
from __future__ import annotations

import re
from datetime import timedelta
from functools import lru_cache

from .dxcc import PrefixDxccResolver

DEFAULT_ORDER = "personal,dxcc,special"


class DxHunt:
    def __init__(self, resolver=None):
        self.resolver = resolver or PrefixDxccResolver()
        self._resolve = lru_cache(maxsize=16384)(self.resolver.resolve)
        self.special = set()
        self.worked = self.confirmed = None
        self.cooldown = {}
        self.configure(False, "", DEFAULT_ORDER)

    def configure(self, active, targets, order):
        self.active = active
        self.paused = False
        self.order = order.split(",")
        self.targets = {t.strip().upper() for t in re.split(r"[,;\n]", targets) if t.strip()}
        self.grids = tuple(t[1:] for t in self.targets if re.fullmatch(r"@[A-R]{2}(?:[0-9]{2})?", t))
        self.targets = {t for t in self.targets if not t.startswith("@")}
        self.prefixes = tuple(t[:-1] for t in self.targets if len(t) > 1 and t.endswith("*"))
        self.clear_watch()

    def clear_watch(self):
        self.spots = {}
        self.last_pruned = None
        self.listening = self.started = self.notice = None

    @property
    def running(self):
        return self.active and not self.paused

    def sync(self, log):
        def entities(calls):
            return {self._resolve(c).primary_prefix.upper() for c in calls} - {"", "UNKNOWN"}
        self.worked = entities(log.worked) if log is not None else None
        self.confirmed = entities(log.confirmed) if log is not None else None

    def prune(self, now, max_age):
        if self.last_pruned is None or now - self.last_pruned >= timedelta(seconds=1):
            self.last_pruned = now
            self.cooldown = {call: until for call, until in self.cooldown.items() if until > now}
            self.spots = {key: spot for key, spot in self.spots.items()
                          if 0 <= (now - spot.observed_at).total_seconds() <= max_age and spot.callsign not in self.cooldown}

    def priority(self, call, grid=None):
        if not self.running:
            return 0, ""
        info = self._resolve(call)
        entity = info.primary_prefix.upper()
        known = entity not in ("", "UNKNOWN")
        personal = (call in self.targets or call.startswith(self.prefixes)
                    or (known and (entity in self.targets or info.country_name.upper() in self.targets)))
        locator = (grid or "").strip().upper()
        grid_match = bool(self.grids and re.fullmatch(r"[A-R]{2}[0-9]{2}(?:[A-X]{2})?", locator)
                          and locator.startswith(self.grids))
        for index, group in enumerate(self.order):
            rank = (3 - index) * 2
            if group == "personal" and personal:
                return rank, "personal"
            if group == "personal" and grid_match:
                return rank, "grid"
            if group == "dxcc" and known and self.worked is not None and entity not in self.confirmed:
                return (rank, "new") if entity not in self.worked else (rank - 1, "unconfirmed")
            if group == "special" and call in self.special:
                return rank, "special"
        return 0, ""

    def forget_call(self, call):
        # A local decode or a completed watch supersedes all reports for this target.
        for key in [key for key in self.spots if key[0] == call]:
            del self.spots[key]

    def finish(self, now):
        call = self.listening.callsign
        self.cooldown[call] = now + timedelta(minutes=5)
        self.forget_call(call)
        self.listening = self.started = None

    def local(self, call, now, grid=None):
        self.forget_call(call)
        if self.listening and self.listening.callsign == call:
            self.finish(now)
        if not self.listening:
            self.notice = ("local", call, self.priority(call, grid)[1], now)
