"""Adaptive strategy and FTX1 status rendering."""

from __future__ import annotations

import re
from math import isfinite

from .ap1_version import EXPECTED_REVISION, EXPECTED_VARIANT

_LOW_TX_PROGRESS_MESSAGES = {
    "Puissance basse · observation 1/3 · {}",
    "Puissance basse · observation 2/3 · {}",
    "Départ protégé · nouvelle mesure attendue · {}",
}


def _paused_audio_text(t, paused) -> str:
    match paused:
        case "dial", att, original_hz:
            return t("ATT {} provisoire · Réapprentissage suspendu · Fréquence attendue {} MHz", att, f"{original_hz / 1e6:.6f}")
        case "waiting", att, _:
            return t("ATT {} provisoire · Vérification RX/AP1 en attente", att)
        case "unverified", att, _:
            return t("ATT {} provisoire · Reprise non confirmée · Hausse bloquée · Vérifier AP1", att)
        case "disarmed", att, _:
            return t("Dernière ATT {} provisoire · Désarmé", att)
    return ""


class AdaptivePanelMixin:
    def _show_ap1_revision(self, revision: str | None) -> None:
        t = self.language
        if revision is None:
            label = t("AP1 non détecté")
            tip = t("En attente de la révision de WSJT-X.")
            style = "adaptiveUnavailable"
        elif revision == EXPECTED_REVISION:
            label = EXPECTED_VARIANT
            tip = t("Révision WSJT-X connectée : {}", revision)
            style = "adaptiveAvailable"
        else:
            # The revision comes from UDP. Keep the label short and the tooltip plain.
            actual = re.sub(r"[^a-zA-Z0-9._+ -]", "?", revision[:80]).strip()
            variant = re.fullmatch(r"(?:[0-9]+-)?(AP1(?:-[A-Z0-9]+)*)", actual)
            if variant and len(variant[1]) <= 18:
                label = variant[1]
            else:
                label = t("Version inconnue" if not actual else "Vérifier AP1")
            label = "!  " + label
            tip = t("Révision reçue : {}. Révision attendue : {}.", actual or t("inconnue"), EXPECTED_REVISION)
            tip += "\n" + t("Terminez le QSO, désarmez AutoPilot et relancez le WSJT-X fourni avec l’application.")
            style = "ap1Warning"
        self._bundle_caption()
        self.use_bundle.setVisible(style == "ap1Warning" or self._ap1_launch_problem)
        self.use_bundle.setEnabled(self._can_choose_bundle())
        self.use_bundle.setToolTip(tip)
        self.ap1_status.setText(label)
        self.ap1_status.setToolTip(tip)
        self.ap1_status.setAccessibleDescription(tip)
        if self.ap1_status.objectName() != style:
            self.ap1_status.setObjectName(style)
            self.ap1_status.setMargin(4 if style == "ap1Warning" else 0)
            self.ap1_status.style().unpolish(self.ap1_status)
            self.ap1_status.style().polish(self.ap1_status)
        self.ap1_status.setMinimumWidth(self.ap1_status.sizeHint().width())

    def _bundle_caption(self):
        full = self.language("Utiliser la version intégrée")
        self.use_bundle.setText(full if self.width() >= 980 else self.language("AP1 intégré"))
        self.use_bundle.setAccessibleName(full)

    def _mobile_measuring(self):
        result = (getattr(self, "_last_adaptive", None) or {}).get("mobile_radio") or {}
        return result.get("action") == "swrTest" and bool(result.get("busy"))

    def _show_adaptive(self, snapshot: dict[str, object]) -> None:
        measuring = self._mobile_measuring()
        self._last_adaptive = snapshot
        if measuring != self._mobile_measuring():
            self._show_armed(self._armed)
        self._show_session_actions(snapshot.get("session_priority", ""), snapshot.get("stop_after_qso", False))
        t = self.language
        self._ap1_available = bool(snapshot["ap1_available"])
        revision = snapshot.get("wsjtx_revision")
        self._show_ap1_revision(revision if isinstance(revision, str) else None)
        labels = {
            "NORMAL": "Normale",
            "PARITY_CHANGE_PENDING": "Période TX en attente",
            "PARITY_TRIAL": "Essai de période TX",
            "BAND_HOP_PENDING": "Bascule en attente",
            "BAND_CHANGING": "Changement de bande",
            "BAND_TRIAL": "Essai de bande",
        }
        state = str(snapshot["state"])
        changing_to = snapshot.get("band_changing_to")
        current_band = snapshot.get("current_band") or "—"
        adaptive_text = labels.get(state, state)
        if state == "BAND_CHANGING" and changing_to:
            adaptive_text = f"{current_band} → {changing_to}"
        self.adaptive_status.setText(t("Stratégie normale" if state == "NORMAL" else adaptive_text))
        requested = snapshot.get("requested_tx_period")
        current = snapshot.get("current_tx_first")
        period = requested if requested is not None else current
        if period is None:
            self.tx_period_status.setText(t("Période TX  —"))
        else:
            text = "1re" if period else "2e"
            self.tx_period_status.setText(t("Période TX  ·  {}", t(text)) + (" (Auto)" if requested is not None else ""))
        self.band_status.setText(str(current_band))
        self.next_band_status.setText(t("Bande suivante  ·  {}", snapshot.get("next_band") or "—"))
        opportunities = snapshot.get("opportunities")
        if isinstance(opportunities, dict):
            available_calls = tuple(opportunities.get("available") or ())
            viable_count = int(opportunities.get("viable_count", len(available_calls)))
            elapsed = max(0, int(float(opportunities.get("quiet_elapsed_seconds") or 0)))
            threshold = max(1, int(float(opportunities.get("quiet_threshold_seconds") or 180)))
            remaining = max(0, int(float(opportunities.get("quiet_remaining_seconds") or 0)))

            def clock(seconds: int) -> str:
                minutes, seconds = divmod(seconds, 60)
                return f"{minutes:02d}:{seconds:02d}"

            if bool(opportunities.get("exhausted")):
                switch_text = "BANDE ÉPUISÉE"
            elif remaining <= 0:
                switch_text = "EN ATTENTE"
            else:
                switch_text = clock(remaining)
            self.opportunity_status.setText(t(
                "Viables  {}     ·     Sans nouvelle station  {} / {}     ·     Bascule  {}",
                viable_count, clock(elapsed), clock(threshold), t(switch_text),
            ))
        if rotation := snapshot.get("rotation"):
            message = t(*rotation)
            frequency = snapshot.get("next_frequency_hz")
            tip = f"{frequency / 1e6:.6f} MHz" if frequency else message
            if sample := snapshot.get("listening_sample"):
                tip += "\n" + t("Même heure UTC sur 30 jours · {} min · {} stations/min", *sample)
            self.next_band_status.setToolTip(tip)
            if frequency and snapshot.get("next_band") == current_band:
                self.next_band_status.setText(f"→ {frequency / 1e6:.3f} MHz")
            if isinstance(opportunities, dict):
                if rotation[0] == "Selon l’activité":
                    self.opportunity_status.setToolTip(message)
                else:
                    self.opportunity_status.setToolTip(self.opportunity_status.text())
                    detail = t("Stations viables · {}", viable_count)
                    if rotation[0] == "Durée restante max. · {}":
                        detail += "     ·     " + t("Sans nouvelle station · {}", t(switch_text))
                    self.opportunity_status.setText(detail + "     ·     " + message)
        antenna = snapshot.get("antenna_safety")
        if isinstance(antenna, dict):
            level = str(antenna.get("level") or "ok")
            labels = {
                "ok": "SWR OK",
                "warning": "SWR corrigé",
                "fault": "ARRÊT SWR",
            }
            excluded = tuple(antenna.get("excluded_bands") or ())
            if antenna.get("recovering"):
                labels["warning"] = "Repli en cours" if antenna.get("phase") == "changing_band" else "Accord en cours"
            elif excluded:
                labels["warning"] = "Exclusion ROS"
            self._antenna_reset_available = level != "ok" or bool(excluded)
            self._update_swr_reset_button()
            exclusion = f"Bande{'s' if len(excluded) > 1 else ''} exclue{'s' if len(excluded) > 1 else ''}"
            self.excluded_bands.setText(f"{t(exclusion)} · {', '.join(excluded)}" if excluded else "")
            self.excluded_bands.setVisible(bool(excluded))
            radio = snapshot.get("ftx1")
            if level == "ok" and (
                not isinstance(radio, dict) or not radio.get("connected")
                or radio.get("swr_protection") not in {"numeric", "alarm"}
            ):
                labels["ok"] = "SWR —"
            self.antenna_indicator.setText(t(labels.get(level, "SWR —")))
            if self.antenna_indicator.property("level") != level:
                self.antenna_indicator.setProperty("level", level)
                self.antenna_indicator.style().unpolish(self.antenna_indicator)
                self.antenna_indicator.style().polish(self.antenna_indicator)
        warnings = []
        if shift := snapshot.get("watchdog_rx_change"):
            before, after = shift
            warnings.append(t("RX après watchdog · {} → {} MHz ({} Hz)",
                              f"{before / 1e6:.6f}", f"{after / 1e6:.6f}", f"{after - before:+d}"))
        ftx1 = snapshot.get("ftx1")
        if isinstance(ftx1, dict):
            radio_model = str(ftx1.get("radio_model") or "Radio")
            saved_att = ftx1.get("saved_tx_audio_attenuation")
            po = ftx1.get("power_watts")
            requested_po = ftx1.get("requested_power_watts")
            att = ftx1.get("current_tx_audio_attenuation")
            fields = [
                f"{radio_model} {t('en ligne' if ftx1.get('connected') else 'hors ligne')}",
                f"ATT {att if att is not None else '—'}",
            ]
            if po is not None:
                target = f"/{float(requested_po):.0f}" if requested_po is not None else ""
                fields.append(f"PO {float(po):.1f}{target} W")
            if ftx1.get("alc") is not None:
                fields.append(f"ALC {float(ftx1['alc']):.2f}")
            if ftx1.get("swr") is not None:
                fields.append(f"SWR {float(ftx1['swr']):.1f}")
            protection_labels = {
                "numeric": "SWR mesuré",
                "alarm": "alarme SWR",
                "unavailable": "protection SWR indisponible",
                "uncertain": "protection SWR incertaine",
            }
            protection_text = protection_labels.get(str(ftx1.get("swr_protection") or "uncertain"), "protection SWR incertaine")
            fields.extend((t(protection_text), t("ATT mémorisée {}", saved_att) if saved_att is not None else t("Sans profil")))
            if ftx1.get("ptt_unconfirmed"):
                warnings.append(t("PTT non confirmé · Vérifier le retour en réception sur le poste"))
            if ftx1.get("learning_failed"):
                warnings.append(t("Apprentissage ALC arrêté · vérifier le poste et AP1"))
            elif ftx1.get("learning_band"):
                label = ("Apprentissage ALC · {} · confirmation AP1" if ftx1.get("arm_pending")
                         else "Apprentissage ALC · {} · profil provisoire")
                warnings.append(t(label, ftx1["learning_band"]))
            elif ftx1.get("arm_pending") and changing_to:
                warnings.append(t("Armement en attente · Confirmation du QSY sur {}", changing_to))
            elif ftx1.get("arm_pending"):
                warnings.append(t("Armement en attente · Confirmation du profil par AP1"))
            elif ftx1.get("arm_failed"):
                warnings.append(t("Désarmé · Profil TX non confirmé. Vérifier AP1 et le niveau audio."))
            if ftx1.get("learning_excluded"):
                warnings.append(t("ALC · bandes écartées · {}", ", ".join(ftx1["learning_excluded"])))
            if ftx1.get("protective_start") is not None:
                fields.append(t("Départ protégé · ATT {}", ftx1["protective_start"]))
            relearning = ftx1.get("relearning")
            low = ftx1.get("low_progress") if relearning is not None else 0
            paused = _paused_audio_text(t, ftx1.get("paused_audio"))
            if paused:
                warnings.append(paused)
            elif low:
                warnings.append(t("ALC · {} · Puissance basse {}/{}", current_band, low, ftx1.get("low_required", 3)))
            elif progress := ftx1.get("protective_progress"):
                warnings.append(t("ALC · {} · Départ protégé {}/3", current_band, progress))
            elif relearning:
                warnings.append(t("Profil ALC · {} · TX dans la cible {}/3", current_band, relearning))
            elif relearning == 0:
                minimum = ftx1.get("alc_target_min_watts")
                if minimum is not None and isfinite(minimum) and minimum > 0:
                    watts = f"{minimum:.2f}".rstrip("0").rstrip(".")
                    warnings.append(t("Profil ALC · {} · Minimum visé {} W", current_band, watts))
                else:
                    warnings.append(t("Profil ALC · {} · En attente de mesures", current_band))
            elif ftx1.get("increase_blocked"):
                warnings.append(t("Hausse audio bloquée · Vérifier le profil ALC de {}", current_band))
            elif ftx1.get("profile_warning") and (att is None or att != ftx1.get("protective_start")):
                warnings.append(t("Écart d’ATT · Vérifier le profil ALC de {}", current_band))
            if (tx := ftx1.get("tx_diagnosis")) is not None:
                # The observation is already counted, or its series was reset on pause.
                redundant = (low or paused) and not tx.warning and tx.message in _LOW_TX_PROGRESS_MESSAGES
                summary = t("Dernier TX") + " · " + (tx.details if redundant else t(tx.message, tx.details))
                if tx.warning:
                    warnings.append(summary)
                else:
                    fields.append(summary)
            elif ftx1.get("zero_watts"):
                warnings.append(t("Dernier TX · 0 W mesuré sur toute la séquence"))
            self.ftx1_status.setText("  ·  ".join(fields))
            self.ftx1_status.setVisible(True)
            self.profiles_button.setVisible(True)
        else:
            self.ftx1_status.hide()
            self.profiles_button.hide()
        self.radio_warning.setText("   ·   ".join(warnings))
        self.radio_warning.setVisible(bool(warnings))
