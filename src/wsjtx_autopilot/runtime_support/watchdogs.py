"""QSO lifecycle and runaway-TX watchdog handling."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from wsjtx_autopilot.control.dry_run import DryRunControl
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.engine.adaptive import AttemptOutcome
from wsjtx_autopilot.engine.models import MessageKind
from wsjtx_autopilot.engine.parser import parse_ft8_message, tx_tokens
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.wsjtx.models import StatusPacket

from .models import PendingWatchdogHalt

LOGGER = logging.getLogger(__name__)
_WATCHDOG_HALT_CONFIRM_TIMEOUT = timedelta(seconds=2)
_RX_DIAL_SETTLE = timedelta(seconds=2)


@dataclass
class WatchdogDial:
    """Display-only comparison of the interrupted QSO and subsequent RX reports."""

    instance: str
    mode: str
    original: int
    first_seen: datetime | None = None
    observed: int | None = None
    confirmed: bool = False


class WatchdogMixin:
    def _repeat_limit_reached(self, now: datetime, *, tx_status: bool = False) -> bool:
        """Count observed FT8 transmissions, never commands or repeated Status packets."""
        session = self.engine.state.session
        status = self.status
        if (not getattr(self.control, "armed", False) or session.mode != "FT8" or status.mode != "FT8"
                or status.instance_id != session.instance_id or not session.frequency
                or status.dx_call.upper() != session.remote_callsign
                or session.state not in (QsoState.CALLING_STATION, QsoState.QSO_ACTIVE)):
            return False
        calling = session.state is QsoState.CALLING_STATION and not session.incoming
        limit = self.config.max_call_repeats if calling else self.config.max_exchange_repeats
        if limit < 0 or (status.transmitting and not tx_status):
            return False
        # A dial shift between frames must not bypass an existing limit.
        # Only follow nearby 500 Hz steps for this peer on this band. This
        # check can stop repeats, never authorize a call or change the dial.
        offset = abs(status.dial_frequency - session.frequency)
        if offset:
            bands = BandResolver()
            band = bands.resolve(session.frequency)
            if (offset > 2000 or offset % 500 or not band or bands.resolve(status.dial_frequency) != band
                    or self._band_transition_pending()):
                return False
        # AP1 can clear the outgoing text during RX. Only a positive TX
        # report with both callsigns can start a budget.
        phase = session.tx_phase
        if status.transmitting or status.tx_message.strip():
            message = parse_ft8_message(status.tx_message)
            if (not message or message.sender != session.local_callsign or message.addressee != session.remote_callsign
                    or message.kind is MessageKind.SEVENTY_THREE):
                return False
            phase = ("CALL/" if calling else "QSO/") + message.kind.name
        stamp = now.timestamp()
        # Check the previous slot first. If a slow poll missed the last
        # 500 ms of RX, the next matching TX must not grant a fresh slot.
        if (session.tx_count > limit and phase == session.tx_phase and session.tx_slot is not None
                and (stamp >= session.tx_slot + 29.5 or (status.transmitting and stamp >= session.tx_slot + 15))):
            return True
        if status.transmitting:
            # AP1 may supply the message only on a later Status in this TX.
            if session.tx_slot is not None and stamp < session.tx_slot + 15:
                return False
            slot = int((stamp + 1) // 15) * 15
            session.tx_count = session.tx_count + 1 if phase == session.tx_phase else 1
            session.tx_slot, session.tx_phase = slot, phase
            LOGGER.info("[WATCHDOG] remote=%s phase=%s tx=%d repeats_allowed=%d",
                        session.remote_callsign, phase, session.tx_count, limit)
        return False

    def _maintain_qso_lifecycle(self, now: datetime, *, tx_status: bool = False) -> None:
        session = self.engine.state.session
        if session.state is QsoState.IDLE or session.last_activity is None:
            return

        remote = (session.remote_callsign or "").upper()
        tx_message_matches = remote and remote in tx_tokens(self.status.tx_message)
        status_engaged = self.status.dx_call.upper() == remote and tx_message_matches
        inactive = not self.status.transmitting and (not self.status.tx_enabled or not status_engaged)

        if session.state is QsoState.COMPLETE:
            completion_age = (now - session.last_activity).total_seconds()
            if inactive and completion_age >= self.config.qso_completion_grace_seconds:
                if self.engine.finalize_observed_completion("terminal Decode and inactive WSJT-X Status"):
                    self.note_qso_completed(session.remote_callsign or "station inconnue")
                    self._log_ready_for_next_qso()
            return

        if session.state is QsoState.WAITING_FINAL_TX:
            return

        if session.state is QsoState.DIRECT_REPLY_SENT:
            return
        repeats = self._repeat_limit_reached(now, tx_status=tx_status)
        if repeats or session.no_progress_periods >= self.config.max_no_progress_periods:
            if self._watchdog_halt_failed:
                return
            stage = session.progress_stage.name if session.progress_stage is not None else "UNKNOWN"
            if repeats:
                stage = f"{session.tx_phase} repeats={session.tx_count - 1}"
            LOGGER.error(
                "[WATCHDOG] QSO stalled remote=%s stage=%s no_progress=%d/%d",
                remote,
                stage,
                session.no_progress_periods,
                self.config.max_no_progress_periods,
            )
            self.session_diagnostics.autopilot_watchdogs += 1
            label = "Limite de répétitions FT8" if repeats else "Watchdog AutoPilot"
            self.session_diagnostics.note(f"{label} : {remote or 'station inconnue'}")
            reason = "FT8 repeat limit" if repeats else "QSO stalled"
            halted = self._halt_tx(session.instance_id, reason)
            if not halted and not isinstance(self.control, DryRunControl):
                self._disarm_control("halt_tx_failed_stalled_qso", "AutopilotRuntime._maintain_qso_lifecycle")
                self._watchdog_halt_failed = True
                self.last_qso_notice = f"SAFETY FAULT - HaltTx failed ({remote})"
                LOGGER.critical(
                    "[WATCHDOG] HaltTx failed; retaining active QSO and blocking new initiations remote=%s",
                    remote,
                )
                return
            if (repeats and isinstance(self.control, WsjtxUdpControl)
                    and (self.status.tx_enabled or self.status.transmitting)):
                # PTT OFF alone does not confirm that WSJT-X cancelled its next TX.
                self._pending_watchdog_halt = PendingWatchdogHalt(
                    self.status.instance_id, remote, now + _WATCHDOG_HALT_CONFIRM_TIMEOUT,
                    disarm_reason="halt_tx_unconfirmed_repeat_limit", context="REPEAT-LIMIT",
                )
                self.control.request_rx_status(self.status.instance_id)
            self.last_qso_notice = (f"{label} : {remote}" if repeats
                                    else f"QSO abandoned - no progress ({remote}, {stage})")
            if self.engine.abort_qso(
                reason,
                now,
                self.config.stalled_qso_cooldown_seconds,
            ):
                outcome = AttemptOutcome.NO_RESPONSE if repeats and session.tx_phase.startswith("CALL/") else AttemptOutcome.STALLED
                self.note_adaptive_failure(remote, outcome, now)
                self._log_ready_for_next_qso()
            return
        inactivity = (now - session.last_activity).total_seconds()
        if inactive and inactivity > self.config.qso_timeout_seconds:
            outcome = (
                AttemptOutcome.NO_RESPONSE
                if session.state is QsoState.CALLING_STATION
                else AttemptOutcome.STALLED
            )
            if self.engine.abort_qso(
                "QSO inactivity timeout while WSJT-X is not engaged",
                now,
                self.config.stalled_qso_cooldown_seconds,
            ):
                self.note_adaptive_failure(remote, outcome, now)
                self._log_ready_for_next_qso()

    def _handle_wsjtx_tx_watchdog(self, packet: StatusPacket, now: datetime) -> None:
        """Release an active QSO on a new WSJT-X TX watchdog assertion.

        WSJT-X keeps ``tx_watchdog`` asserted until the operator resets it or the
        TX message changes.  Every subsequent Status packet therefore repeats
        the same flag, including unrelated changes such as a TX frequency
        update.  Only the false-to-true transition is a new watchdog event; a
        latched flag must not abandon each new QSO.  We still honour a latched
        flag while WSJT-X reports TX activity, so runaway transmission remains
        stopped immediately.
        """
        instance_id = packet.header.instance_id or ""
        was_active = self._wsjtx_watchdog_active.get(instance_id, False)
        self._wsjtx_watchdog_active[instance_id] = packet.tx_watchdog
        if not packet.tx_watchdog:
            return
        if was_active and not (packet.transmitting or packet.tx_enabled):
            LOGGER.debug("[WATCHDOG] ignoring latched WSJT-X watchdog instance=%s", instance_id or "-")
            return
        if self._pending_watchdog_halt is not None:
            return
        session = self.engine.state.session
        if session.state is QsoState.IDLE:
            return
        remote = (session.remote_callsign or "").upper()
        stage = session.progress_stage.name if session.progress_stage is not None else "UNKNOWN"
        LOGGER.warning(
            "[WATCHDOG] WSJT-X Runaway TX watchdog remote=%s stage=%s; abandoning immediately",
            remote or "unknown",
            stage,
        )
        self.session_diagnostics.wsjtx_watchdogs += 1
        self.session_diagnostics.note(f"Watchdog WSJT-X : {remote or 'station inconnue'}")
        # AP1 can report the trip with TX already off. Its watchdog flag
        # can still be set when the next batch of decodes arrives.
        if not isinstance(self.control, DryRunControl):
            self.engine.invalidate_instance_decodes(instance_id)
            self._watchdog_resume_at = now + timedelta(seconds=7.5 if packet.mode == "FT4" else 15)
            # A second trip with a latched flag must not erase the first offset.
            if not self._watchdog_dial or not self._watchdog_dial.confirmed:
                self._watchdog_dial = WatchdogDial(instance_id, packet.mode, session.frequency or packet.dial_frequency)
        if packet.transmitting or packet.tx_enabled:
            halt_result = self._request_halt_tx(packet.header.instance_id, "WSJT-X Runaway TX watchdog")
            # PTT OFF does not acknowledge the AP1 scheduler.
            if halt_result.wsjtx_ok and not isinstance(self.control, DryRunControl):
                self._pending_watchdog_halt = PendingWatchdogHalt(
                    packet.header.instance_id,
                    remote,
                    now + _WATCHDOG_HALT_CONFIRM_TIMEOUT,
                )
                LOGGER.warning(
                    "[WATCHDOG] HaltTx sent; waiting %.1f s for WSJT-X RX confirmation remote=%s",
                    _WATCHDOG_HALT_CONFIRM_TIMEOUT.total_seconds(),
                    remote or "unknown",
                )
            elif not isinstance(self.control, DryRunControl):
                self._disarm_control("halt_tx_failed_wsjtx_watchdog", "AutopilotRuntime._handle_wsjtx_tx_watchdog")
                self._watchdog_halt_failed = True
                self.last_qso_notice = f"SAFETY FAULT - HaltTx failed ({remote})"
                LOGGER.critical(
                    "[WATCHDOG] HaltTx failed after WSJT-X watchdog; retaining active QSO remote=%s",
                    remote or "unknown",
                )
                return
        state = session.state
        if self.engine.abort_qso(
            "WSJT-X Runaway TX watchdog",
            now,
            self.config.stalled_qso_cooldown_seconds,
            preserve_candidates=True,
        ):
            outcome = AttemptOutcome.NO_RESPONSE if state is QsoState.CALLING_STATION else AttemptOutcome.STALLED
            self.note_adaptive_failure(remote, outcome, now)
            self.last_qso_notice = f"QSO abandoned - WSJT-X TX watchdog ({remote})"
            self._log_ready_for_next_qso()

    def _observe_watchdog_dial(self, packet: StatusPacket, now: datetime) -> None:
        """Only report a persistent same-band change. Never infer its cause or retune."""
        check = self._watchdog_dial
        if check is None:
            return
        if (packet.header.instance_id != check.instance or packet.mode != check.mode
                or not getattr(self.control, "armed", False) or self._band_transition_pending()
                or self._swr_recovery is not None):
            self._watchdog_dial = None
            return
        if packet.transmitting or packet.tx_enabled or self._pending_watchdog_halt:
            return
        dial = packet.dial_frequency
        if check.confirmed:
            if dial != check.observed:
                self._watchdog_dial = None
            return
        # A later manual QSY must not be attributed to an earlier watchdog.
        if not self._watchdog_resume_at or now > self._watchdog_resume_at:
            self._watchdog_dial = None
            return
        if dial == check.original:
            check.observed = check.first_seen = None
            return
        if dial != check.observed:
            bands = BandResolver()
            band = bands.resolve(check.original)
            if not band or bands.resolve(dial) != band:
                self._watchdog_dial = None
                return
            check.observed, check.first_seen = dial, now
        elif check.first_seen and now - check.first_seen >= _RX_DIAL_SETTLE:
            check.confirmed = True
            LOGGER.warning("[WATCHDOG] RX dial changed after watchdog: %d -> %d Hz (%+d Hz)",
                           check.original, dial, dial - check.original)

    def _poll_watchdog_halt_confirmation(self, now: datetime, packet: object = None) -> None:
        pending = self._pending_watchdog_halt
        if pending is None:
            return
        if isinstance(packet, StatusPacket) and packet.header.instance_id == pending.instance_id:
            pending.rx_confirmed = not packet.transmitting and not packet.tx_enabled
        if self.ptt_unconfirmed and pending.rx_confirmed and now >= pending.deadline:
            self.ptt_unconfirmed = self._read_stop_ptt() is not False
        if pending.rx_confirmed and not self.ptt_unconfirmed:
            self._pending_watchdog_halt = None
            self._watchdog_halt_failed = False
            LOGGER.warning(
                "[%s] WSJT-X RX confirmed after HaltTx; AutoPilot remains armed remote=%s",
                pending.context,
                pending.remote or "unknown",
            )
            return
        if now < pending.deadline:
            return
        self._pending_watchdog_halt = None
        self._watchdog_resume_at = None
        self.fail_safe_disarm(pending.disarm_reason, pending.source)
        self._watchdog_halt_failed = True
        state = "TX still active" if self.status.transmitting else "RX unconfirmed"
        self.last_qso_notice = f"SAFETY FAULT - {state} after HaltTx ({pending.remote})"
        LOGGER.critical(
            "[%s] RX still unconfirmed after HaltTx timeout; AutoPilot disarmed remote=%s",
            pending.context,
            pending.remote or "unknown",
        )

    def _log_ready_for_next_qso(self) -> None:
        LOGGER.info("[ENGINE] ready for next QSO")
