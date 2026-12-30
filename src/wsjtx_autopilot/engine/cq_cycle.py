"""One-shot FT8 CQ policy. The receiver is the sole source of occupancy data."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from math import ceil

from wsjtx_autopilot.wsjtx.models import DecodePacket, StatusPacket, valid_audio_df

_PREFERRED_HZ = 150
_MIN_SEARCH_HZ = 90
_HISTORY_SECONDS = 120


def audio_channel(occupied: set[int], current: int, search: bool, *, keep: bool = False) -> int | None:
    """Choose a tone with clearance from recent FT8 decodes."""
    minimum = _MIN_SEARCH_HZ if search and keep else _PREFERRED_HZ
    if 500 <= current <= 2500 and all(abs(current - tone) >= minimum for tone in occupied):
        return current
    if not search:
        return None
    gap, best = best_channel(occupied)
    return best if gap >= _MIN_SEARCH_HZ else None


def best_channel(occupied: set[int]) -> tuple[int, int]:
    """Report the actual maximum even when it fails the minimum clearance."""
    if not occupied:
        return 3000, 500
    tones = sorted(occupied)

    def clearance(edge: int) -> int:
        index = bisect_left(tones, edge)
        if not index:
            return tones[0] - edge
        if index == len(tones):
            return edge - tones[-1]
        return min(edge - tones[index - 1], tones[index] - edge)

    # A maximum lies at a passband edge or halfway between adjacent decodes.
    # Keep the first equally central choice, including the lower edge on a tie.
    gap, best = clearance(500), 500
    upper_gap = clearance(2500)
    if upper_gap > gap:
        gap, best = upper_gap, 2500
    for left, right in pairwise(tones):
        middle = (left + right) // 2
        if middle > 2500:
            break
        distance = middle - left
        if middle >= 500 and (distance > gap or (distance == gap and abs(1500 - middle) < abs(1500 - best))):
            gap, best = distance, middle
    return gap, best


def audio_gaps(tones: set[int], minimum: int) -> list[tuple[int, int]]:
    """Inclusive TX DF ranges respecting the same clearance as audio_channel."""
    if not tones:
        return []
    gaps = []
    start = 500
    for tone in sorted(tones):
        end = min(2500, tone - minimum)
        if start <= end:
            gaps.append((start, end))
        start = max(start, tone + minimum)
        if start > 2500:
            break
    if start <= 2500:
        gaps.append((start, 2500))
    return gaps


@dataclass
class CqCycle:
    status: StatusPacket | None = None
    status_at: float = 0
    listen_since: float = 0
    heard: dict[int, int] = field(default_factory=dict)
    sequences: tuple[dict[int, int], dict[int, int]] = field(default_factory=lambda: ({}, {}))
    blocked_since: int | None = None
    blocked_last: int | None = None
    periods: set[int] = field(default_factory=set)
    last_wait_slot: int = 0
    next_at: float = 0
    attempts: int = 0
    pending_slot: int = 0
    pending_audio: int = 0
    tx_seen: bool = False
    notice: str = "CQ · écoute"
    outcomes: dict[int, str] = field(default_factory=dict)
    last_tx_slot: int = 0
    decode_end_ms: int | None = None
    decode_start: float | None = None
    series_limit: int = 3
    pause_seconds: int = 30
    interval_seconds: int = 30
    listen_seconds: int = 60
    initial_until: float = 0
    resume_at: int = 0
    _pruned_bounds: tuple[int, int] | None = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def from_config(cls, config):
        return cls(series_limit=config.cq_series_limit, pause_seconds=config.cq_pause_seconds,
                   interval_seconds=config.cq_interval_seconds, listen_seconds=config.cq_listen_seconds)

    def _ready(self, slot: int, periods: set[int]) -> bool:
        if slot < self.initial_until or slot - 15 not in periods:
            return False
        minimum = 1 if self.listen_seconds == 30 else 2
        cutoff = self._cutoff(slot)
        return all(sum(cutoff <= p < slot and p % 30 == offset for p in periods) >= minimum
                   for offset in (0, 15))

    def record(self, slot: int, reason: str) -> None:
        self.outcomes = {t: r for t, r in self.outcomes.items() if slot - 300 < t <= slot}
        self.outcomes[slot] = reason

    def occupancy(self, stamp: float) -> tuple[set[int], set[int]]:
        # An unclassified tone vetoes both sequences. A station may use both.
        cutoff = self._cutoff(stamp)
        tones = {tone for tone, seen in self.heard.items() if cutoff <= seen <= stamp}
        even, odd = ({tone for tone, seen in seq.items() if tone in tones and cutoff <= seen <= stamp}
                     for seq in self.sequences)
        unknown = tones - even - odd
        return even | unknown, odd | unknown

    def _cutoff(self, stamp: float) -> int:
        extra = 15 if self.attempts == self.series_limit and int(stamp) <= self.next_at else 0
        return int(stamp) - _HISTORY_SECONDS - extra

    def clear_block(self) -> None:
        self.blocked_since = self.blocked_last = None

    def diagnostics(self, now: datetime, search: bool, *, alternate: bool = False) -> dict:
        stamp = now.timestamp()
        outcomes = [reason for slot, reason in self.outcomes.items() if 0 <= stamp - slot < 300]
        even, odd = self.occupancy(stamp)
        margins = tuple(best_channel(seq)[0] if seq else None for seq in (even, odd))
        if search:
            parity = 1 if self.next_at % 30 else 0
            tones, margin = (even, odd)[parity], margins[parity]
        else:
            tones = even | odd
            margin = best_channel(tones)[0] if tones else None
        gaps = audio_gaps(tones, _MIN_SEARCH_HZ if search else _PREFERRED_HZ)
        current = self.status.tx_df if self.status else None
        nearest = min(tones, key=lambda tone: abs(tone - current)) if tones and current is not None else None
        # Earliest possible boundary assuming each future listening period decodes.
        boundary = int(stamp // 15) * 15
        usable = {p for p in self.periods if self._cutoff(stamp) <= p < boundary}
        first = max(boundary, ceil(self.listen_since / 15) * 15)
        ready = first
        for _ in range(9):
            if self._ready(ready, usable):
                break
            usable.add(ready)
            ready += 15
        earliest = max(ready, self.next_at, boundary + (15 if stamp - boundary >= 0.8 else 0))
        opportunity = earliest + (self.next_at - earliest) % (60 if alternate else 30)
        return dict(outcomes=outcomes, gaps=gaps, decode_ms=self.decode_end_ms,
                    margin=margin, margins=margins,
                    current=current, nearest=nearest, minimum=_MIN_SEARCH_HZ if search else _PREFERRED_HZ,
                    listen=ceil(max(0, ready - stamp)), opportunity=ceil(max(0, opportunity - stamp)))

    def is_reply_period(self, packet: DecodePacket, now: datetime) -> bool:
        # Only the RX slot immediately following a confirmed transmission.
        elapsed = now.timestamp() - self.last_tx_slot
        t = packet.decode_time
        return (bool(self.last_tx_slot) and 15 <= elapsed < 31 and not self.pending_slot
                and t.hour * 3600 + t.minute * 60 + t.second == (self.last_tx_slot + 15) % 86400)

    def reset_listening(self, now: datetime) -> None:
        self.listen_since = now.timestamp()
        self.initial_until = ceil(self.listen_since / 15) * 15 + self.listen_seconds
        self.last_tx_slot = 0
        self.decode_end_ms = self.decode_start = None
        self.heard.clear()
        self._pruned_bounds = None
        for seq in self.sequences:
            seq.clear()
        self.clear_block()
        self.periods.clear()

    def start_band(self, now: datetime) -> None:
        self.reset_listening(now)
        self.outcomes.clear()
        self.attempts = self.next_at = self.resume_at = self.pending_audio = self.last_wait_slot = 0
        self.notice = "CQ · écoute"

    def update_status(self, packet: StatusPacket, now: datetime) -> None:
        previous = self.status
        if not previous or (previous.header.instance_id, previous.dial_frequency, previous.mode) != (
            packet.header.instance_id, packet.dial_frequency, packet.mode
        ):
            self.start_band(now)
        elif previous.transmitting and not packet.transmitting:
            self.listen_since = now.timestamp()
        if packet.decoding and self.decode_start is None:
            self.decode_start = now.timestamp()
        elif not packet.decoding and self.decode_start is not None:
            # Signed delay relative to the FT8 boundary nearest the start of decoding.
            boundary = round(self.decode_start / 15) * 15
            self.decode_end_ms = round((now.timestamp() - boundary) * 1000)
            self.decode_start = None
        self.status = packet
        self.status_at = now.timestamp()
        if self.pending_slot and packet.transmitting:
            self.tx_seen = True

    def listen(self, packet: DecodePacket, now: datetime) -> None:
        if (not self.status or self.status.mode != "FT8" or packet.mode not in {"~", "FT8"}
                or packet.header.instance_id != self.status.header.instance_id
                or not packet.is_new or packet.off_air or not valid_audio_df(packet.delta_frequency)):
            return
        stamp = now.timestamp()
        second = packet.decode_time.hour * 3600 + packet.decode_time.minute * 60 + packet.decode_time.second
        age = (stamp - second) % 86400
        if age > _HISTORY_SECONDS or second % 15:
            return
        # A partial, late or uncertain decode can veto a tone, never authorize a call.
        slot = int(stamp - age)
        tone = packet.delta_frequency
        self.heard[tone] = max(slot, self.heard.get(tone, slot))
        # A spelled-out FT8 label vetoes a busy tone on both sequences. Only
        # the WSJT-X FT8 marker can establish a listening period for a new CQ.
        if (packet.mode == "~" and packet.usable_offsets and slot >= self.listen_since and not self.status.transmitting
                and age <= 20 and not packet.low_confidence):
            self.periods.add(slot)
            seq = self.sequences[(slot // 15) % 2]
            seq[tone] = max(slot, seq.get(tone, slot))
        else:
            for seq in self.sequences:
                seq[tone] = max(slot, seq.get(tone, slot))
        # All timestamps are integral slots. An accepted decode is already
        # inside these bounds, so a burst needs only one full history scan.
        if self._pruned_bounds != (self._cutoff(stamp), int(stamp)):
            self.prune(stamp)

    def prune(self, stamp: float) -> None:
        # Retain one extra RX period at parity changeover, never the entire pause.
        cutoff = self._cutoff(stamp)
        self.sequences = tuple({tone: seen for tone, seen in seq.items() if cutoff <= seen <= stamp}
                               for seq in self.sequences)
        self.heard = {tone: seen for tone, seen in self.heard.items() if cutoff <= seen <= stamp}
        self.periods = {start for start in self.periods if cutoff <= start <= stamp}
        self._pruned_bounds = cutoff, int(stamp)

    def channel(self, stamp: float, search: bool, *, alternate: bool = False) -> int | None:
        self.prune(stamp)
        if stamp < self.next_at:
            self.notice = "CQ · pause"
            return None
        self.notice = "CQ · écoute"
        slot = int(stamp // 15) * 15
        if (not self.status or not self.heard or not 0 <= stamp - self.status_at <= 20
                or not self._ready(slot, self.periods)):
            self.clear_block()
            return None
        current = self.status.tx_df
        keep = current == self.pending_audio
        audio = audio_channel(set(self.heard), current, search, keep=keep)
        # Prefer a common gap for replies. On a crowded band compare TX sequences
        # independently, then recheck the selected sequence at its actual boundary.
        if search and (audio is None or not self.next_at):
            here, other = self.occupancy(stamp)
            if slot % 30:
                here, other = other, here
            if not here or not other:
                self.clear_block()
                return None
            gap, opposite = best_channel(here)[0], best_channel(other)[0]
            # Once both are comfortably clear, keep the default sequence.
            better_start = not self.next_at and opposite > gap and gap < _PREFERRED_HZ
            if opposite >= _MIN_SEARCH_HZ and (gap < _MIN_SEARCH_HZ or better_start):
                self.next_at = slot + 15
                self.notice = "CQ · changement de parité"
                self.clear_block()
                return None
            if audio is None:
                audio = audio_channel(here, current, True, keep=keep)
        if audio is not None:
            self.clear_block()
            return audio
        self.notice = "CQ · aucun écart de 90 Hz" if search else "CQ · TX DF fixe occupé"
        if self.blocked_last is None or not 0 <= slot - self.blocked_last <= (60 if alternate else 30):
            self.blocked_since = slot
        self.blocked_last = slot
        return None

    def on_parity(self, slot: int) -> bool:
        return (slot - self.next_at) % 30 == 0

    def reserves_alternate(self, stamp: float) -> bool:
        # Keep the preceding decode batch for direct callers, including after a switch.
        phase = stamp + 15 - self.next_at
        return phase >= 0 and phase % 60 < 16

    def answered(self) -> None:
        self.clear_block()
        if self.attempts == self.series_limit:
            self.next_at = self.resume_at  # Cancel the pause and change of parity.
        self.attempts = 0

    def requested(self, slot: int, audio: int, alternate: bool) -> None:
        self.clear_block()
        self.record(slot, "Commande envoyée")
        self.pending_slot, self.pending_audio = slot, audio
        self.tx_seen = False
        self.attempts = self.attempts % self.series_limit + 1
        self.resume_at = slot + max(60 if alternate else 30, self.interval_seconds)
        self.next_at = self.resume_at
        if self.attempts == self.series_limit:
            # At least the chosen RX pause after TX, then the opposite parity.
            self.next_at = max(self.resume_at + 15, slot + 15 + self.pause_seconds)
        self.notice = "CQ · {} Hz"

    def check(self, now: datetime, call: str) -> str:
        """Hold rotation and selections until AP1 has returned to receive."""
        if not self.pending_slot:
            return "idle"
        elapsed = now.timestamp() - self.pending_slot
        status = self.status
        if not status or elapsed < 0 or elapsed > 16 or (elapsed > 3 and not self.tx_seen):
            return "fault"
        if status.transmitting:
            text = status.tx_message.strip().upper().split()
            if status.tx_df != self.pending_audio or (text and text[:2] != ["CQ", call.upper()]):
                return "fault"
        if self.tx_seen and not status.transmitting and not status.tx_enabled:
            self.last_tx_slot = self.pending_slot
            self.record(self.pending_slot, "TX confirmé")
            self.pending_slot = 0
            self.notice = "CQ · pause"
            return "idle"
        return "hold"
