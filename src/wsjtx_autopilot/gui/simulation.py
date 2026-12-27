"""Read-only comparison of local ALL.TXT slots. No connection to the station worker."""
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QTableWidgetItem

from wsjtx_autopilot.session_replay import simulate

from .operating_tools import table
from .settings_pages import hint
from .station_tools import ToolDialog


class Results(QObject):
    ready = Signal(object)


class Task(QRunnable):
    def __init__(self, *args):
        super().__init__()
        self.args = args
        self.signals = Results()

    def run(self):
        try:
            rows = simulate(*self.args)
        except Exception:
            rows = None
        self.signals.ready.emit(rows)


class SimulationDialog(ToolDialog):
    def __init__(self, parent):
        super().__init__(parent, "Simulation hors ligne", (940, 565))
        self.path = None
        self.body.addWidget(hint("Aucune commande radio. Chaque période est simulée séparément, station libre, sans carnet ni spots."))
        bar = QHBoxLayout()
        self.body.addLayout(bar)
        self.open_file = QPushButton("Ouvrir ALL.TXT")
        self.open_file.clicked.connect(self.choose)
        self.direct = QCheckBox("Appels directs uniquement")
        self.until = QLineEdit()
        self.until.setPlaceholderText("Fin UTC facultative · AAMMJJ_HHMMSS")
        self.run_button = QPushButton("Rejouer")
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.replay)
        for widget in (self.open_file, self.direct, self.until, self.run_button):
            bar.addWidget(widget)
        self.grid = table(self)
        self.grid.setColumnCount(6)
        self.grid.horizontalHeader().setMinimumSectionSize(92)
        self.grid.setHorizontalHeaderLabels(["Heure UTC", "MHz", "Décodages", "Réponse proposée", "DF reçu", "TX enregistré à +15 s"])
        self.grid.itemSelectionChanged.connect(self.detail)
        self.body.addWidget(self.grid, 1)
        self.note = hint("120 dernières périodes RX avant la fin choisie. Sélectionne une ligne pour voir les refus.")
        self.body.addWidget(self.note)
        self.footer()
        self.language.changed.connect(self.translate)
        self.translate()

    def translate(self):
        self.language.apply(self)
        self.detail()

    def choose(self):
        picker = QFileDialog(self, self.language("Ouvrir ALL.TXT"), "", "WSJT-X (*.txt *.TXT)")
        picker.setOption(QFileDialog.Option.DontUseNativeDialog)
        picker.setFileMode(QFileDialog.FileMode.ExistingFile)
        picker.fileSelected.connect(self.selected)
        picker.finished.connect(picker.deleteLater)
        picker.show()

    def selected(self, path):
        if path and self.open_file.isEnabled():
            self.path = Path(path)
            self.replay()

    def replay(self):
        self.grid.setRowCount(0)
        self.run_button.setEnabled(True)
        end = self.until.text().strip()
        try:
            if end and len(end) != 13:
                raise ValueError
            end = datetime.strptime(end, "%y%m%d_%H%M%S").replace(tzinfo=timezone.utc) if end else None
        except ValueError:
            self.note.setText(self.language("Fin UTC invalide · exemple 261226_101500"))
            return
        self.busy(True)
        self.note.setText(self.language("Simulation en cours…"))
        self.task = Task(self.path, self.parent()._settings.local_callsign, self.direct.isChecked(), end)
        self.task.signals.ready.connect(self.ready)
        QThreadPool.globalInstance().start(self.task)

    def busy(self, state):
        for widget in (self.open_file, self.direct, self.until, self.run_button):
            widget.setEnabled(not state)

    @Slot(object)
    def ready(self, rows):
        self.busy(False)
        self.rows = rows
        if not rows:
            self.note.setText(self.language("Lecture impossible." if rows is None else "Aucune période RX FT8 dans cet extrait."))
            return
        self.grid.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = (row.utc.strftime("%y%m%d_%H%M%S"), f"{row.frequency / 1e6:.6f}", row.heard,
                      row.selected or "—", row.audio if row.audio is not None else "—", row.recorded_tx or "—")
            for j, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.grid.setItem(i, j, item)
        self.grid.selectRow(len(rows) - 1)
        self.grid.scrollToBottom()

    def detail(self):
        i = self.grid.currentRow()
        if i >= 0 and self.grid.selectedItems():
            row = self.rows[i]
            reasons = " · ".join(f"{call} {self.language.reason(why)}" for call, why in row.refusals[:3])
            self.note.setText(self.language("Périodes RX · {}     Refus · {}", len(self.rows), len(row.refusals)) + "  " + reasons)
