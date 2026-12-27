"""Operator-reviewed catch-up and station statistics."""
from __future__ import annotations

from dataclasses import replace
from threading import Event
from urllib.error import HTTPError

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from wsjtx_autopilot.logbooks import destinations
from wsjtx_autopilot.wavelog.reconcile import ComparisonError, compare

from .settings_pages import hint
from .station_tools import ToolDialog
from .window_frame import Prompt


def table(parent):
    widget = QTableWidget(parent)
    widget.setAlternatingRowColors(True)
    widget.verticalHeader().hide()
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setShowGrid(False)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return widget


def periods(session=False):
    box = QComboBox()
    if session:
        box.addItem("Session en cours", 0)
    for label, days in (("Aujourd’hui UTC", 1), ("7 jours", 7), ("30 jours", 30), ("90 jours", 90)):
        box.addItem(label, days)
    if not session:
        box.setCurrentIndex(1)
    return box


class ReportDialog(ToolDialog):
    requested = Signal(int)
    groups = {
        "bands": ("Bande", "QSO", "Réponses", "Abouties", "Réussite", "DX max. • km"),
        "yield_by_band": ("Bande", "CQ émis", "Avec réponse", "Taux CQ", "QSO terminés", "Abandons"),
        "modes": ("Mode", "QSO", "Indicatifs", "Réponses", "Abouties", "Réussite"),
        "efficiency": ("Heure UTC", "QSO", "Réponses", "Abouties", "Réussite"),
        "countries": ("Pays / entité DXCC", "QSO"),
        "openings": ("Date et heure UTC", "Bande", "QSO"),
        "days": ("Date UTC", "QSO"),
    }

    def __init__(self, parent, worker):
        super().__init__(parent, "Bilan de trafic", (820, 560))
        self.report = None
        self.period = periods(True)
        self.group = QComboBox()
        for label, key in (("Par bande", "bands"), ("Par mode", "modes"), ("Par heure", "efficiency"), ("Par pays", "countries"),
                           ("Meilleures ouvertures", "openings"), ("Par jour", "days"), ("Rendement CQ et QSO", "yield_by_band")):
            self.group.addItem(label, key)
        top = QHBoxLayout()
        top.addWidget(self.period)
        top.addWidget(self.group)
        top.addStretch()
        refresh = QPushButton("Actualiser")
        refresh.clicked.connect(self.load)
        top.addWidget(refresh)
        simulation = QPushButton("Simulation")
        simulation.clicked.connect(self.simulate)
        top.addWidget(simulation)
        self.body.addLayout(top)
        layout = QHBoxLayout()
        self.cards = []
        for _ in range(5):
            card = QLabel()
            card.setObjectName("status")
            card.setTextFormat(Qt.TextFormat.PlainText)
            card.setStyleSheet("color:#ccf866; font-weight:600; font-size:14px")
            self.cards.append(card)
            layout.addWidget(card, 1)
        self.body.addLayout(layout)
        self.table = table(self)
        self.body.addWidget(self.table, 1)
        self.note = hint("")
        self.body.addWidget(self.note)
        self.footer()
        self.requested.connect(worker.station_report)
        worker.report_ready.connect(self.ready)
        self.period.currentIndexChanged.connect(self.load)
        self.group.currentIndexChanged.connect(self.render)
        self.language.changed.connect(self.render)
        self.load()

    def simulate(self):
        from .simulation import SimulationDialog

        dialog = self.parent().findChild(SimulationDialog) or SimulationDialog(self.parent())
        self.hide()
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def load(self):
        self.report = None
        self.render()
        self.note.setText(self.language("Calcul du bilan…"))
        self.requested.emit(self.period.currentData())

    @Slot(int, object)
    def ready(self, days, report):
        if days == self.period.currentData():
            self.report = report
            self.render()

    def render(self):
        self.language.apply(self)
        key = self.group.currentData()
        headers = self.groups[key]
        self.table.setRowCount(0)
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels([self.language(h) for h in headers])
        r = self.report
        if r is None:
            for card in self.cards:
                card.setText("—")
            self.note.setText(self.language("Bilan indisponible."))
            return
        def rate(wins, tries):
            return f"{wins / tries:.0%}" if tries else "—"

        km, call = r.farthest
        captions = ("QSO", "Indicatifs", "Pays / DXCC", "Réussite", "DX max.")
        success = f"{r.completed}/{r.attempts} · {rate(r.completed, r.attempts)}" if r.attempts else "—"
        values = (r.total, r.unique_calls, sum(name != "unknown" for name, _ in r.countries),
                  success, f"{call} · {km} km" if call else "—")
        for card, caption, value in zip(self.cards, captions, values):
            card.setText(f"{self.language(caption)}\n{value}")
            card.setToolTip(card.text())
        rows = getattr(r, key)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            if key == "bands":
                band, n, tries, wins, distance = row
                row = band, n, tries, wins, rate(wins, tries), distance or "—"
            elif key == "yield_by_band":
                band, cq, answers, completed, lost = row
                row = band, cq, answers, rate(answers, cq), completed, lost
            elif key == "modes":
                row = (*row, rate(row[-1], row[-2]))
            elif key == "efficiency":
                row = (row[0] + ":00", *row[1:], rate(row[-1], row[-2]))
            elif key == "openings":
                row = (row[0] + ":00", *row[1:])
            elif key == "countries":
                row = (self.language("Inconnu" if row[0] == "unknown" else row[0]), row[1])
            for j, value in enumerate(row):
                cell = QTableWidgetItem(str(value))
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                cell.setToolTip(str(value))
                if j == (3 if key == "yield_by_band" else len(row) - 1):
                    cell.setForeground(QColor("#ccf866"))
                self.table.setItem(i, j, cell)
        if not rows:
            text = "Aucune donnée sur cette période."
        elif key == "yield_by_band":
            text = "CQ confirmés par WSJT-X avec au moins un appel direct au créneau suivant. QSO et abandons sur les réponses envoyées."
        elif key == "openings":
            text = "Les 12 créneaux d’une heure avec le plus de QSO sur une même bande."
        elif key in ("efficiency", "modes"):
            text = "QSO du carnet et indicatifs uniques. La réussite mesure les réponses AutoPilot abouties sur le total envoyé."
        else:
            text = "Réussite des réponses AutoPilot uniquement. Distances estimées à partir des deux locators."
        self.note.setText(self.language(text))


