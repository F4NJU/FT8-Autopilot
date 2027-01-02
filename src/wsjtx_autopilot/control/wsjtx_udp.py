import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Mapping

from wsjtx_autopilot.control.base import DatagramTransport, Endpoint
from wsjtx_autopilot.engine.adaptive import PRIMARY_FT8_DIALS
from wsjtx_autopilot.engine.models import ActionKind, ActionOutcome, IntendedAction, MessageKind, OriginalDecode
from wsjtx_autopilot.engine.parser import parse_ft8_message
from wsjtx_autopilot.wsjtx.models import ClearPacket, HeartbeatPacket, StatusPacket, WsjtxPacket, valid_decode_offsets
from wsjtx_autopilot.wsjtx.protocol import (
    SUPPORTED_SCHEMAS,
    ProtocolError,
    serialize_cq_once,
    serialize_halt_tx,
    serialize_replay,
    serialize_reply,
    serialize_set_dial_frequency,
    serialize_set_tune,
    serialize_set_tx_period,
)

LOGGER = logging.getLogger(__name__)

# Older local companions still support the same single-shot CQ command.
_CQ_VARIANTS = ("AP1-CQ1", "AP1-CQ1-R1", "AP1-CQ1-R2")


@dataclass(slots=True)
class WsjtxSession:
    schema: int
    endpoint: Endpoint
    clear_epoch: int = 0
    ap1_controls_available: bool = False
    cq_available: bool = False
    primary_dial: int | None = None


