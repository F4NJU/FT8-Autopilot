import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import chain

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.worked.bands import BandResolver

from .cq import CqEligibility
from .dx_hunt import DxHunt
from .models import (
    ActionKind,
    ActionOutcome,
    Candidate,
    CandidateKind,
    CooldownKind,
    DecodeEvent,
    EngineEvent,
    EngineEventKind,
    IntendedAction,
    MessageKind,
    ScoreBreakdown,
    ScoreComponent,
    StationCooldown,
    StationProfile,
    WorkedCheck,
)
from .pending_direct import PendingDirectCall, PendingDirectCallQueue
from .scoring import CandidateScorer
from .state import QsoState, QsoStateMachine

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class CandidateWindow:
    period_key: tuple[object, ...]
    last_decode_at: datetime


@dataclass(frozen=True, slots=True)
class BusyStation:
    """A station heard working another correspondent in an RX period."""

    period_key: tuple[object, ...]
    other: str
    observed_at: datetime


class DecisionEngine:
    def __init__(
        self,
        config: AppConfig,
        worked_lookup: Callable[[str, int | None, datetime], WorkedCheck] | None = None,
        scorer: CandidateScorer | None = None,
        event_sink: Callable[[EngineEvent], None] | None = None,
        cq_eligibility: CqEligibility | None = None,
    ) -> None:
        self.config = config
        self.state = QsoStateMachine(
            config.local_callsign,
            config.qso_timeout_seconds,
            config.max_retries,
            config.max_no_progress_periods,
        )
        self._candidates: dict[str, Candidate] = {}
        self._seen: dict[str, datetime] = {}
        self._cooldowns: dict[str, StationCooldown] = {}
        self._oldest_decode: datetime | None = None
        self._next_cooldown: datetime | None = None
        self._pending_actions: dict[str, DecodeEvent] = {}
        self.pending_direct_calls = PendingDirectCallQueue(config.pending_direct_ttl_seconds)
        self._pending_candidate_stations: set[str] = set()
        self._promoting_pending: PendingDirectCall | None = None
        self._direct_reply_events: dict[str, DecodeEvent] = {}
        self._pending_rejection_reason = "USER_RULE"
        self._post_qso_rescan_pending = False
        self._rescanning_candidates = False
        self.last_observation: EngineEvent | None = None
        self._rescan_rejection_reason = "normal eligibility recheck"
        self._candidate_window: CandidateWindow | None = None
        self._stations_busy_in_period: dict[str, BusyStation] = {}
        self._worked_lookup = worked_lookup
        self.session_priorities: list[str] = []
        self.dx = DxHunt(scorer.dxcc_resolver if scorer else None)
        self._scorer = scorer
        self._event_listeners: list[Callable[[EngineEvent], None]] = []
        if event_sink is not None:
            self._event_listeners.append(event_sink)
        self._cq_eligibility = cq_eligibility or CqEligibility(
            StationProfile(config.local_callsign),
            respond_to_cq_dx=config.respond_to_cq_dx,
        )

    def outgoing_excluded(self, call: str) -> bool:
        return bool(self._scorer and self._scorer.excluded(call, incoming=False))

    def dx_remote_allowed(self, call, frequency, now):
        if self.cooldown_for(call, now) or call == self.config.local_callsign.upper():
            return False
        if self._scorer and not self._scorer.dx_remote_allowed(call, now):
            return False
        if self._worked_lookup and not (self._scorer.preferences.allow_dupes if self._scorer else self.config.allow_dupes):
            return not self._worked_lookup(call, frequency, now).duplicate
        return True

    def direct_waiting(self, now: datetime) -> bool:
        return bool(self.pending_direct_snapshot(now)) or any(
            item.kind is CandidateKind.DIRECT_CALLER
            and now - item.event.observed_at <= timedelta(seconds=self.config.stale_decode_seconds)
            for item in self._candidates.values()
        )

    @property
    def session_priority(self) -> str:
        return self.session_priorities[0] if self.session_priorities else ""

    @session_priority.setter
    def session_priority(self, station: str) -> None:
        self.session_priorities = [station] if station else []

    def toggle_priority(self, station: str) -> None:
        station = station.strip().upper()
        if not station:
            self.session_priorities.clear()
        elif station in self.session_priorities:
            self.session_priorities.remove(station)
        else:
            self.session_priorities.append(station)

    def mix_waiting(self, now: datetime) -> bool:
        window = self._candidate_window
        return bool(self._candidates or (window and (now - window.last_decode_at).total_seconds()
                                         < self.config.candidate_collection_seconds))

    def dx_local_priority(self, now):
        if not self.dx.running and not self.session_priority:
            return False
        return any(
            now - item.event.observed_at <= timedelta(seconds=self.config.stale_decode_seconds)
            and (item.kind is CandidateKind.DIRECT_CALLER or item.station in self.session_priorities
                 or self.dx.priority(item.station, item.event.parsed.grid)[0])
            for item in self._candidates.values()
        )

    def outgoing_allowed(self, event: DecodeEvent, now: datetime) -> bool:
        if not self._scorer:
            return True
        prefs = self._scorer.preferences
        if not self._scorer.dx_remote_allowed(event.parsed.sender, now):
            return False
        return not prefs.minimum_distance_km or (self._scorer.grid_distance(event) or 0) >= prefs.minimum_distance_km

    def _selection_key(self, candidate):
        rank = self.dx.priority(candidate.station, candidate.event.parsed.grid)[0] if candidate.event.mode == "FT8" else 0
        strategy = self._scorer.strategy_rank(candidate) if self._scorer else 0
        calls = self.session_priorities
        priority = len(calls) - calls.index(candidate.station) if candidate.station in calls else 0
        return priority, rank, strategy, candidate.score, -candidate.event.observed_at.timestamp()

    def observe(
        self,
        event: DecodeEvent,
        now: datetime | None = None,
        *,
        allow_direct_during_attempt: bool = False,
        answering_cq: bool = False,
    ) -> Candidate | None:
        now = now or event.observed_at
        self._prune(now)
        promoting_pending = self._promoting_pending is not None
        if self.state.session.state is QsoState.IDLE and not promoting_pending and not self._rescanning_candidates:
            self._touch_candidate_window(event, now)
        message = event.parsed
        direct_to_local = message.is_addressed_to(self.config.local_callsign) and message.kind in {
            MessageKind.DIRECTED,
            MessageKind.REPORT,
            MessageKind.R_REPORT,
        }
        if direct_to_local:
            direct_df = event.original.delta_frequency if event.original is not None else -1
            LOGGER.info("[DIRECT] received station=%s df=%s", message.sender, direct_df if direct_df >= 0 else "-")
        if now - event.observed_at > timedelta(seconds=self.config.stale_decode_seconds):
            LOGGER.info("[ENGINE] candidate refused reason=stale text=%s", event.parsed.raw)
            if direct_to_local:
                self._log_direct_rejected(message.sender, "STALE")
            self._emit(EngineEventKind.CANDIDATE_REFUSED, event.parsed.sender, "stale")
            return None
        identity = self._event_identity(event)
        if identity in self._seen and not promoting_pending and not self._rescanning_candidates:
            LOGGER.info("[ENGINE] candidate refused reason=duplicate text=%s", event.parsed.raw)
            self._emit(EngineEventKind.CANDIDATE_REFUSED, event.parsed.sender, "duplicate decode")
            return None
        self._remember_decode(identity, event, now)

        qso_active = self.state.session.state is not QsoState.IDLE
        if qso_active and message.kind not in {MessageKind.CQ, MessageKind.QRZ} and not (
            allow_direct_during_attempt and direct_to_local
        ):
            if direct_to_local and message.sender != self.state.session.remote_callsign:
                self.queue_pending_direct(event, now, "current QSO active")
                return None
            LOGGER.info(
                "[ENGINE] candidate refused sender=%s reason=active QSO state=%s remote=%s",
                event.parsed.sender,
                self.state.session.state.name,
                self.state.session.remote_callsign or "-",
            )
            self.state.observe(event)
            self._emit(EngineEventKind.CANDIDATE_REFUSED, event.parsed.sender, "active QSO")
            return None
        if qso_active:
            LOGGER.info(
                "[ENGINE] queued candidate during active QSO station=%s remote=%s",
                message.sender,
                self.state.session.remote_callsign,
            )
        elif direct_to_local:
            band = BandResolver().resolve(event.frequency) if event.frequency is not None else None
            if self.pending_direct_calls.refresh(event, now, band or "unknown"):
                LOGGER.info("[DIRECT] pending refreshed station=%s reason=fresh Decode", message.sender)
        if direct_to_local:
            kind = CandidateKind.DIRECT_CALLER
            score = self.config.direct_caller_priority + event.snr
            force_priority = True
            LOGGER.info("[ENGINE] direct caller detected: %s", message.sender)
        elif message.kind in {MessageKind.CQ, MessageKind.QRZ}:
            kind = CandidateKind.CQ
            score = event.snr
            force_priority = False
        else:
            LOGGER.info("[ENGINE] candidate refused reason=exchange not actionable text=%s", message.raw)
            self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, "exchange not actionable")
            return None

        busy = self._stations_busy_in_period.get(message.sender)
        if busy is not None and self._is_busy_in_same_rx_period(busy, event):
            reason = f"working {busy.other}"
            LOGGER.info("[ENGINE] candidate refused station=%s reason=%s", message.sender, reason)
            self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, reason)
            if direct_to_local:
                self._log_direct_rejected(message.sender, "REMOTE_BUSY")
            return None

        if kind is CandidateKind.CQ:
            cq_result = self._cq_eligibility.evaluate(message)
            if not cq_result.accepted:
                LOGGER.info(
                    "[ENGINE] candidate refused station=%s reason=%s",
                    message.sender,
                    cq_result.reason,
                )
                self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, cq_result.reason)
                return None

        scorer_checks_dupes = self._scorer is not None and not self._scorer.preferences.allow_dupes
        worked: WorkedCheck | None = None
        if (not self.config.allow_dupes or scorer_checks_dupes) and self._worked_lookup is not None:
            eligibility_at = now if promoting_pending or self._rescanning_candidates else event.observed_at
            worked = self._worked_lookup(message.sender, event.frequency, eligibility_at)
            if worked.band is None:
                LOGGER.info(
                    "[ENGINE] candidate refused station=%s reason=unable to resolve band",
                    message.sender,
                )
                self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, "unable to resolve band")
                if direct_to_local:
                    self._log_direct_rejected(message.sender, "UNKNOWN_BAND")
                return None
            if self._scorer is None and worked.duplicate:
                reason = "worked previously" if worked.scope == "history" else "worked today"
                LOGGER.info(
                    "[ENGINE] candidate refused station=%s reason=%s band=%s",
                    message.sender,
                    reason,
                    worked.band,
                )
                self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, f"{reason} band={worked.band}")
                if direct_to_local:
                    self._log_direct_rejected(message.sender, "WORKED_TODAY")
                return None
        metadata = None
        breakdown = None
        if self._scorer is not None:
            scoring = self._scorer.evaluate(
                event,
                kind,
                worked,
                now if promoting_pending or self._rescanning_candidates else None,
            )
            if not scoring.accepted:
                LOGGER.info(
                    "[ENGINE] candidate refused station=%s reason=%s",
                    message.sender,
                    scoring.reason,
                )
                self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, scoring.reason)
                if direct_to_local:
                    self._log_direct_rejected(message.sender, self._direct_blocker_name(scoring.reason))
                return None
            score = scoring.breakdown.total
            metadata = scoring.metadata
            breakdown = scoring.breakdown
            force_priority = scoring.force_priority
            LOGGER.debug(
                "[SCORE] station=%s total=%d components=%s force_priority=%s",
                message.sender,
                scoring.breakdown.total,
                ",".join(f"{item.name}:{item.value}" for item in scoring.breakdown.components) or "none",
                scoring.force_priority,
            )
        cooldown = self._cooldowns.get(message.sender)
        if cooldown is not None and now < cooldown.until:
            # A fresh reply to our own CQ supersedes a passive observation only.
            # Same-period conflicts and cooldowns from abandoned QSOs still veto it.
            answered = (answering_cq and cooldown.kind is CooldownKind.REMOTE_BUSY_OTHER_QSO
                        and cooldown.passive)
            if direct_to_local and (cooldown.kind.is_soft_for_direct_call() or answered):
                LOGGER.info("[DIRECT] hard_blockers=[]")
                LOGGER.info("[DIRECT] soft_blockers=[%s]", cooldown.kind.name)
                LOGGER.info(
                    "[ENGINE] direct call overrides soft cooldown station=%s previous_reason=%s",
                    message.sender,
                    cooldown.kind.name,
                )
                LOGGER.info(
                    "[DIRECT] override soft blocker=%s station=%s previous_reason=%s",
                    cooldown.kind.name,
                    message.sender,
                    cooldown.reason,
                )
                del self._cooldowns[message.sender]
            else:
                LOGGER.info(
                    "[ENGINE] candidate refused station=%s cooldown=%s reason=%s until=%s",
                    message.sender,
                    cooldown.kind.name,
                    cooldown.reason,
                    cooldown.until.isoformat(),
                )
                if direct_to_local:
                    self._log_direct_rejected(message.sender, f"COOLDOWN_{cooldown.kind.name}")
                self._emit(EngineEventKind.CANDIDATE_REFUSED, message.sender, cooldown.reason)
                return None
        elif direct_to_local:
            LOGGER.info("[DIRECT] hard_blockers=[]")
            LOGGER.info("[DIRECT] soft_blockers=[]")
        candidate = Candidate(
            station=message.sender,
            kind=kind,
            event=event,
            score=score,
            force_priority=force_priority,
            **({"metadata": metadata} if metadata is not None else {}),
            **({"score_breakdown": breakdown} if breakdown is not None else {}),
        )
        current = self._candidates.get(candidate.station)
        if current is None or candidate.score > current.score:
            # Provisional rankings only explain a CQ preempted by a direct call.
            # The actual decision always ranks the whole viable pool at closure.
            previous = None
            if (direct_to_local and not promoting_pending and self._candidate_window is not None
                    and LOGGER.isEnabledFor(logging.INFO)
                    and any(item.kind is CandidateKind.CQ for item in self._candidates.values())):
                previous = self._provisional()
            self._candidates[candidate.station] = candidate
            if promoting_pending:
                age = self._promoting_pending.age_seconds(now) if self._promoting_pending is not None else 0.0
                recency = max(
                    0,
                    round(20 * (1 - age / self.config.pending_direct_ttl_seconds)),
                )
                components = candidate.score_breakdown.components + (ScoreComponent("RECENCY", recency),)
                candidate = replace(
                    candidate,
                    score=candidate.score + recency,
                    score_breakdown=ScoreBreakdown(candidate.score + recency, components),
                )
                self._candidates[candidate.station] = candidate
                self._pending_candidate_stations.add(candidate.station)
                LOGGER.info(
                    "[DIRECT] pending candidate %s score=%d age=%.1f repeats=%d",
                    candidate.station,
                    candidate.score,
                    age,
                    self._promoting_pending.repeat_count if self._promoting_pending is not None else 1,
                )
            LOGGER.info(
                "[ENGINE] candidate %s: %s score=%d state=%s",
                "direct call" if kind is CandidateKind.DIRECT_CALLER else "CQ",
                candidate.station,
                candidate.score,
                self.state.session.state.name,
            )
            LOGGER.debug(
                "[CANDIDATE] station=%s kind=%s snr=%d frequency=%s mode=%s df=%s score=%d worked_today=%s",
                candidate.station,
                candidate.kind.name,
                event.snr,
                event.frequency or "-",
                event.mode,
                event.original.delta_frequency if event.original is not None else "-",
                candidate.score,
                worked.duplicate if worked is not None else "unknown",
            )
            self._emit(EngineEventKind.CANDIDATE_ADDED, candidate.station, "accepted", candidate)
            LOGGER.info(
                "[WINDOW] candidate %s %s",
                "DIRECT" if candidate.kind is CandidateKind.DIRECT_CALLER else "CQ",
                candidate.station,
            )
            if previous is not None and previous.kind is CandidateKind.CQ:
                provisional = self._provisional()
                if provisional.kind is CandidateKind.DIRECT_CALLER and provisional.station != previous.station:
                    LOGGER.info(
                        "[ENGINE] candidate preempted old=%s type=CQ new=%s type=DIRECT_CALL",
                        previous.station,
                        provisional.station,
                    )
            if direct_to_local:
                LOGGER.info("[DIRECT] candidate accepted station=%s", candidate.station)
            return candidate
        else:
            LOGGER.info(
                "[ENGINE] candidate refused station=%s reason=lower duplicate score=%d",
                candidate.station,
                score,
            )
            self._emit(EngineEventKind.CANDIDATE_REFUSED, candidate.station, "lower duplicate score", candidate)
        return None

    def note_decode_arrival(self, period_key: tuple[object, ...], now: datetime) -> None:
        """Extend the RX batch even when the Decode is later rejected."""
        if self.state.session.state is QsoState.IDLE:
            self._touch_candidate_window_key(period_key, now)

    def add_event_listener(self, listener: Callable[[EngineEvent], None]) -> None:
        """Register a passive observer without replacing the GUI listener."""
        self._event_listeners.append(listener)

    def note_station_working_other(self, event: DecodeEvent) -> bool:
        """Withdraw a queued CQ when its sender is now working another station.

        A decoded directed exchange is authoritative only for its own FT8 RX
        period.  It prevents us from replying to an older CQ from the same
        decode batch and places the station on a short, session-only cooldown
        for the following periods.  This avoids repeatedly pursuing a stale
        CQ while the station is still completing its other QSO.  A fresh
        direct call to the local station remains allowed to override it.
        """
        message = event.parsed
        if (
            message.kind in {MessageKind.CQ, MessageKind.QRZ}
            or message.addressee is None
            or message.is_addressed_to(self.config.local_callsign)
        ):
            return False
        station = message.sender.upper()
        period_key = self._candidate_period_key(event)
        self._stations_busy_in_period[station] = BusyStation(period_key, message.addressee, event.observed_at)
        cooldown_seconds = min(60.0, self.config.remote_busy_cooldown_seconds)
        previous = self.cooldown_for(station, event.observed_at)
        if cooldown_seconds > 0 and (not previous or previous.passive or previous.kind.is_soft_for_direct_call()):
            cooldown = self._set_station_cooldown(
                station,
                event.observed_at,
                cooldown_seconds,
                CooldownKind.REMOTE_BUSY_OTHER_QSO,
                f"observed working {message.addressee}",
                passive=True,
            )
            LOGGER.info(
                "[ENGINE] station cooldown station=%s reason=observed working %s until=%s",
                station,
                message.addressee,
                cooldown.until.isoformat(),
            )
        candidate = self._candidates.pop(station, None)
        if candidate is None:
            return False
        self._pending_candidate_stations.discard(station)
        LOGGER.info(
            "[ENGINE] candidate withdrawn station=%s reason=working %s",
            station,
            message.addressee,
        )
        self._emit(EngineEventKind.CANDIDATE_REFUSED, station, f"working {message.addressee}", candidate)
        return True

    def decide(
        self,
        now: datetime,
        *,
        promote_pending_direct: bool = True,
        direct_only: bool = False,
        context_frequency: int | None = None,
        context_mode: str | None = None,
    ) -> IntendedAction | None:
        if not self.config.autocall_enabled or self.state.session.state is not QsoState.IDLE:
            LOGGER.debug(
                "[ENGINE] no decision autocall=%s state=%s",
                self.config.autocall_enabled,
                self.state.session.state.name,
            )
            return None
        post_qso_rescan = self._post_qso_rescan_pending
        if post_qso_rescan:
            self._rescan_queued_candidates(now, context_frequency, context_mode)
        if promote_pending_direct:
            self._promote_pending_direct_calls(now)
        max_age = timedelta(seconds=self.config.stale_decode_seconds)
        viable = [
            candidate
            for candidate in self._candidates.values()
            if now - candidate.event.observed_at <= max_age
            and (not direct_only or candidate.kind is CandidateKind.DIRECT_CALLER)
        ]
        if not viable:
            return None
        window = self._candidate_window
        has_pending = any(candidate.station in self._pending_candidate_stations for candidate in viable)
        if (
            not has_pending
            and window is not None
            and now - window.last_decode_at < timedelta(seconds=self.config.candidate_collection_seconds)
        ):
            LOGGER.debug("[WINDOW] waiting for decode window last_decode=%s", window.last_decode_at.isoformat())
            return None
        direct_count = sum(candidate.kind is CandidateKind.DIRECT_CALLER for candidate in viable)
        LOGGER.info(
            "[WINDOW] closing candidates=%d direct_candidates=%d cq_candidates=%d",
            len(viable),
            direct_count,
            len(viable) - direct_count,
        )
        direct = [candidate for candidate in viable if candidate.kind is CandidateKind.DIRECT_CALLER]
        waiting_refresh = tuple(
            entry for entry in self.pending_direct_calls.entries(now) if entry.waiting_for_refresh
        )
        if waiting_refresh and not direct:
            LOGGER.info(
                "[DIRECT] WAITING_DIRECT_REFRESH stations=%s",
                ",".join(entry.station for entry in waiting_refresh),
            )
            return None
        forced_direct = [candidate for candidate in direct if candidate.force_priority]
        if forced_direct or (direct and (self.dx.running or self.session_priority)):
            pool = forced_direct or direct
            reason = "direct caller"
        elif direct:
            pool = viable
            reason = "direct caller competes by score"
        else:
            pool = viable
            reason = "CQ candidate"
        selected = max(pool, key=self._selection_key)
        if selected.event.mode == "FT8" and self.dx.priority(selected.station, selected.event.parsed.grid)[0]:
            self.dx.local(selected.station, now, selected.event.parsed.grid)
        selected_was_pending = selected.station in self._pending_candidate_stations
        reason = (
            "PENDING_DIRECT_CALL"
            if selected_was_pending
            else "direct caller"
            if selected.kind is CandidateKind.DIRECT_CALLER
            else "CQ candidate"
        )
        self._candidates.clear()
        self._pending_candidate_stations.clear()
        self._candidate_window = None
        selected_pending = (
            self.pending_direct_calls.remove(selected.station)
            if selected.kind is CandidateKind.DIRECT_CALLER
            else None
        )
        if selected_pending is not None:
            self._emit(EngineEventKind.PENDING_DIRECT_REMOVED, selected.station, "selected", selected)
        self._pending_actions[selected.station] = selected.event
        LOGGER.info(
            "[ENGINE] selected: %s reason=%s state=%s",
            selected.station,
            reason,
            self.state.session.state.name,
        )
        if post_qso_rescan:
            LOGGER.info(
                "[ENGINE] post-QSO candidate selected station=%s score=%d",
                selected.station,
                selected.score,
            )
        self._emit(EngineEventKind.CANDIDATE_SELECTED, selected.station, reason, selected)
        action_kind = (
            ActionKind.DIRECT_REPLY
            if selected.kind is CandidateKind.DIRECT_CALLER
            else ActionKind.CQ_REPLY
        )
        return IntendedAction(
            action_kind,
            selected.station,
            reason,
            selected.event.original,
            selected.event.observed_at,
        )

    def record_action_outcome(self, action: IntendedAction, outcome: ActionOutcome, now: datetime) -> None:
        """Apply execution evidence separately from the proposed decision."""
        event = self._pending_actions.pop(action.station, None)
        if event is None:
            LOGGER.warning("[ENGINE] ignored action outcome without pending proposal station=%s", action.station)
            return
        LOGGER.info("[ENGINE] action outcome=%s station=%s", outcome.name, action.station)
        if outcome is ActionOutcome.SENT:
            self._set_station_cooldown(
                action.station,
                now,
                self.config.dry_run_cooldown_seconds,
                CooldownKind.STATION_RETRY,
                "initiation cooldown",
            )
            if action.kind is ActionKind.DIRECT_REPLY:
                self._direct_reply_events[action.station] = event
                self.state.start_from_observed_exchange(
                    event,
                )
                self.state.mark_direct_reply_sent(now)
            elif self.state.session.state is QsoState.IDLE:
                self.state.start_station(
                    event,
                    now,
                )
            LOGGER.info(
                "[ENGINE] action sent station=%s state=%s reason=reply sent",
                action.station,
                self.state.session.state.name,
            )
            if action.kind is ActionKind.CQ_REPLY:
                LOGGER.info("[ENGINE] QSO active remote=%s", action.station)
            return
        if outcome is ActionOutcome.REJECTED_LOCAL:
            if action.kind is ActionKind.DIRECT_REPLY:
                self._retain_direct_reply_for_refresh(action.station, event, now, "local Reply rejection")
            LOGGER.info(
                "[ENGINE] action rejected locally station=%s state=%s cooldown=none",
                action.station,
                self.state.session.state.name,
            )
            return
        if action.kind is ActionKind.DIRECT_REPLY and outcome is ActionOutcome.FAILED:
            self._retain_direct_reply_for_refresh(action.station, event, now, "Reply transport failure")
        cooldown_until = now + timedelta(seconds=self.config.dry_run_cooldown_seconds)
        self._set_station_cooldown(
            action.station,
            now,
            self.config.dry_run_cooldown_seconds,
            CooldownKind.STATION_RETRY,
            "dry-run cooldown",
        )
        LOGGER.info(
            "[ENGINE] action outcome=%s station=%s state=%s cooldown_until=%s",
            outcome.name,
            action.station,
            self.state.session.state.name,
            cooldown_until.isoformat(),
        )

    def preflight_action(self, action: IntendedAction) -> bool:
        """Check the selected Decode once more immediately before Reply."""
        event = self._pending_actions.get(action.station)
        if event is None:
            return False
        busy = self._stations_busy_in_period.get(action.station.upper())
        if busy is None or not self._is_busy_in_same_rx_period(busy, event):
            return True
        self._pending_actions.pop(action.station, None)
        LOGGER.info(
            "[ENGINE] reply skipped station=%s reason=working %s before Reply",
            action.station,
            busy.other,
        )
        self._emit(EngineEventKind.CANDIDATE_REFUSED, action.station, f"working {busy.other} before Reply")
        return False

    def invalidate_instance_decodes(self, instance_id: str, *, reason: str = "CLEAR") -> None:
        """Discard candidates and pending actions on Clear or a change of dial, mode or instance."""
        self._candidates = {
            station: candidate
            for station, candidate in self._candidates.items()
            if candidate.event.original is None or candidate.event.original.instance_id != instance_id
        }
        self._pending_actions = {
            station: event
            for station, event in self._pending_actions.items()
            if event.original is None or event.original.instance_id != instance_id
        }
        self._direct_reply_events = {
            station: event
            for station, event in self._direct_reply_events.items()
            if event.original is None or event.original.instance_id != instance_id
        }
        for entry in self.pending_direct_calls.invalidate_instance(instance_id):
            LOGGER.info("[DIRECT] pending rejected station=%s reason=%s", entry.station, reason)
            self._emit(EngineEventKind.PENDING_DIRECT_REMOVED, entry.station, reason)
        LOGGER.info("[ENGINE] invalidated Decode candidates instance=%s reason=%s", instance_id, reason)

    def queue_pending_direct(self, event: DecodeEvent, now: datetime, reason: str) -> None:
        """Retain an addressed Direct Call until the active QSO/finalization can release it."""
        station = event.parsed.sender
        band = BandResolver().resolve(event.frequency) if event.frequency is not None else None
        if self._scorer:
            if self._scorer.excluded(station, incoming=True):
                return
        self.pending_direct_calls.offer(event, now, band or "unknown")
        session = self.state.session
        LOGGER.info(
            "[DIRECT] pending station=%s reason=%s current_remote=%s",
            station,
            reason,
            session.remote_callsign or "-",
        )
        if session.state is not QsoState.IDLE:
            LOGGER.info(
                "[DIRECT] pending direct caller %s current_attempt=%s progressed=%s",
                station,
                session.remote_callsign or "-",
                "yes" if session.state is QsoState.QSO_ACTIVE else "no",
            )
        pending_candidate = Candidate(
            station,
            CandidateKind.DIRECT_CALLER,
            event,
            self.config.direct_caller_priority + event.snr,
            force_priority=True,
        )
        self._emit(
            EngineEventKind.PENDING_DIRECT_ADDED,
            station,
            "Waiting for current QSO to finish",
            pending_candidate,
        )

    def cancel_pending_action(self, action: IntendedAction, reason: str) -> bool:
        if self._pending_actions.pop(action.station, None) is None:
            return False
        LOGGER.info("[ENGINE] pending action cancelled station=%s reason=%s", action.station, reason)
        return True

    def complete_qso(self, station: str, instance_id: str | None, reason: str) -> bool:
        if not self.state.matches_remote(station, instance_id):
            return False
        remote = self.state.session.remote_callsign
        self.state.mark_complete(reason)
        LOGGER.info("[QSO id=%s] complete remote=%s reason=%s", self.state.session.qso_id, remote, reason)
        self._queue_post_qso_rescan("QSO complete")
        self._pending_actions.clear()
        self._direct_reply_events.pop(station.upper(), None)
        self.state.reset()
        return True

    def finalize_observed_completion(self, reason: str) -> bool:
        if self.state.session.state is not QsoState.COMPLETE:
            return False
        remote = self.state.session.remote_callsign
        LOGGER.info("[QSO id=%s] complete remote=%s reason=%s", self.state.session.qso_id, remote, reason)
        self._queue_post_qso_rescan("QSO complete")
        self._pending_actions.clear()
        self._direct_reply_events.clear()
        self.state.reset()
        return True

    def abort_qso(
        self,
        reason: str,
        now: datetime | None = None,
        cooldown_seconds: float | None = None,
        cooldown_kind: CooldownKind = CooldownKind.STALLED_QSO,
        preserve_candidates: bool = False,
    ) -> bool:
        if self.state.session.state is QsoState.IDLE:
            return False
        remote = self.state.session.remote_callsign
        LOGGER.info("[QSO id=%s] abandoned remote=%s reason=%s", self.state.session.qso_id, remote, reason)
        if remote is not None and now is not None and cooldown_seconds is not None:
            reason_text = (
                "remote busy with another QSO"
                if cooldown_kind is CooldownKind.REMOTE_BUSY_OTHER_QSO
                else "remote returned to CQ"
                if cooldown_kind is CooldownKind.REMOTE_RETURNED_TO_CQ
                else "temporary stalled-QSO cooldown"
            )
            cooldown = self._set_station_cooldown(
                remote,
                now,
                cooldown_seconds,
                cooldown_kind,
                reason_text,
            )
            LOGGER.info("[ENGINE] station cooldown %s until=%s", remote, cooldown.until.isoformat())
        if not preserve_candidates:
            self._candidates.clear()
        else:
            self._queue_post_qso_rescan("immediate candidate")
        self._pending_actions.clear()
        self._direct_reply_events.pop((remote or "").upper(), None)
        if now is not None:
            # Include the final unanswered slots in the logged attempt duration.
            self.state.touch(now)
        self.state.abort(reason)
        return True

    def remote_engaged_other(self, event: DecodeEvent, now: datetime) -> tuple[str, str] | None:
        session = self.state.session
        message = event.parsed
        if session.state is QsoState.IDLE or session.remote_callsign is None:
            return None
        if message.sender != session.remote_callsign or message.addressee is None:
            return None
        if (
            session.instance_id is not None
            and event.original is not None
            and event.original.instance_id != session.instance_id
        ):
            return None
        if message.is_addressed_to(session.local_callsign):
            return None
        remote = session.remote_callsign
        other = message.addressee
        LOGGER.warning("[ENGINE] remote engaged another station remote=%s other=%s", remote, other)
        LOGGER.warning("[ENGINE] QSO abandoned remote=%s reason=working %s", remote, other)
        return remote, other

    def remote_cq_during_attempt(self, event: DecodeEvent, now: datetime) -> str | None:
        session = self.state.session
        message = event.parsed
        if session.state not in {QsoState.CALLING_STATION, QsoState.DIRECT_REPLY_SENT}:
            return None
        if session.remote_callsign is None or message.sender != session.remote_callsign:
            return None
        if (
            session.instance_id is not None
            and event.original is not None
            and event.original.instance_id != session.instance_id
        ):
            return None
        if message.kind not in {MessageKind.CQ, MessageKind.QRZ}:
            return None
        identity = self._event_identity(event)
        if identity in self._seen:
            return "ignored"
        self._remember_decode(identity, event, now)
        period_key = (
            event.original.instance_id,
            event.original.decode_time,
            event.mode,
        ) if event.original is not None else (event.mode, event.observed_at)
        if session.last_remote_cq_period == period_key:
            return "ignored"
        session.last_remote_cq_period = period_key
        session.remote_cq_count += 1
        maximum = self.config.max_remote_cq_during_attempt
        if session.remote_cq_count < maximum:
            LOGGER.info(
                "[ENGINE] remote CQ during attempt remote=%s count=%d/%d",
                session.remote_callsign,
                session.remote_cq_count,
                maximum,
            )
            return "tolerated"
        remote = session.remote_callsign
        LOGGER.warning(
            "[ENGINE] remote returned to CQ remote=%s count=%d/%d",
            remote,
            session.remote_cq_count,
            maximum,
        )
        return "aborted"

    def cooldown_for(self, station: str, now: datetime) -> StationCooldown | None:
        cooldown = self._cooldowns.get(station.upper())
        return cooldown if cooldown is not None and cooldown.until > now else None

    def _remember_decode(self, identity: str, event: DecodeEvent, now: datetime) -> None:
        self._seen[identity] = now
        # A promoted or delayed candidate may expire before its duplicate marker.
        earliest = min(event.observed_at, now)
        if self._oldest_decode is None or earliest < self._oldest_decode:
            self._oldest_decode = earliest

    def _prune(self, now: datetime) -> None:
        # Lower bounds can become conservative after a removal or refresh.
        # Rebuild only when an expiry is possible, not for each decode in a batch.
        cutoff = now - timedelta(seconds=self.config.stale_decode_seconds)
        if self._oldest_decode is not None and self._oldest_decode < cutoff:
            self._seen = {identity: seen_at for identity, seen_at in self._seen.items() if seen_at >= cutoff}
            self._candidates = {
                call: candidate
                for call, candidate in self._candidates.items()
                if candidate.event.observed_at >= cutoff
            }
            observed = (item.event.observed_at for item in self._candidates.values())
            self._oldest_decode = min(chain(self._seen.values(), observed), default=None)
        if self._cooldowns and (self._next_cooldown is None or self._next_cooldown <= now):
            self._cooldowns = {call: cd for call, cd in self._cooldowns.items() if cd.until > now}
            self._next_cooldown = min((cd.until for cd in self._cooldowns.values()), default=None)
        for entry in self.pending_direct_calls.prune(now):
            self._emit(EngineEventKind.PENDING_DIRECT_REMOVED, entry.station, "TTL_EXPIRED")

    def _promote_pending_direct_calls(self, now: datetime) -> None:
        self._prune(now)
        for entry in self.pending_direct_calls.entries(now):
            age = now - entry.event.observed_at
            if entry.waiting_for_refresh or age > timedelta(seconds=self.config.stale_decode_seconds):
                self.pending_direct_calls.require_refresh(entry.station)
                LOGGER.info(
                    "[DIRECT] WAITING_DIRECT_REFRESH station=%s age=%.1f",
                    entry.station,
                    age.total_seconds(),
                )
                continue
            self._promoting_pending = entry
            self._pending_rejection_reason = "USER_RULE"
            try:
                candidate = self.observe(entry.event, now)
            finally:
                self._promoting_pending = None
            if candidate is not None:
                continue
            self.pending_direct_calls.remove(entry.station)
            LOGGER.info(
                "[DIRECT] pending rejected station=%s reason=%s",
                entry.station,
                self._pending_rejection_reason,
            )
            self._emit(
                EngineEventKind.PENDING_DIRECT_REMOVED,
                entry.station,
                self._pending_rejection_reason,
            )

    def invalidate_pending_context(self, instance_id: str, band: str, mode: str) -> None:
        # A promoted caller may still be in the collection window when Status changes.
        for call, item in list(self._candidates.items()):
            if item.kind is not CandidateKind.DIRECT_CALLER:
                continue
            original = item.event.original
            if (item.event.mode != mode or (original and original.instance_id != instance_id)
                    or (item.event.frequency and BandResolver().resolve(item.event.frequency) != band)):
                self._candidates.pop(call)
                self._pending_candidate_stations.discard(call)
        for entry in self.pending_direct_calls.invalidate_context(instance_id, band, mode):
            LOGGER.info("[DIRECT] pending rejected station=%s reason=CONTEXT_CHANGED", entry.station)
            self._emit(EngineEventKind.PENDING_DIRECT_REMOVED, entry.station, "CONTEXT_CHANGED")

    def pending_direct_snapshot(self, now: datetime) -> list[dict[str, object]]:
        for entry in self.pending_direct_calls.prune(now):
            self._emit(EngineEventKind.PENDING_DIRECT_REMOVED, entry.station, "TTL_EXPIRED")
        return self.pending_direct_calls.snapshot(now)

    @property
    def collecting(self):
        return bool(self._candidates)

    def clear_candidates(self) -> None:
        self._candidates.clear()
        self._pending_candidate_stations.clear()
        self._candidate_window = None
        self._post_qso_rescan_pending = False

    @property
    def post_qso_rescan_pending(self) -> bool:
        return self._post_qso_rescan_pending

    def _queue_post_qso_rescan(self, reason: str) -> None:
        self._post_qso_rescan_pending = True
        LOGGER.info("[ENGINE] %s; rescanning queued candidates count=%d", reason, len(self._candidates))

    def _rescan_queued_candidates(
        self,
        now: datetime,
        context_frequency: int | None,
        context_mode: str | None,
    ) -> None:
        candidates = tuple(self._candidates.values())
        self._candidates.clear()
        self._pending_candidate_stations.clear()
        self._candidate_window = None
        self._post_qso_rescan_pending = False
        self._rescanning_candidates = True
        try:
            for candidate in candidates:
                self._rescan_rejection_reason = "normal eligibility recheck"
                if context_frequency is not None and candidate.event.frequency != context_frequency:
                    self._rescan_rejection_reason = "dial frequency context changed"
                elif context_mode is not None and candidate.event.mode != context_mode:
                    self._rescan_rejection_reason = "mode context changed"
                else:
                    rescored = self.observe(candidate.event, now)
                    if rescored is not None:
                        continue
                LOGGER.info(
                    "[ENGINE] post-QSO candidate rejected station=%s reason=%s",
                    candidate.station,
                    self._rescan_rejection_reason,
                )
        finally:
            self._rescanning_candidates = False

    def _touch_candidate_window(self, event: DecodeEvent, now: datetime) -> None:
        self._touch_candidate_window_key(self._candidate_period_key(event), now)

    def _touch_candidate_window_key(self, period_key: tuple[object, ...], now: datetime) -> None:
        if self._candidate_window is None:
            self._candidate_window = CandidateWindow(period_key, now)
            return
        if self._candidate_window.period_key != period_key:
            if self._candidates:
                LOGGER.info(
                    "[WINDOW] replacing unclosed period old_candidates=%d",
                    len(self._candidates),
                )
                self._candidates.clear()
            self._stations_busy_in_period.clear()
            self._candidate_window = CandidateWindow(period_key, now)
            return
        self._candidate_window.last_decode_at = now

    def confirm_direct_reply(self, station: str) -> None:
        self._direct_reply_events.pop(station.upper(), None)

    def retain_unconfirmed_direct_reply(self, station: str | None, now: datetime) -> None:
        if station is None:
            return
        event = self._direct_reply_events.pop(station.upper(), None)
        if event is not None:
            self._retain_direct_reply_for_refresh(station, event, now, "Reply confirmation timeout")

    def _retain_direct_reply_for_refresh(
        self,
        station: str,
        event: DecodeEvent,
        now: datetime,
        reason: str,
    ) -> None:
        self.queue_pending_direct(event, now, reason)
        self.pending_direct_calls.require_refresh(station)
        LOGGER.info("[DIRECT] WAITING_DIRECT_REFRESH station=%s reason=%s", station, reason)

    def _provisional(self) -> Candidate:
        """Rank the current non-empty pool for the preemption diagnostic."""
        forced = [item for item in self._candidates.values()
                  if (item.kind is CandidateKind.DIRECT_CALLER if self.dx.running else item.force_priority)]
        return max(forced or self._candidates.values(), key=self._selection_key)

    @staticmethod
    def _log_direct_rejected(station: str, blocker: str) -> None:
        LOGGER.info("[DIRECT] hard_blockers=[%s]", blocker)
        LOGGER.info("[DIRECT] soft_blockers=[]")
        LOGGER.info("[DIRECT] rejected station=%s blocker=%s", station, blocker)

    @staticmethod
    def _direct_blocker_name(reason: str) -> str:
        lowered = reason.lower()
        if "worked today" in lowered:
            return "WORKED_TODAY"
        if "blacklisted" in lowered:
            return "BLACKLIST"
        if "snr below" in lowered:
            return "MINIMUM_SNR"
        if "ignored until" in lowered:
            return "USER_TEMPORARY_IGNORE"
        if "direct calls ignored" in lowered:
            return "USER_POLICY"
        return "USER_RULE"

    @staticmethod
    def _candidate_period_key(event: DecodeEvent) -> tuple[object, ...]:
        if event.original is not None:
            return (event.original.instance_id, event.original.decode_time, event.mode)
        return (event.mode, event.frequency, event.period)

    def _is_busy_in_same_rx_period(self, busy: BusyStation, event: DecodeEvent) -> bool:
        """Keep an RX-period busy marker from leaking into a later period.

        WSJT-X normally supplies the decode time in the period key.  The short
        time bound is a defensive fallback for delayed or synthetic decodes
        that reuse that key across distinct FT8 periods.
        """
        if busy.period_key != self._candidate_period_key(event):
            return False
        return abs(event.observed_at - busy.observed_at) < timedelta(seconds=15)

    def _emit(
        self,
        kind: EngineEventKind,
        station: str,
        reason: str,
        candidate: Candidate | None = None,
    ) -> None:
        if self._promoting_pending is not None and kind is EngineEventKind.CANDIDATE_REFUSED:
            self._pending_rejection_reason = self._direct_blocker_name(reason)
        if self._rescanning_candidates and kind is EngineEventKind.CANDIDATE_REFUSED:
            self._rescan_rejection_reason = reason
        event = EngineEvent(kind, station, reason, candidate)
        if (not self._rescanning_candidates and self._promoting_pending is None
                and kind in (EngineEventKind.CANDIDATE_ADDED, EngineEventKind.CANDIDATE_REFUSED,
                             EngineEventKind.PENDING_DIRECT_ADDED)):
            self.last_observation = event
        for listener in tuple(self._event_listeners):
            listener(event)

    def _set_station_cooldown(
        self,
        station: str,
        now: datetime,
        seconds: float,
        kind: CooldownKind,
        reason: str,
        *,
        passive: bool = False,
    ) -> StationCooldown:
        cooldown = StationCooldown(now + timedelta(seconds=seconds), kind, reason, passive)
        self._cooldowns[station.upper()] = cooldown
        if self._next_cooldown is None or cooldown.until < self._next_cooldown:
            self._next_cooldown = cooldown.until
        return cooldown

    @staticmethod
    def _event_identity(event: DecodeEvent) -> str:
        return event.unique_id or f"{event.mode}|{event.parsed.raw}|{event.observed_at.isoformat()}"
