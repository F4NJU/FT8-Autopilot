"""Bounded, passive TX evidence. No free text, callsigns or radio operations."""
from __future__ import annotations

import json
import logging
from collections import deque

from .engine.models import ActionOutcome

LOGGER = logging.getLogger(__name__)
MARKER = "[TX-CAPTURE] "
CAUSES = {"rejected", "send_failed", "no_tx", "cq_unconfirmed", "interrupted", "disconnected"}
EVENTS = {"selected", "busy", "filtered", "duplicate", "weak", "reply", "cq", "rejected", "send_failed",
          "enabled", "tx", "armed", "disarmed", "ptt_unknown", "ptt_on", "ptt_off",
          "tx_enabled", "tx_disabled", "wsjtx_tx", "wsjtx_rx", "ap1", "no_ap1", "profile_pending", "profile_ready",
          "swr_fault", "swr_clear", "dx", "mix", "alternate", "replies", "cq_mode", "direct", "rare"}


def validated_incident(raw):
    """Treat the contents of log files as untrusted input to the anonymous ZIP."""
    try:
        if len(raw) > 1600:
            return None
        payload = json.loads(raw)
        if not isinstance(payload, list):
            return None
        cause, history = payload
        if cause not in CAUSES or not isinstance(history, list) or not 1 <= len(history) <= 32:
            return None
        events = []
        for entry in history:
            if not isinstance(entry, list):
                return None
            offset, event = entry
            if type(offset) is not int or not -90 <= offset <= 0 or event not in EVENTS:
                return None
            events.append([offset, event])
        return {"cause": cause, "seconds_before_failure": events}
    except (ValueError, TypeError, RecursionError):
        return None


class TxRecorder:
    def __init__(self):
        self.events = deque(maxlen=192)
        self.incidents = deque(maxlen=5)
        self.state = ()
        self.pending = None
        self.kind = ""

    def note(self, now, event):
        if now and event in EVENTS:
            if self.events and self.events[-1][1] == event and 0 <= (now - self.events[-1][0]).total_seconds() < 1:
                return
            self.events.append((now, event))

    def snapshot(self):
        # Immutable copy for export outside the radio worker.
        return tuple(self.events)

    def decision(self, now, reason):
        reason = reason.lower()
        code = ("busy" if reason.startswith("working ") else "duplicate" if reason.startswith("worked ")
                else "weak" if reason.startswith("snr below") else "filtered")
        self.note(now, code)

    def start(self, trace, kind):
        self.finish(trace.at, "interrupted")
        self.note(trace.at, kind)
        if trace.outcome is ActionOutcome.PROPOSED_ONLY:
            return
        self.pending = trace
        self.kind = kind
        self.last_ptt = ""
        if trace.outcome is not ActionOutcome.SENT:
            cause = "rejected" if trace.outcome is ActionOutcome.REJECTED_LOCAL else "send_failed"
            self.note(trace.at, cause)
            self.finish(trace.at, cause)

    def sample(self, runtime, now):
        status = runtime.status
        mode = {"cq": "cq_mode", "mix": "mix", "alternate": "alternate"}.get(runtime.config.cq_mode, "replies")
        state = ("armed" if getattr(runtime.control, "armed", False) else "disarmed",
                 "dx" if runtime.engine.dx.running or runtime._hunt_active else mode,
                 "ap1" if runtime.ap1_controls_available else "no_ap1",
                 "tx_enabled" if status.tx_enabled else "tx_disabled",
                 "wsjtx_tx" if status.transmitting else "wsjtx_rx",
                 "profile_pending" if getattr(runtime.control, "profile_pending", False) else "profile_ready",
                 "swr_fault" if runtime.antenna_safety_level == "fault" else "swr_clear",
                 "ptt_unknown" if runtime.ptt_unconfirmed else "")
        for i, current in enumerate(state):
            if not self.state or self.state[i] != current:
                self.note(now, current)
        self.state = state
        trace = self.pending
        if trace:
            if trace.ptt in ("ON", "OFF") and self.last_ptt != trace.ptt:
                self.note(now, "ptt_" + trace.ptt.lower())
                self.last_ptt = trace.ptt
            if trace.transmitting:
                self.note(now, "tx")
                self.pending = None
            elif (now - trace.at).total_seconds() > 31:
                self.finish(now, "no_tx")

    def finish(self, now, cause):
        trace, self.pending = self.pending, None
        if not trace or trace.transmitting:
            return
        now = now or trace.at
        if trace.enabled:
            self.note(now, "enabled")
        timeline = [(int((at - now).total_seconds()), code) for at, code in self.events
                    if 0 <= (now - at).total_seconds() <= 90]
        # Include the observed state even if it has been unchanged for minutes.
        timeline = (timeline + [(0, code) for code in self.state if code])[-32:]
        age = (now - trace.at).total_seconds()
        if 0 <= age <= 90 and (int(-age), self.kind) not in timeline:
            timeline = [(int(-age), self.kind), *timeline[-31:]]
        if not timeline:
            return
        raw = json.dumps([cause, timeline], separators=(",", ":"))
        self.incidents.append(raw)
        LOGGER.warning("%s%s", MARKER, raw)
