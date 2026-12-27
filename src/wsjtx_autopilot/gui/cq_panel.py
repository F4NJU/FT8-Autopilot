"""FT8 operating mode and live CQ status for the main window."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .instruments import symbol
from .settings_tabs import _choice, _number
from .station_tools import ToolDialog

MODES = {
    "cq": ("CQ et appels directs", "station", "Un CQ toutes les 30 s au maximum. Seuls les appels directs reçoivent une réponse."),
    "mix": ("MIX", "bands", "Répondre aux CQ locaux admissibles. Si aucun ne convient, appeler CQ."),
    "alternate": ("Alterner CQ et réponses", "bands", "Un cycle pour appeler CQ, le suivant pour répondre aux autres stations."),
}


class CqTimingDialog(ToolDialog):
    def __init__(self, parent, settings):
        super().__init__(parent, "Rythme CQ", (460, 335))
        form = QFormLayout()
        self.body.addLayout(form)

        def seconds(value, maximum):
            return _choice([(f"{n} s", n) for n in range(30, maximum + 1, 30)], value)

        self.listen = seconds(settings.cq_listen_seconds, 120)
        self.interval = seconds(settings.cq_interval_seconds, 600)
        self.limit = _number(settings.cq_series_limit, 1, 20)
        self.pause = seconds(settings.cq_pause_seconds, 600)
        form.addRow("Écoute initiale par bande", self.listen)
        form.addRow("Intervalle minimum entre deux CQ", self.interval)
        form.addRow("CQ sans réponse par série", self.limit)
        form.addRow("Pause minimum après la série", self.pause)
        hint = QLabel("Après la pause, la parité change. Il faut un décodage fiable sur chaque parité à 30 s, deux sinon. En alternance, les CQ restent espacés d’au moins 60 s.")
        hint.setWordWrap(True)
        hint.setObjectName("status")
        self.body.addWidget(hint)
        buttons = self.footer()
        apply = QPushButton("Appliquer")
        apply.clicked.connect(self.accept)
        buttons.addWidget(apply)
        self.language.apply(self)

    def changes(self):
        return dict(cq_listen_seconds=self.listen.currentData(), cq_interval_seconds=self.interval.currentData(),
                    cq_series_limit=self.limit.value(), cq_pause_seconds=self.pause.currentData())


class CqPanel(QWidget):
    applied = Signal(str, bool)
    selection_changed = Signal()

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
        self.heading = QLabel("Mode à l’armement depuis CQ")
        heading.addWidget(self.heading)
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
        self.timing = QPushButton("Rythme CQ")
        row.addWidget(self.timing)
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
        clock = QVBoxLayout()
        clock.setSpacing(3)
        title = QLabel("CQ au plus tôt")
        title.setObjectName("panelTitle")
        self.countdown = QLabel("—")
        self.countdown.setObjectName("metric")
        clock.addWidget(title)
        clock.addWidget(self.countdown)
        strip.addLayout(clock, 2)
        root.addWidget(live, 1)
        self.diagnostic = QLabel()
        self.diagnostic.setObjectName("cqHint")
        self.diagnostic.setWordWrap(True)
        root.addWidget(self.diagnostic)
        self.group.buttonClicked.connect(self._selection_changed)
        self.free_audio.toggled.connect(self._selection_changed)
        self.cancel.clicked.connect(self.revert)
        self.apply.clicked.connect(self._apply)
        self.load(settings)
        self.show_session({})

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Keep the mode buttons and the live diagnosis readable at 820 × 540.
        compact = event.size().height() < 260
        for widget in (self.heading, self.note, self.description):
            widget.setVisible(not compact)
        self.layout().setSpacing(4 if compact else 8)
        controls = self.free_audio.parentWidget().layout()
        inset = 4 if compact else 10
        controls.setContentsMargins(16, inset, 16, inset)

    def load(self, settings):
        # Replies / DX do not erase the last CQ submode.
        if settings.cq_mode in self.modes:
            self.last_mode = settings.cq_mode
        self.saved = (self.last_mode, settings.cq_free_audio)
        self.revert()

    def revert(self):
        mode, free = self.saved
        self.modes[mode].setChecked(True)
        self.free_audio.setChecked(free)
        self._selection_changed()

    def _selection_changed(self):
        self.refresh()
        self.selection_changed.emit()

    @property
    def selection(self):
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
        for key, button in self.modes.items():
            button.setEnabled(not self.locked)
            button.setToolTip(self.lang(MODES[key][2]))
        self.free_audio.setEnabled(not self.locked)
        self.timing.setEnabled(not self.locked)
        self.apply.setEnabled(not self.locked and self.dirty)
        self.cancel.setEnabled(not self.locked and self.dirty)
        description = MODES[mode][2]
        self.description.setText(self.lang(description))
        if self.locked:
            note = "Désarmez pour modifier le mode."
        elif self.dirty:
            note = "Armer depuis CQ applique ce choix."
        else:
            note = "Fréquences principales FT8 uniquement · AP1-CQ1"
        self.note.setText(self.lang(note))

    def show_session(self, snapshot):
        state, tone, series, parity = self.values
        stats = snapshot.get("cq_stats")
        self.diagnostic.setVisible(bool(stats))
        self.diagnostic.clear()
        self.countdown.setText("—")
        if stats:
            outcomes = stats["outcomes"]
            gaps = stats["gaps"]
            delay = stats["decode_ms"]
            latest = self.lang(outcomes[-1]) if outcomes else "—"
            lines = [self.lang("CQ confirmés sur 5 min · {}    Dernier créneau · {}", outcomes.count("TX confirmé"), latest)]
            if stats.get("opportunity") is not None:
                minutes, seconds = divmod(stats["opportunity"], 60)
                self.countdown.setText(f"{minutes:02d}:{seconds:02d}")
                timing = []
                if stats["listen"]:
                    timing.append(self.lang("Écoute · encore au moins {} s", stats["listen"]))
                timing.append(self.lang("Créneau possible dans {} s", stats["opportunity"]))
                lines.append("    ".join(timing))
            if stats.get("nearest") is not None:
                current, nearest = stats["current"], stats["nearest"]
                clearance = self.lang("TX DF {} Hz · voisin {} Hz · écart {}/{} Hz",
                                      current, nearest, abs(current - nearest), stats["minimum"])
                even, odd = (v if v is not None else "—" for v in stats["margins"])
                lines.append(clearance + "    " + self.lang("Max. pair/impair · {}/{} Hz", even, odd))
            self.diagnostic.setText("\n".join(lines))
            details = [self.lang("Plages libres · {}    Fin du décodage · {}", len(gaps),
                                 f"{delay:+d} ms" if delay is not None else "—"),
                       self.lang("Plages estimées d’après les décodages locaux (Hz)")]
            details.extend(f"{low}–{high}" for low, high in gaps)
            if stats.get("margin") is not None:
                details.append(self.lang("Meilleure marge · {} Hz", stats["margin"]))
            details.extend(f"{self.lang(key)} × {outcomes.count(key)}" for key in dict.fromkeys(outcomes))
            self.diagnostic.setToolTip("\n".join(details))
        if not snapshot.get("cq"):
            state.setText(self.lang("Désactivé" if self.locked else "Désarmé"))
            for value in (tone, series, parity):
                value.setText("—")
            return
        notice, audio = snapshot["cq"]
        attempts, odd = snapshot.get("cq_series", (0, False))
        state.setText(self.lang(notice, audio))
        tone.setText(f"{audio} Hz" if audio else "—")
        series.setText(f"{attempts} / {snapshot.get('cq_limit', 3)}")
        parity.setText(self.lang("Impaire" if odd else "Paire"))
