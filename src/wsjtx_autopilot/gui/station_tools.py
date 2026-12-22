"""Read-only station checks and per-destination logbook history."""
from __future__ import annotations

import sqlite3

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from wsjtx_autopilot.logbooks import LABELS
from wsjtx_autopilot.station_checks import Check, check_qrz, check_tqsl, check_wave, safe_check

from .logbook_queue import RESULTS
from .settings_pages import PREFERENCES_STYLE, hint
from .window_frame import Prompt, WindowBar

COLORS = {"ok": "#ccf866", "warn": "#ffc681", "idle": "#a9bace", "busy": "#83deff"}


class ToolDialog(QDialog):
    def __init__(self, parent, title, size):
        super().__init__(parent)
        self.language = parent.language
        self.setWindowTitle(title)
        self.setObjectName("preferences")
        self.setStyleSheet(PREFERENCES_STYLE + """
            QTableWidget { background: #141c28; alternate-background-color: #192330;
                border: 1px solid #303d4e; selection-background-color: #30455d; }
            QHeaderView::section { background: #202c3b; color: #b7c8da; padding: 7px; border: 0; }
            QLabel#status { background: #18212e; border-radius: 6px; padding: 9px; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.bar = WindowBar(self, caption=title)
        root.addWidget(self.bar)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(18, 10, 18, 16)
        self.body.setSpacing(9)
        root.addLayout(self.body, 1)
        available = self.screen().availableGeometry()
        self.resize(min(size[0], available.width()), min(size[1], available.height()))

    def footer(self):
        layout = QHBoxLayout()
        self.body.addLayout(layout)
        layout.addStretch()
        close = QPushButton("Fermer")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        return layout


class ProbeSignals(QObject):
    done = Signal(str, object)


class Probe(QRunnable):
    def __init__(self, name, check, settings):
        super().__init__()
        self.name, self.check, self.settings = name, check, settings
        self.signals = ProbeSignals()

    def run(self):
        self.signals.done.emit(self.name, safe_check(self.check, self.settings))


class DiagnosticDialog(ToolDialog):
    request = Signal()

    def __init__(self, parent, worker, settings):
        super().__init__(parent, "Diagnostic de la station", (760, 630))
        self.body.addWidget(hint("Lecture seule. Aucun accord, aucune émission et aucun envoi de QSO."))
        self.rows = {}
        self.results = {}
        self.radio_rows = ("WSJT-X", "Rotation", "Hamlib", "Tuner", "LastTX", "TxDiagnosis")
        self.wave_upload = settings.autolog_wave
        titles = {"Tuner": "Accordeur", "LastTX": "Dernier TX", "TxDiagnosis": "Diagnostic TX"}
        for name in (*self.radio_rows, "Wavelog", "QRZ", "LoTW · TQSL"):
            row = QHBoxLayout()
            title = QLabel(titles.get(name, name))
            title.setMinimumWidth(112)
            value = QLabel()
            value.setWordWrap(True)
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setObjectName("status")
            row.addWidget(title)
            row.addWidget(value, 1)
            self.rows[name] = value
            self.body.addLayout(row)
        self.refresh_radio = QPushButton("Actualiser le poste")
        self.refresh_radio.setAutoDefault(False)
        self.refresh_radio.clicked.connect(self.refresh)
        self.refresh_radio.setEnabled(False)
        self.footer().insertWidget(0, self.refresh_radio)
        self.language.changed.connect(self.render)
        self.render()
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.expire)
        self.timeout.start(15000)
        self.has_worker = worker is not None
        if worker is not None:
            self.request.connect(worker.check_station)
            worker.station_checked.connect(self.radio_done)
            self.request.emit()
        else:
            self.radio_done({key: Check("idle", "Non vérifié") for key in self.radio_rows})
        for name, check in (("Wavelog", check_wave), ("QRZ", check_qrz), ("LoTW · TQSL", check_tqsl)):
            task = Probe(name, check, settings)
            task.signals.done.connect(self.probe_done, Qt.ConnectionType.QueuedConnection)
            QThreadPool.globalInstance().start(task)

    def refresh(self):
        self.refresh_radio.setEnabled(False)
        for key in self.radio_rows:
            self.results.pop(key, None)
        self.render()
        self.timeout.start(15000)
        self.request.emit()

    def expire(self):
        self.refresh_radio.setEnabled(self.has_worker)
        for name in self.rows:
            self.results.setdefault(name, Check("warn", "Vérification impossible"))
        self.render()

    @Slot(object)
    def radio_done(self, results):
        self.results.update(results)
        self.refresh_radio.setEnabled(self.has_worker)
        self.render()

    @Slot(str, object)
    def probe_done(self, name, result):
        self.results[name] = result
        self.render()

    def render(self):
        self.language.apply(self)
        for name, label in self.rows.items():
            check = self.results.get(name, Check("busy", "Vérification en cours…"))
            text = self.language(check.message, check.value)
            if name == "Wavelog":
                mode = "Envoi auto activé" if self.wave_upload else "Envoi auto désactivé"
                text = f"{self.language(mode)} · {text}"
            label.setText(text)
            label.setStyleSheet(f"color: {COLORS[check.level]}")


STATES = {"manual": "Rattrapage à vérifier", "pending": "En attente", "sending": "Envoi en cours", "interrupted": "Envoi interrompu",
          "done": "Terminé", "failed": "Échec de l’envoi"}


class HistoryDialog(ToolDialog):
    PAGE = 50

    def __init__(self, parent, queue):
        super().__init__(parent, "Historique des envois", (920, 565))
        self.queue = queue
        self.offset = 0
        self.entries = []
        self.filter = QCheckBox("Envois à vérifier uniquement")
        self.filter.toggled.connect(self.reset_page)
        self.body.addWidget(self.filter)
        self.table = QTableWidget(0, 5)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(96)
        self.body.addWidget(self.table, 1)
        self.note = hint("")
        self.body.addWidget(self.note)
        footer = self.footer()
        self.previous = QPushButton("Précédent")
        self.next = QPushButton("Suivant")
        self.retry = QPushButton("Renvoyer la sélection")
        for index, button in enumerate((self.previous, self.next, self.retry)):
            button.setAutoDefault(False)
            footer.insertWidget(index, button)
        self.previous.clicked.connect(lambda: self.move_page(-1))
        self.next.clicked.connect(lambda: self.move_page(1))
        self.retry.clicked.connect(self.resend)
        self.table.itemSelectionChanged.connect(self.selection)
        self.language.changed.connect(self.translate)
        queue.changed.connect(self.refresh)
        self.translate()

    def translate(self):
        self.language.apply(self)
        self.table.setHorizontalHeaderLabels([self.language(k) for k in
            ("Date et heure UTC", "Indicatif", "Bande / Mode", "Carnet", "Résultat")])
        self.refresh()

    def reset_page(self):
        self.offset = 0
        self.refresh()

    def move_page(self, direction):
        self.offset = max(0, self.offset + direction * self.PAGE)
        self.refresh()

    def selected(self):
        row = self.table.currentRow()
        return self.entries[row] if 0 <= row < len(self.entries) and self.table.selectedItems() else None

    def refresh(self):
        old = self.selected()
        try:
            rows = self.queue.outbox.history(self.queue.targets, self.queue.station, failed=self.filter.isChecked(),
                                             limit=self.PAGE + 1, offset=self.offset)
        except (sqlite3.Error, OSError):
            self.table.setRowCount(0)
            self.retry.setEnabled(False)
            self.note.setText(self.language("File des carnets inaccessible. Vérifie le disque et le journal WSJT-X."))
            return
        if not rows and self.offset:
            self.reset_page()
            return
        self.previous.setEnabled(self.offset > 0)
        self.next.setEnabled(len(rows) > self.PAGE)
        self.table.clearSelection()
        self.entries = rows[:self.PAGE]
        self.table.setRowCount(len(self.entries))
        for index, job in enumerate(self.entries):
            _, call, stamp, band, mode = (job.contact.split("|") + [""] * 5)[:5]
            date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}  {stamp[8:10]}:{stamp[10:12]}:{stamp[12:14]}"
            status = RESULTS.get(job.result) if job.state in ("done", "failed") else None
            result = self.language(status or STATES.get(job.state, "Non vérifié"))
            name = LABELS.get(job.kind, self.language("Ancien profil"))
            for column, value in enumerate((date, call, f"{band} / {mode}", name, result)):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 4:
                    color = "ok" if job.state == "done" else "warn" if job.state in ("failed", "interrupted") else "busy"
                    item.setForeground(QColor(COLORS[color]))
                self.table.setItem(index, column, item)
            if old and (job.target, job.contact) == (old.target, old.contact):
                self.table.selectRow(index)
        self.selection()

    def selection(self):
        job = self.selected()
        self.retry.setEnabled(bool(job and job.retryable and not self.queue.active and not self.queue.closing))
        note = "Sélectionne un envoi à vérifier pour le renvoyer." if self.entries else "Aucun envoi à afficher."
        if job and (job.state == "manual" or (
                job.kind == "wave" and job.state in ("interrupted", "failed") and job.target not in self.queue.targets)):
            note = "Relance la comparaison dans Rattrapage Wavelog avant tout nouvel envoi."
        elif job and job.target not in self.queue.targets and job.state != "done":
            note = "Destination inactive ou modifiée. Rétablis le profil d’origine pour renvoyer ce QSO."
        elif job:
            item = self.table.item(self.table.currentRow(), 4)
            if item:
                note = item.text()
        self.note.setText(self.language(note))

    def resend(self):
        job = self.selected()
        if not job or not self.retry.isEnabled():
            return
        call = job.contact.split("|")[1]
        question = self.language("Vérifie que le QSO avec {} est absent de {}. Renvoyer cet envoi uniquement ?",
                                 call, LABELS.get(job.kind, job.kind))
        if Prompt.question(self, "Carnets", question,
                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                           QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            if not self.queue.retry_one(job):
                self.refresh()
