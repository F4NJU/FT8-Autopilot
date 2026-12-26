"""One-shot FT8 CQ policy. The receiver is the sole source of occupancy data."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise

from wsjtx_autopilot.wsjtx.models import DecodePacket, StatusPacket

_PREFERRED_HZ = 150
_MIN_SEARCH_HZ = 90
_HISTORY_SECONDS = 120


def audio_channel(occupied: set[int], current: int, search: bool, *, keep: bool = False) -> int | None:
    """Choose a tone with clearance from recent FT8 decodes."""
    def clearance(tone: int) -> int:
        return min((abs(tone - other) for other in occupied), default=3000)

    minimum = _MIN_SEARCH_HZ if search and keep else _PREFERRED_HZ
    if 500 <= current <= 2500 and clearance(current) >= minimum:
        return current
    if not search:
        return None
    # A maximum lies at a passband edge or halfway between adjacent decodes.
    # Include out-of-band tones when evaluating either edge.
    choices = [(clearance(edge), edge) for edge in (500, 2500)]
    for left, right in pairwise(sorted(occupied)):
        middle = (left + right) // 2
        if 500 <= middle <= 2500:
            choices.append((middle - left, middle))
    gap, best = max(choices, key=lambda item: (item[0], -abs(1500 - item[1])))
    return best if gap >= _MIN_SEARCH_HZ else None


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

    def record(self, slot: int, reason: str) -> None:
        self.outcomes = {t: r for t, r in self.outcomes.items() if slot - 300 < t <= slot}
        self.outcomes[slot] = reason

    def diagnostics(self, now: datetime, search: bool) -> dict:
        stamp = now.timestamp()
        outcomes = [reason for slot, reason in self.outcomes.items() if 0 <= stamp - slot < 300]
        tones = {tone for tone, slot in self.heard.items() if 0 <= stamp - slot <= _HISTORY_SECONDS}
        gaps = audio_gaps(tones, _MIN_SEARCH_HZ if search else _PREFERRED_HZ)
        best = audio_channel(tones, -1, True) if tones else None
        margin = min(abs(best - tone) for tone in tones) if best is not None else None
        return dict(outcomes=outcomes, gaps=gaps, margin=margin, decode_ms=self.decode_end_ms)

    def is_reply_period(self, packet: DecodePacket, now: datetime) -> bool:
        # Only the RX slot immediately following a confirmed transmission.
        elapsed = now.timestamp() - self.last_tx_slot
        t = packet.decode_time
        return (bool(self.last_tx_slot) and 15 <= elapsed < 31 and not self.pending_slot
                and t.hour * 3600 + t.minute * 60 + t.second == (self.last_tx_slot + 15) % 86400)

    def reset_listening(self, now: datetime) -> None:
        self.listen_since = now.timestamp()
        self.last_tx_slot = 0
        self.decode_end_ms = self.decode_start = None
        self.heard.clear()
        self.periods.clear()

    def start_band(self, now: datetime) -> None:
        self.reset_listening(now)
        self.outcomes.clear()
        self.attempts = self.next_at = self.pending_audio = self.last_wait_slot = 0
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
        if (not self.status or self.status.mode != "FT8" or packet.mode != "~"
                or packet.header.instance_id != self.status.header.instance_id
                or not packet.is_new or packet.off_air or not 0 <= packet.delta_frequency <= 4000):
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
        if (slot >= self.listen_since and not self.status.transmitting
                and age <= 20 and not packet.low_confidence):
            self.periods.add(slot)
        self.prune(stamp)

    def prune(self, stamp: float) -> None:
        # Three TX slots hide one sequence. Keep one extra RX period through
        # the changeover so we still require two real decodes on each parity.
        extra = 15 if self.attempts == 3 and int(stamp) <= self.next_at else 0
        cutoff = int(stamp) - _HISTORY_SECONDS - extra
        self.heard = {tone: seen for tone, seen in self.heard.items() if cutoff <= seen <= stamp}
        self.periods = {start for start in self.periods if cutoff <= start <= stamp}

    def channel(self, stamp: float, search: bool) -> int | None:
        self.prune(stamp)
        if stamp < self.next_at:
            self.notice = "CQ · pause"
            return None
        self.notice = "CQ · écoute"
        slot = int(stamp // 15) * 15
        if (not self.status or not self.heard or not 0 <= stamp - self.status_at <= 20
                or slot - 15 not in self.periods):
            return None
        # The same sequence as our CQ is unobservable while we transmit.
        completed = [start for start in self.periods if start < slot]
        odd = sum((start // 15) % 2 for start in completed)
        if min(odd, len(completed) - odd) < 2:
            return None
        audio = audio_channel(set(self.heard), self.status.tx_df, search,
                              keep=self.status.tx_df == self.pending_audio)
        if audio is None:
            self.notice = "CQ · aucun écart de 90 Hz" if search else "CQ · TX DF fixe occupé"
        return audio

    def on_parity(self, slot: int) -> bool:
        return (slot - self.next_at) % 30 == 0

    def reserves_alternate(self, stamp: float) -> bool:
        # Keep the preceding decode batch for direct callers, including after a switch.
        phase = stamp + 15 - self.next_at
        return phase >= 0 and phase % 60 < 16

    def answered(self) -> None:
        if self.attempts == 3:
            self.next_at -= 15  # Cancel the scheduled change of parity.
        self.attempts = 0

    def requested(self, slot: int, audio: int, alternate: bool) -> None:
        self.record(slot, "Commande envoyée")
        self.pending_slot, self.pending_audio = slot, audio
        self.tx_seen = False
        self.attempts = self.attempts % 3 + 1
        # After the third CQ, receive for two full slots instead of one.
        # Alternate mode also keeps its normal 30 s reply cycle.
        self.next_at = slot + (60 if alternate else 30) + (15 if self.attempts == 3 else 0)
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
