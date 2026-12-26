"""FT8 operating mode and live CQ status for the main window."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .instruments import symbol

MODES = {
    "cq": ("CQ et appels directs", "station", "Un CQ toutes les 30 s au maximum. Seuls les appels directs reçoivent une réponse."),
    "mix": ("MIX", "bands", "Répondre aux CQ locaux admissibles. Si aucun ne convient, appeler CQ."),
    "alternate": ("Alterner CQ et réponses", "bands", "Un cycle pour appeler CQ, le suivant pour répondre aux autres stations."),
}


class CqPanel(QWidget):
    applied = Signal(str, bool)

    def __init__(self, settings, language):
        super().__init__()
        self.lang = language
        self.locked = False
        self.last_mode = "cq"
        self.group = QButtonGroup(self)
        self.modes = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        controls = QFrame()
        controls.setObjectName("panel")
        layout = QVBoxLayout(controls)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(6)
        heading = QHBoxLayout()
        self.automatic = QCheckBox("Activer le CQ automatique")
        self.automatic.setObjectName("cqAutomatic")
        heading.addWidget(self.automatic)
        self.note = QLabel()
        self.note.setObjectName("infoText")
        heading.addStretch()
        heading.addWidget(self.note)
        layout.addLayout(heading)
        choices = QHBoxLayout()
        choices.setSpacing(8)
        for key, (caption, icon, _) in MODES.items():
            button = QPushButton(symbol(icon), caption)
            button.setObjectName("cqChoice")
            button.setCheckable(True)
            self.group.addButton(button)
            self.modes[key] = button
            choices.addWidget(button, 1)
        layout.addLayout(choices)
        self.description = QLabel()
        self.description.setObjectName("cqHint")
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        row = QHBoxLayout()
        self.free_audio = QCheckBox("Chercher une fréquence audio libre pour le CQ")
        self.free_audio.setObjectName("cqAudio")
        self.free_audio.setToolTip("TX DF fixe · 150 Hz de marge. Recherche automatique · 90 Hz minimum.")
        row.addWidget(self.free_audio)
        row.addStretch()
        self.cancel = QPushButton("Annuler")
        self.apply = QPushButton("Appliquer")
        self.apply.setObjectName("cqApply")
        row.addWidget(self.cancel)
        row.addWidget(self.apply)
        layout.addLayout(row)
        root.addWidget(controls, 3)

        live = QFrame()
        live.setObjectName("panel")
        strip = QHBoxLayout(live)
        strip.setContentsMargins(16, 8, 16, 8)
        self.values = []
        for title, weight in (("État du CQ", 4), ("Dernier TX DF", 2), ("Série", 2), ("Prochaine parité", 2)):
            column = QVBoxLayout()
            column.setSpacing(3)
            label = QLabel(title)
            label.setObjectName("panelTitle")
            value = QLabel("—")
            value.setObjectName("cqStatus" if not self.values else "metric")
            column.addWidget(label)
            column.addWidget(value)
            strip.addLayout(column, weight)
            self.values.append(value)
        root.addWidget(live, 1)
        self.diagnostic = QLabel()
        self.diagnostic.setObjectName("cqHint")
        self.diagnostic.setWordWrap(True)
        root.addWidget(self.diagnostic)
        self.automatic.toggled.connect(self._toggle_automatic)
        self.group.buttonClicked.connect(self.refresh)
        self.free_audio.toggled.connect(self.refresh)
        self.cancel.clicked.connect(self.revert)
        self.apply.clicked.connect(self._apply)
        self.load(settings)
        self.show_session({})

    def load(self, settings):
        self.saved = (settings.cq_mode, settings.cq_free_audio)
        self.revert()

    def revert(self):
        mode, free = self.saved
        if mode in self.modes:
            self.last_mode = mode
            self.modes[mode].setChecked(True)
        self.automatic.setChecked(mode in self.modes)
        self.free_audio.setChecked(free)
        self.refresh()

    def _toggle_automatic(self, enabled):
        if enabled:
            self.modes[self.last_mode].setChecked(True)
        else:
            self.last_mode = next(key for key, button in self.modes.items() if button.isChecked())
            self.group.setExclusive(False)
            self.modes[self.last_mode].setChecked(False)
            self.group.setExclusive(True)
        self.refresh()

    @property
    def selection(self):
        if not self.automatic.isChecked():
            return "off", self.free_audio.isChecked()
        mode = next(key for key, button in self.modes.items() if button.isChecked())
        return mode, self.free_audio.isChecked()

    @property
    def dirty(self):
        return self.selection != self.saved

    def _apply(self):
        if not self.locked and self.dirty:
            self.applied.emit(*self.selection)

    def set_locked(self, locked):
        if self.locked != locked:
            self.locked = locked
            self.refresh()

    def refresh(self):
        mode, _ = self.selection
        self.automatic.setEnabled(not self.locked)
        for button in self.modes.values():
            button.setEnabled(not self.locked and mode != "off")
        self.free_audio.setEnabled(not self.locked and mode != "off")
        self.apply.setEnabled(not self.locked and self.dirty)
        self.cancel.setEnabled(not self.locked and self.dirty)
        description = MODES[mode][2] if mode != "off" else "Les réponses aux stations décodées restent disponibles."
        self.description.setText(self.lang(description))
        if self.locked:
            note = "Désarmez pour modifier le mode."
        elif self.dirty:
            note = "Appliquer redémarre AutoPilot désarmé."
        else:
            note = "Fréquences principales FT8 uniquement · AP1-CQ1" if mode != "off" else "CQ automatique désactivé"
        self.note.setText(self.lang(note))

    def show_session(self, snapshot):
        state, tone, series, parity = self.values
        stats = snapshot.get("cq_stats")
        self.diagnostic.setVisible(bool(stats))
        if stats:
            outcomes = stats["outcomes"]
            gaps = stats["gaps"]
            delay = stats["decode_ms"]
            latest = self.lang(outcomes[-1]) if outcomes else "—"
            self.diagnostic.setText(self.lang(
                "CQ confirmés sur 5 min · {}    Dernier créneau · {}\nPlages libres · {}    Fin du décodage · {}",
                outcomes.count("TX confirmé"), latest, len(gaps), f"{delay:+d} ms" if delay is not None else "—"))
            details = [self.lang("Plages estimées d’après les décodages locaux (Hz)")]
            details.extend(f"{low}–{high}" for low, high in gaps)
            if stats.get("margin") is not None:
                details.append(self.lang("Meilleure marge · {} Hz", stats["margin"]))
            details.extend(f"{self.lang(key)} × {outcomes.count(key)}" for key in dict.fromkeys(outcomes))
            self.diagnostic.setToolTip("\n".join(details))
        if not snapshot.get("cq"):
            state.setText(self.lang("Désactivé" if self.saved[0] == "off" else "Désarmé"))
            for value in (tone, series, parity):
                value.setText("—")
            return
        notice, audio = snapshot["cq"]
        attempts, odd = snapshot.get("cq_series", (0, False))
        state.setText(self.lang(notice, audio))
        tone.setText(f"{audio} Hz" if audio else "—")
        series.setText(f"{attempts} / 3")
        parity.setText(self.lang("Impaire" if odd else "Paire"))