class WsjtxUdpControl:
    """Armed adapter that initiates WSJT-X QSOs from exact CQ/QRZ Decodes."""

    def __init__(
        self,
        transport: DatagramTransport,
        stale_seconds: float,
        kill_switch_file: Path | None = None,
        local_callsign: str = "",
        direct_reply_patched: bool = False,
        armed: bool = True,
    ) -> None:
        self._transport = transport
        self._stale = timedelta(seconds=stale_seconds)
        self._kill_switch_file = kill_switch_file
        self._local_callsign = local_callsign.upper()
        self._direct_reply_patched = direct_reply_patched
        self._armed = armed
        self.last_disarm_reason = ""
        self.stop_requested = False
        self.profile_pending = False
        self.primary_only = False
        self._actions_used = 0
        self._sessions: dict[str, WsjtxSession] = {}
        self._used_decodes: set[tuple[object, ...]] = set()
        self._used_final_decodes: set[tuple[object, ...]] = set()
        self._disarm_context: Callable[[], Mapping[str, object]] | None = None
        self.poll()

    @property
    def armed(self) -> bool:
        return self._armed

    @property
    def actions_used(self) -> int:
        return self._actions_used

    def accepts_endpoint(self, instance_id: str, endpoint: Endpoint) -> bool:
        session = self._sessions.get(instance_id)
        return session is None or session.endpoint == endpoint

    def forget_sessions(self) -> tuple[str, ...]:
        """Release old UDP endpoints after a confirmed outage, never during a live session."""
        if self.armed:
            raise RuntimeError("Disarm before releasing WSJT-X sessions")
        instances = tuple(self._sessions)
        self._sessions.clear()
        self._used_decodes.clear()
        self._used_final_decodes.clear()
        return instances

    def observe(self, packet: WsjtxPacket, endpoint: Endpoint | None) -> None:
        self.poll()
        if endpoint is None:
            return
        instance_id = packet.header.instance_id
        session = self._sessions.get(instance_id)
        if session is None:
            self._sessions[instance_id] = WsjtxSession(packet.header.schema, endpoint)
            session = self._sessions[instance_id]
        elif session.endpoint != endpoint:
            LOGGER.warning(
                "[CONTROL] ignored packet instance=%s from unexpected endpoint=%s expected=%s",
                instance_id,
                endpoint,
                session.endpoint,
            )
            return
        else:
            session.schema = packet.header.schema
        if isinstance(packet, StatusPacket):
            session.primary_dial = (packet.dial_frequency if packet.mode == "FT8"
                                    and packet.dial_frequency in PRIMARY_FT8_DIALS.values() else None)
        if isinstance(packet, HeartbeatPacket):
            session.ap1_controls_available = "AP1" in packet.revision.upper()
            session.cq_available = (packet.revision.upper().endswith(_CQ_VARIANTS)
                                    and endpoint[0] in ("127.0.0.1", "::1"))
        if isinstance(packet, ClearPacket):
            session.clear_epoch += 1
            # The epoch check already rejects all earlier decodes from this instance.
            self._used_decodes = {key for key in self._used_decodes if key[0] != instance_id}
            self._used_final_decodes = {key for key in self._used_final_decodes if key[0] != instance_id}
            LOGGER.info("[CONTROL] Clear observed instance=%s epoch=%d", instance_id, session.clear_epoch)

    def execute(self, action: IntendedAction, now: datetime) -> ActionOutcome:
        self.poll()
        LOGGER.info(
            "[CONTROL] implementation=%s armed=%s station=%s",
            type(self).__name__,
            self._armed,
            action.station,
        )
        if action.kind in {ActionKind.DIRECT_REPLY, ActionKind.RARE_REPLY}:
            LOGGER.info("[CONTROL] direct Reply requested station=%s", action.station)
        rejection = self._validate(action, now)
        self.last_rejection = rejection
        if rejection is not None:
            LOGGER.warning("[CONTROL] Reply rejected station=%s reason=%s", action.station, rejection)
            LOGGER.warning("[CONTROL] outcome=%s station=%s", ActionOutcome.REJECTED_LOCAL.name, action.station)
            return ActionOutcome.REJECTED_LOCAL

        decode = action.original_decode
        assert decode is not None and decode.source_endpoint is not None
        key = self._decode_key(decode)
        self._used_decodes.add(key)
        LOGGER.info(
            "[CONTROL] target instance=%s schema=%d endpoint=%s:%d",
            decode.instance_id,
            decode.schema,
            decode.source_endpoint[0],
            decode.source_endpoint[1],
        )
        LOGGER.info("[CONTROL] send_reply called station=%s", action.station)
        try:
            modifiers = 0
            LOGGER.info(
                "[CONTROL] Reply payload kind=%s station=%s message=%r time=%s snr=%d dt=%.3f df=%d mode=%s low_confidence=%s modifiers=%d",
                action.kind.name,
                action.station,
                decode.message,
                decode.decode_time.isoformat(),
                decode.snr,
                decode.delta_time,
                decode.delta_frequency,
                decode.mode,
                decode.low_confidence,
                modifiers,
            )
            datagram = serialize_reply(
                decode.schema,
                decode.instance_id,
                decode.decode_time,
                decode.snr,
                decode.delta_time,
                decode.delta_frequency,
                decode.mode,
                decode.message,
                decode.low_confidence,
                modifiers,
            )
            sent = self._transport.sendto(datagram, decode.source_endpoint)
            LOGGER.info(
                "[UDP] command=Reply endpoint=%s:%d bytes=%d expected=%d outcome=%s",
                decode.source_endpoint[0],
                decode.source_endpoint[1],
                sent,
                len(datagram),
                "sent" if sent == len(datagram) else "partial",
            )
            if sent != len(datagram):
                raise OSError(f"partial UDP send ({sent}/{len(datagram)} bytes)")
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[CONTROL] Reply failed station=%s error=%s", action.station, exc)
            LOGGER.error("[CONTROL] outcome=%s station=%s", ActionOutcome.FAILED.name, action.station)
            return ActionOutcome.FAILED

        self._actions_used += 1
        LOGGER.warning(
            "[CONTROL] %s sent station=%s instance=%s schema=%d endpoint=%s",
            "Direct Reply" if action.kind is ActionKind.DIRECT_REPLY else ("Rare Reply" if action.kind is ActionKind.RARE_REPLY else "Reply"),
            action.station,
            decode.instance_id,
            decode.schema,
            decode.source_endpoint,
        )
        LOGGER.info("[CONTROL] total replies sent=%d", self._actions_used)
        LOGGER.info("[CONTROL] outcome=%s station=%s", ActionOutcome.SENT.name, action.station)
        return ActionOutcome.SENT

    def poll(self) -> None:
        if self._armed and self._kill_switch_file is not None and self._kill_switch_file.exists():
            self.stop_requested = True
            self._disarm(f"kill_switch_file:{self._kill_switch_file}", "WsjtxUdpControl.poll")

    def disarm(self, reason: str = "software_kill_switch", *, source: str = "external") -> None:
        self._disarm(reason, source)

    def set_disarm_context(self, provider: Callable[[], Mapping[str, object]]) -> None:
        self._disarm_context = provider

    def _disarm(self, reason: str, source: str) -> None:
        if self._armed:
            self.last_disarm_reason = reason
            self._armed = False
            self.profile_pending = False
            context: Mapping[str, object] = {}
            if self._disarm_context is not None:
                try:
                    context = self._disarm_context()
                except Exception as exc:
                    context = {"context_error": type(exc).__name__}
            fields = " ".join(f"{key}={value}" for key, value in context.items())
            LOGGER.warning(
                "[CONTROL] DISARM reason=%s source=%s armed_previous_state=true%s",
                reason,
                source,
                f" {fields}" if fields else "",
            )

    def arm(self) -> bool:
        LOGGER.info("[CONTROL] arm() called previous=%s", self._armed)
        if self._kill_switch_file is not None and self._kill_switch_file.exists():
            LOGGER.error("[CONTROL] ARM rejected kill switch file exists: %s", self._kill_switch_file)
            self._disarm("kill_switch_file_present", "WsjtxUdpControl.arm")
            return False
        if not self._armed:
            self._actions_used = 0
        self.last_disarm_reason = ""
        self._armed = True
        LOGGER.warning("[CONTROL] ARMED implementation=%s", type(self).__name__)
        return True

    def halt_tx(self, instance_id: str | None, reason: str) -> bool:
        """Send immediate Halt Tx without consuming an initiation action."""
        if instance_id is None and len(self._sessions) == 1:
            instance_id = next(iter(self._sessions))
        session = self._sessions.get(instance_id or "")
        if session is None:
            LOGGER.error("[CONTROL] HaltTx rejected reason=unknown instance id=%s", instance_id or "-")
            return False
        try:
            datagram = serialize_halt_tx(session.schema, instance_id or "", auto_tx_only=False)
            sent = self._transport.sendto(datagram, session.endpoint)
            if sent != len(datagram):
                raise OSError(f"partial UDP send ({sent}/{len(datagram)} bytes)")
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[CONTROL] HaltTx failed reason=%s error=%s", reason, exc)
            return False
        LOGGER.warning(
            "[UDP] command=HaltTx endpoint=%s:%d instance=%s outcome=sent reason=%s",
            session.endpoint[0],
            session.endpoint[1],
            instance_id,
            reason,
        )
        return True

    def request_rx_status(self, instance_id: str) -> None:
        """Request a fresh Status even when HaltTx did not change an idle scheduler."""
        session = self._sessions.get(instance_id)
        if session is not None:
            try:
                self._transport.sendto(serialize_replay(session.schema, instance_id), session.endpoint)
            except (OSError, ProtocolError):
                LOGGER.warning("[CONTROL] RX Status request failed")

    def set_tx_period(self, instance_id: str, tx_first: bool) -> bool:
        session = self._ap1_session(instance_id)
        if session is None:
            return False
        try:
            datagram = serialize_set_tx_period(session.schema, instance_id, tx_first)
            sent = self._transport.sendto(datagram, session.endpoint)
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[CONTROL] SetTxPeriod failed error=%s", exc)
            return False
        if sent != len(datagram):
            LOGGER.error("[CONTROL] SetTxPeriod failed partial send")
            return False
        LOGGER.info("[CONTROL] SetTxPeriod requested=%s", "FIRST" if tx_first else "SECOND")
        return True

    @property
    def manual_allowed(self) -> bool:
        return (not self.armed and not self.profile_pending
                and not (self._kill_switch_file and self._kill_switch_file.exists()))

    def manual_qsy(self, instance_id: str, frequency_hz: int) -> bool:
        """Explicit RX-only command. Never enable the automatic scheduler."""
        session = self._ap1_session(instance_id, require_armed=False)
        if not session or not session.cq_available or not self.manual_allowed or frequency_hz not in PRIMARY_FT8_DIALS.values():
            return False
        return self._send_dial(session, instance_id, frequency_hz)

    def set_dial_frequency(self, instance_id: str, frequency_hz: int) -> bool:
        session = self._ap1_session(instance_id)
        if session is None:
            return False
        return self._send_dial(session, instance_id, frequency_hz)

    def _send_dial(self, session, instance_id, frequency_hz):
        try:
            datagram = serialize_set_dial_frequency(session.schema, instance_id, frequency_hz)
            sent = self._transport.sendto(datagram, session.endpoint)
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[CONTROL] SetDialFrequency failed error=%s", exc)
            return False
        if sent != len(datagram):
            LOGGER.error("[CONTROL] SetDialFrequency failed partial send")
            return False
        LOGGER.info("[CONTROL] SetDialFrequency frequency=%d", frequency_hz)
        return True

    def supports_cq(self, instance_id: str) -> bool:
        session = self._sessions.get(instance_id)
        return bool(session and session.cq_available)

    def send_cq_once(self, instance_id: str, dial: int, audio: int, slot: int, now: datetime) -> bool:
        self.poll()
        session = self._ap1_session(instance_id)
        if (not session or not session.cq_available or session.primary_dial != dial
                or dial not in PRIMARY_FT8_DIALS.values() or not 0 <= now.timestamp() - slot < 0.8):
            return False
        try:
            request = serialize_cq_once(session.schema, instance_id, dial, audio, slot, self._local_callsign)
            if self._transport.sendto(request, session.endpoint) != len(request):
                return False
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[CONTROL] CQ failed error=%s", exc)
            return False
        self._actions_used += 1
        LOGGER.info("[CONTROL] CQ once dial=%s audio=%s slot=%s", dial, audio, slot)
        return True

    def manual_carrier(self, instance_id: str, dial: int, active: bool) -> bool:
        session = self._ap1_session(instance_id, require_armed=False)
        if not session or not session.cq_available:
            return False
        if active and (not self.manual_allowed or session.primary_dial != dial or dial not in PRIMARY_FT8_DIALS.values()):
            return False
        return self._send_tune(session, instance_id, active)

    def set_tune(self, instance_id: str, active: bool) -> bool:
        # Stopping a carrier must still work when the stop file has already disarmed us.
        session = self._ap1_session(instance_id, require_armed=active)
        if session is None:
            return False
        return self._send_tune(session, instance_id, active)

    def _send_tune(self, session, instance_id, active):
        try:
            if active and self.primary_only and session.primary_dial is None:
                return False
            datagram = serialize_set_tune(session.schema, instance_id, active)
            sent = self._transport.sendto(datagram, session.endpoint)
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[CONTROL] SetTune failed error=%s", exc)
            return False
        if sent != len(datagram):
            LOGGER.error("[CONTROL] SetTune failed partial send")
            return False
        LOGGER.info("[CONTROL] SetTune active=%s", active)
        return True

    def set_tx_audio_attenuation(self, instance_id: str, attenuation: int) -> bool:
        session = self._ap1_session(instance_id)
        if session is None:
            return False
        try:
            from wsjtx_autopilot.wsjtx.protocol import serialize_set_tx_audio_attenuation
            datagram = serialize_set_tx_audio_attenuation(session.schema, instance_id, attenuation)
            sent = self._transport.sendto(datagram, session.endpoint)
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[WSJTX] SetTxAudioAttenuation failed error=%s", exc)
            return False
        if sent != len(datagram):
            LOGGER.error("[WSJTX] SetTxAudioAttenuation failed partial send")
            return False
        LOGGER.info("[WSJTX] SetTxAudioAttenuation sent value=%d", attenuation)
        return True

    def query_tx_audio_attenuation(self, instance_id: str) -> bool:
        # This is a read-only state request and must work before ARM CONTROL.
        session = self._ap1_session(instance_id, require_armed=False)
        if session is None:
            return False
        try:
            from wsjtx_autopilot.wsjtx.protocol import serialize_query_tx_audio_attenuation
            datagram = serialize_query_tx_audio_attenuation(session.schema, instance_id)
            LOGGER.info("[WSJTX] Sending attenuation query id=%s schema=%d", instance_id, session.schema)
            return self._transport.sendto(datagram, session.endpoint) == len(datagram)
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[WSJTX] QueryTxAudioAttenuation failed error=%s", exc)
            return False

    def _ap1_session(self, instance_id: str, *, require_armed: bool = True) -> WsjtxSession | None:
        session = self._sessions.get(instance_id)
        if session is None or not session.ap1_controls_available or (require_armed and (not self._armed or self.profile_pending)):
            LOGGER.warning("[CONTROL] AP1 command rejected instance=%s", instance_id)
            return None
        return session

    def retry_final(self, decode: OriginalDecode, reason: str) -> bool:
        """Retry a terminal response from its exact Decode without consuming an action."""
        self.poll()
        session = self._sessions.get(decode.instance_id)
        if self.primary_only and (session is None or session.primary_dial is None):
            return False
        direct_reply_available = bool(
            self._direct_reply_patched or (session is not None and session.ap1_controls_available)
        )
        if not self._armed or self.profile_pending or not direct_reply_available:
            LOGGER.warning(
                "[FINALIZE] retry rejected armed=%s ap1_available=%s",
                self._armed,
                bool(session is not None and session.ap1_controls_available),
            )
            return False
        if not decode.is_new or decode.low_confidence or decode.off_air or decode.source_endpoint is None:
            LOGGER.warning("[FINALIZE] retry rejected unsafe Decode")
            return False
        parsed = parse_ft8_message(decode.message)
        if (
            parsed is None
            or parsed.kind not in {MessageKind.RRR, MessageKind.RR73}
            or not parsed.is_addressed_to(self._local_callsign)
        ):
            LOGGER.warning("[FINALIZE] retry rejected non-terminal Decode message=%s", decode.message)
            return False
        key = self._decode_key(decode)
        if (
            session is None
            or session.schema != decode.schema
            or session.endpoint != decode.source_endpoint
            or session.clear_epoch != decode.clear_epoch
            or key in self._used_final_decodes
        ):
            LOGGER.warning("[FINALIZE] retry rejected session mismatch or reused Decode")
            return False
        try:
            datagram = serialize_reply(
                decode.schema,
                decode.instance_id,
                decode.decode_time,
                decode.snr,
                decode.delta_time,
                decode.delta_frequency,
                decode.mode,
                decode.message,
                decode.low_confidence,
                0,
            )
            sent = self._transport.sendto(datagram, decode.source_endpoint)
            if sent != len(datagram):
                raise OSError(f"partial UDP send ({sent}/{len(datagram)} bytes)")
        except (OSError, ProtocolError) as exc:
            LOGGER.error("[FINALIZE] retry failed remote=%s error=%s", parsed.sender, exc)
            return False
        self._used_final_decodes.add(key)
        LOGGER.warning("[FINALIZE] terminal Reply sent remote=%s reason=%s", parsed.sender, reason)
        return True

    def _validate(self, action: IntendedAction, now: datetime) -> str | None:
        if not self._armed:
            return "control is disarmed"
        if self.profile_pending:
            return "waiting for TX profile confirmation"
        if action.kind not in {ActionKind.CQ_REPLY, ActionKind.DIRECT_REPLY, ActionKind.RARE_REPLY} or action.original_decode is None:
            return "missing exact source Decode"
        decode = action.original_decode
        if not decode.is_new:
            return "Decode New=false"
        if decode.low_confidence:
            return "low-confidence Decode"
        if decode.off_air:
            return "off-air Decode"
        if not valid_decode_offsets(decode.mode, decode.delta_time, decode.delta_frequency):
            return "invalid Decode DT or DF"
        if action.observed_at is None or now - action.observed_at > self._stale:
            return "stale Decode"
        if decode.source_endpoint is None:
            return "missing source endpoint"
        parsed = parse_ft8_message(decode.message)
        if parsed is None:
            return "ambiguous source Decode"
        session = self._sessions.get(decode.instance_id)
        if self.primary_only and (session is None or session.primary_dial is None):
            return "CQ requires primary FT8 dial"
        if action.kind is ActionKind.CQ_REPLY:
            if parsed.kind not in {MessageKind.CQ, MessageKind.QRZ}:
                return "CQ Reply is restricted to CQ/QRZ Decodes"
        else:
            if not (
                self._direct_reply_patched
                or (session is not None and session.ap1_controls_available)
            ):
                return "connected WSJT-X does not advertise AP1 Direct Reply support"
            if action.kind is ActionKind.DIRECT_REPLY and (
                parsed.kind in {MessageKind.CQ, MessageKind.QRZ} or not parsed.is_addressed_to(self._local_callsign)
            ):
                return "Direct Reply requires a Decode addressed to the local callsign"
        if parsed.sender != action.station:
            return "selected station does not match source Decode"
        if decode.schema not in SUPPORTED_SCHEMAS:
            return "unsupported schema"
        if session is None:
            return "unknown WSJT-X instance"
        if session.schema != decode.schema:
            return "session schema mismatch"
        if session.endpoint != decode.source_endpoint:
            return "session endpoint mismatch"
        if session.clear_epoch != decode.clear_epoch:
            return "Decode invalidated by Clear"
        if self._decode_key(decode) in self._used_decodes:
            return "Decode already actioned"
        return None

    @staticmethod
    def _decode_key(decode: OriginalDecode) -> tuple[object, ...]:
        return (
            decode.instance_id,
            decode.schema,
            decode.decode_time,
            decode.snr,
            decode.delta_time,
            decode.delta_frequency,
            decode.mode,
            decode.message,
            decode.source_endpoint,
            decode.clear_epoch,
        )