class ScanSignals(QObject):
    done = Signal(object, str)


class Scan(QRunnable):
    def __init__(self, settings, days, stop):
        super().__init__()
        self.settings, self.days, self.stop = settings, days, stop
        self.signals = ScanSignals()

    def run(self):
        try:
            result = compare(self.settings, self.days, cancelled=self.stop.is_set)
        except ComparisonError as exc:
            self.signals.done.emit(None, str(exc))
        except HTTPError as exc:
            self.signals.done.emit(None, "Vérifier la clé et les droits" if exc.code in (401, 403)
                                   else "Service inaccessible")
        except Exception:
            self.signals.done.emit(None, "Comparaison impossible. Vérifie le journal et la connexion Wavelog.")
        else:
            self.signals.done.emit(result, "")


class CatchUpDialog(ToolDialog):
    def __init__(self, parent, settings, queue):
        super().__init__(parent, "Rattrapage Wavelog", (850, 555))
        self.settings, self.queue = settings, queue
        self.stop = Event()
        self.finished.connect(self.cancel)
        self.comparison = None
        self.pending = None
        self.message = ""
        self.params = ()
        self.period = periods()
        self.scan = QPushButton("Comparer")
        self.scan.setAutoDefault(False)
        self.scan.clicked.connect(self.start)
        top = QHBoxLayout()
        top.addWidget(QLabel(settings.local_callsign))
        top.addStretch()
        top.addWidget(self.period)
        top.addWidget(self.scan)
        self.body.addLayout(top)
        self.note = hint("")
        self.body.addWidget(self.note)
        self.table = table(self)
        self.table.setStyleSheet("""
            QTableWidget::indicator { width: 15px; height: 15px; border: 1px solid #87a5bc;
                                      border-radius: 3px; margin-left: 12px; }
            QTableWidget::indicator:checked { background: #ccf866; border-color: #ccf866; }
            QTableWidget::indicator:disabled { border-color: #435367; }
        """)
        self.table.setColumnCount(6)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.body.addWidget(self.table, 1)
        self.body.addWidget(hint("Coche les contacts absents à envoyer. Les écarts de deux minutes ou moins sont écartés."))
        self.send = QPushButton("Envoyer la sélection")
        self.send.setAutoDefault(False)
        self.send.setStyleSheet("QPushButton#save:disabled {background: #253244; color: #97a8be;}")
        self.send.setObjectName("save")
        self.footer().insertWidget(0, self.send)
        self.send.clicked.connect(self.confirm)
        self.table.itemChanged.connect(self.selection)
        self.period.currentIndexChanged.connect(self.reset)
        self.language.changed.connect(self.translate)
        self.reset()
        self.translate()

    def cancel(self):
        self.stop.set()

    def translate(self):
        self.language.apply(self)
        self.table.setHorizontalHeaderLabels([self.language(h) for h in
                                              ("Choix", "Date et heure UTC", "Indicatif", "Bande", "Mode", "MHz")])
        self.note.setText(self.language(self.message, *self.params))

    def status(self, message, *params):
        self.message, self.params = message, params
        self.note.setText(self.language(message, *params))

    def reset(self):
        self.comparison = None
        self.pending = None
        self.table.setRowCount(0)
        self.send.setEnabled(False)
        self.status("Comparaison en lecture seule. Aucun envoi sans confirmation.")

    def start(self):
        self.scan.setEnabled(False)
        self.period.setEnabled(False)
        self.send.setEnabled(False)
        self.table.setEnabled(False)
        self.status("Contrôle des doublons dans Wavelog…")
        task = Scan(self.settings, self.period.currentData(), self.stop)
        task.signals.done.connect(self.comparison_done, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    def selected(self):
        if self.comparison is None:
            return []
        return [c for i, c in enumerate(self.comparison.missing)
                if self.table.item(i, 0) and self.table.item(i, 0).checkState() == Qt.CheckState.Checked]

    def selection(self):
        self.send.setEnabled(bool(self.comparison and self.comparison.can_write and self.scan.isEnabled() and self.selected()))

    def confirm(self):
        selected = self.selected()
        if not selected or not self.comparison.can_write:
            return
        question = self.language("Envoyer {} QSO vers Wavelog, profil {} de {} ? Une dernière comparaison sera effectuée.",
                                 len(selected), self.comparison.profile, self.settings.local_callsign)
        if Prompt.question(self, "Rattrapage Wavelog", question, QMessageBox.StandardButton.Yes |
                           QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            self.pending = self.comparison.profile, {c.key: c.adif for c in selected}
            self.start()

    @Slot(object, str)
    def comparison_done(self, result, error):
        if self.stop.is_set():
            return
        pending = self.pending
        self.reset()
        self.scan.setEnabled(True)
        self.period.setEnabled(True)
        self.table.setEnabled(True)
        if error:
            self.status(error)
            return
        if pending:
            profile, approved = pending
            if result.profile != profile or not result.can_write:
                self.status("Profil ou droits modifiés. Aucun envoi.")
                return
            contacts = [c for c in result.missing if approved.get(c.key) == c.adif]
            s = replace(self.settings, autolog_wave=True, autolog_wave_profile=profile)
            wave = next(d for d in destinations(s) if d.kind == "wave")
            count = self.queue.recover_wave(wave, contacts)
            self.status("{} QSO mis en file sur {} sélectionnés. Vérifie l’historique des envois.", count, len(approved))
            return
        self.comparison = result
        self.table.blockSignals(True)
        self.table.setRowCount(len(result.missing))
        for i, contact in enumerate(result.missing):
            q = contact.packet
            values = ("", q.time_on.strftime("%Y-%m-%d  %H:%M:%S"), q.dx_call,
                      contact.band, q.mode, f"{q.tx_frequency / 1e6:.6f}")
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j == 0:
                    item.setCheckState(Qt.CheckState.Unchecked)
                    if not result.can_write:
                        item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.table.setItem(i, j, item)
        self.table.blockSignals(False)
        if not result.missing and not result.matched and not result.uncertain:
            self.status("Aucun QSO FT8 ou FT4 éligible pour cette station. Ignorés · {}", result.skipped)
        elif not result.can_write:
            self.status("Droit qso:write manquant")
        else:
            self.status("Profil {} · À récupérer {} · Déjà enregistrés {} · Doublons possibles {} · Ignorés {}",
                        result.profile, len(result.missing), result.matched, result.uncertain, result.skipped)
