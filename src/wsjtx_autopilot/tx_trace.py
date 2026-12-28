"""Passive evidence for the last automatic command. Never polls or controls the radio."""
from dataclasses import dataclass
from datetime import datetime

from .engine.models import ActionOutcome
from .engine.parser import tx_tokens


@dataclass
class TxTrace:
    at: datetime
    station: str
    instance: str
    dial: int | None
    outcome: ActionOutcome
    refusal: str = ""
    enabled: bool = False
    transmitting: bool = False
    finished: bool = False
    ptt: str = "—"

    def observe(self, packet, now):
        if (self.outcome != ActionOutcome.SENT or self.finished or packet.header.instance_id != self.instance
                or packet.dial_frequency != self.dial or not 0 <= (now - self.at).total_seconds() <= 45):
            return
        if self.transmitting and not packet.transmitting:
            self.finished = True
            return
        fields = tx_tokens(packet.tx_message)
        if self.station == "CQ":
            if fields and fields[0] != "CQ":
                return
        elif (packet.dx_call.upper() != self.station or (fields and self.station not in fields)):
            return
        self.enabled = self.enabled or bool(packet.tx_enabled)
        self.transmitting = self.transmitting or bool(packet.transmitting)

    def snapshot(self, now):
        if self.outcome == ActionOutcome.REJECTED_LOCAL:
            step = "Commande refusée"
        elif self.outcome == ActionOutcome.FAILED:
            step = "Échec de la commande"
        elif self.outcome == ActionOutcome.PROPOSED_ONLY:
            step = "Simulation"
        elif self.transmitting:
            step = "TX puis RX signalés" if self.finished else "TX signalé par WSJT-X"
        elif now and (now - self.at).total_seconds() > 31:
            step = "TX non observé après 31 s"
        else:
            step = "En attente du TX"
        return (self.at.strftime("%H:%M:%S"), self.station, step, self.refusal, self.enabled, self.ptt)


def waiting_reason(runtime):
    if not getattr(runtime.control, "armed", False):
        return "Désarmé"
    if runtime.ptt_unconfirmed:
        return "Retour en réception non confirmé"
    if runtime._swr_recovery is not None:
        return "Protection ROS"
    if runtime._band_transition_pending() or runtime._band_resume_band:
        return "Changement de bande"
    if runtime._waiting_window:
        return "Bande indisponible"
    if getattr(runtime.control, "profile_pending", False) or runtime.pending_tx_audio_attenuation is not None:
        return "En attente du profil TX"
    if runtime._pending_watchdog_halt is not None:
        return "Arrêt TX demandé"
    if runtime.finalization.active:
        return "Fin de QSO"
    if runtime._qso_in_progress():
        return "QSO en cours"
    if not runtime.status.dial_frequency:
        return "En attente de la fréquence WSJT-X"
    if runtime.cq.pending_slot:
        return "CQ envoyé à AP1"
    if runtime.engine.collecting:
        return "Collecte des décodages"
    if runtime.config.cq_mode == "cq":
        return "Écoute CQ"
    if not runtime.last_live_decode:
        return "Aucun décodage sur cette fréquence"
    if runtime._last_runtime_at and (runtime._last_runtime_at - runtime.last_live_decode).total_seconds() >= 60:
        return "Aucun décodage depuis une minute"
    return "Aucun appel admissible"
