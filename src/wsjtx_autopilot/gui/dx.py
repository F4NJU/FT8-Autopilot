"""Session-only mixed hunt controls and station-scoped local QSL annotations."""
from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from itertools import permutations
from urllib.parse import quote

from PySide6.QtCore import QSignalBlocker, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from wsjtx_autopilot.wavelog.dx import read_dx_log

REASONS = {"grid": "Carré Maidenhead", "personal": "Liste personnelle", "dxcc": "DXCC manquants", "special": "Indicatifs spéciaux",
           "new": "DXCC jamais contacté", "unconfirmed": "DXCC non confirmé"}


class DxPoller(QThread):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.result = None

    def run(self):
        try:
            self.result = read_dx_log(self.settings, self.isInterruptionRequested)
        except Exception:
            # Never include the API token, response or a partial list in the UI.
            self.result = None


class Notes:
    def __init__(self, path, url, profile, local):
        self.path = path
        self.scope = hashlib.sha256(f"{url}|{profile}|{local}".encode()).hexdigest()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=1)
        db.execute("CREATE TABLE IF NOT EXISTS notes (scope, call, requested, note, PRIMARY KEY(scope, call))")
        return db

    def load(self):
        with closing(self.connect()) as db, db:
            return {call: (day, note) for call, day, note in db.execute(
                "SELECT call, requested, note FROM notes WHERE scope=?", (self.scope,))}

    def save(self, call, day, note):
        if day and date.fromisoformat(day).isoformat() != day:
            raise ValueError(day)
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?)", (self.scope, call, day, note))


class DxPanel(QTabWidget):
    mode_requested = Signal(str)
    refresh = Signal()

    def __init__(self, settings, language, specials, preview):
        super().__init__()
        self.lang = language
        self.mode = "stop"
        self.preview = preview
        self.notice = self.log = self.notes = None
        self.state = "idle"
        self.online = False
        self.cluster_online = None
        self.cluster_success = None
        self.specials_panel = specials

        watch = QWidget()
        layout = QVBoxLayout(watch)
        bar = QHBoxLayout()
        self.start = QPushButton("Démarrer la chasse")
        self.start.clicked.connect(lambda: self.mode_requested.emit("start"))
        self.pause = QPushButton("Pause")
        self.pause.clicked.connect(lambda: self.mode_requested.emit("pause"))
        self.stop = QPushButton("Arrêter")
        self.stop.clicked.connect(lambda: self.mode_requested.emit("stop"))
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        bar.addWidget(self.status, 1)
        for button in (self.start, self.pause, self.stop):
            bar.addWidget(button)
        layout.addLayout(bar)
        self.targets = QLineEdit()
        self.targets.setMaxLength(4096)
        self.targets.setPlaceholderText("Ex. 3Y0K, TM*, EA8, Japan, @JN, @JN29")
        self.targets.setClearButtonEnabled(True)
        self.order = QComboBox()
        self.order.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        layout.addWidget(QLabel("Liste personnelle · indicatif, préfixe*, pays, DXCC ou carré @JN29"))
        layout.addWidget(self.targets)
        row = QHBoxLayout()
        row.addWidget(QLabel("Ordre de priorité"))
        row.addWidget(self.order, 1)
        layout.addLayout(row)
        hint = QLabel("Trafic normal maintenu. Après le QSO, écoute de la cible pendant 1 min, puis pause de 5 min pour cet indicatif. Appel sur décodage local uniquement.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        layout.addStretch()
        self.addTab(watch, "Priorités")
        self.addTab(specials, "Indicatifs spéciaux")

        page = QWidget()
        layout = QVBoxLayout(page)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filtrer par indicatif")
        self.search.textChanged.connect(self.filter)
        self.sync = QPushButton("Actualiser Wavelog")
        self.sync.clicked.connect(self.refresh.emit)
        self.qrz = QPushButton("QRZ ↗")
        self.qrz.clicked.connect(self.open_qrz)
        self.today = QPushButton("Demandée aujourd’hui")
        self.today.clicked.connect(self.mark_today)
        for widget in (self.search, self.today, self.qrz, self.sync):
            bar.addWidget(widget)
        layout.addLayout(bar)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("huntTable")
        self.table.setHorizontalHeaderLabels(["Indicatif", "Demande (AAAA-MM-JJ)", "Note personnelle"])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 126)
        self.table.setColumnWidth(1, 200)
        self.table.itemChanged.connect(self.edit_note)
        self.table.itemSelectionChanged.connect(self.selection)
        self.table.cellDoubleClicked.connect(lambda _, col: self.open_qrz() if col == 0 else None)
        layout.addWidget(self.table, 1)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        self.addTab(page, "QSL en attente")
        dashboard = QWidget()
        column = QVBoxLayout(dashboard)
        header = QHBoxLayout()
        self.dx_total = QLabel()
        self.dx_total.setWordWrap(True)
        self.dx_refresh = QPushButton("Actualiser Wavelog")
        self.dx_refresh.clicked.connect(self.refresh.emit)
        header.addWidget(self.dx_total, 1)
        header.addWidget(self.dx_refresh)
        column.addLayout(header)
        self.dx_table = QTableWidget(0, 5)
        self.dx_table.setObjectName("huntTable")
        self.dx_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.dx_table.verticalHeader().hide()
        self.dx_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.dx_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.dx_table.itemSelectionChanged.connect(self._show_pending_entities)
        column.addWidget(self.dx_table, 1)
        self.dx_detail = QLabel()
        self.dx_detail.setWordWrap(True)
        self.dx_detail.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self.dx_detail)
        self.addTab(dashboard, "DXCC")
        self.currentChanged.connect(self.tab_changed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.render)
        self.timer.start(1000)
        self.translate()
        self.load(settings)
        self.set_mode("stop")
        self.selection()

    def tab_changed(self, index):
        if index in (2, 3) and self.state == "idle" and not self.preview:
            self.refresh.emit()

    def _render_progress(self):
        t = self.lang
        self.dx_table.setHorizontalHeaderLabels([t(k) for k in (
            "Bande", "Contactés", "Confirmés", "En attente", "Taux QSL")])
        counts = self.log.progress() if self.log else {}
        bands = sorted((b for b in counts if b != "*"), key=lambda b: -float(b.rstrip("mc")) *
                       (0.01 if b.endswith("cm") else 0.001 if b.endswith("mm") else 1))
        if counts:
            bands.insert(0, "*")
        selected = self.dx_table.currentRow()
        with QSignalBlocker(self.dx_table):
            self.dx_table.setRowCount(len(bands))
            for row, band in enumerate(bands):
                worked, confirmed = counts[band]
                for col, value in enumerate((t("Toutes bandes") if band == "*" else band,
                                             worked, confirmed, worked-confirmed, f"{100 * confirmed / worked:.0f} %")):
                    item = QTableWidgetItem(str(value))
                    item.setData(Qt.ItemDataRole.UserRole, band)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.dx_table.setItem(row, col, item)
            if bands:
                self.dx_table.selectRow(max(0, min(selected, len(bands) - 1)))
        self._show_pending_entities()

    def _show_pending_entities(self):
        item = self.dx_table.item(self.dx_table.currentRow(), 0)
        if not item or not self.log:
            self.dx_detail.clear()
            return
        band = item.data(Qt.ItemDataRole.UserRole)
        worked, confirmed = set(), set()
        for country, b, ok in self.log.entities:
            if band in ("*", b):
                worked.add(country)
                if ok:
                    confirmed.add(country)
        pending = sorted(worked - confirmed)
        self.dx_detail.setToolTip(", ".join(pending))
        names = ", ".join(pending[:5]) + ("…" if len(pending) > 5 else "")
        self.dx_detail.setText(self.lang("Entités à confirmer · {}", names or "—"))

    def translate(self):
        self._render_progress()
        selected = self.order.currentData()
        self.order.clear()
        for order in permutations(("personal", "dxcc", "special")):
            self.order.addItem("  →  ".join(self.lang(REASONS[k]) for k in order), ",".join(order))
        self.order.setCurrentIndex(max(0, self.order.findData(selected)))
        self.render()

    def load(self, settings):
        self.specials_panel.spot_age = settings.pskreporter_mqtt_spot_max_age_seconds
        self.targets.setText(settings.dx_targets)
        self.order.setCurrentIndex(max(0, self.order.findData(settings.dx_order)))

    @property
    def running(self):
        return self.mode == "start"

    def set_mode(self, mode):
        self.mode = mode
        self.notice = None
        self.targets.setEnabled(not self.running)
        self.order.setEnabled(not self.running)
        self.start.setEnabled(not self.running and not self.preview)
        self.start.setText(self.lang("Reprendre" if mode == "pause" else "Démarrer la chasse"))
        self.pause.setEnabled(self.running)
        self.stop.setEnabled(mode != "stop")
        self.render()

    def set_notice(self, notice):
        self.notice = notice
        self.render()

    def render(self):
        tr = self.lang
        status = tr("Chasse en pause" if self.mode == "pause" else "Chasse inactive")
        if self.running:
            status = tr("En veille · PSK Reporter" if self.online else "Décodages locaux · MQTT hors ligne")
            if self.cluster_success:
                elapsed = max(0, int((datetime.now(timezone.utc) - self.cluster_success).total_seconds()))
                status += " · " + tr("HamQTH · {} s" if self.cluster_online and elapsed < 120 else "HamQTH · retard {} s", elapsed)
            elif self.cluster_online is False:
                status += " · " + tr("HamQTH indisponible")
            if self.notice:
                kind, call, reason, stamp, *sources = self.notice
                age = max(0, int((datetime.now(timezone.utc) - stamp).total_seconds()))
                if kind == "listen" and age <= self.specials_panel.spot_age + 60:
                    status = f"{call} · {tr(REASONS[reason])} · {sources[0] if sources else 'PSK Reporter'} · {age} s"
                elif kind == "local" and age < 60:
                    status = tr("{} · {} · WSJT-X · {} s", call, tr(REASONS[reason]), age)
                elif kind == "timeout" and age < 300:
                    status = tr("{} · nouvel essai possible dans {} s", call, 300 - age)
                elif kind == "profile" and age < 180:
                    status = tr("{} · profil ou AP1 indisponible sur {}", call, reason)
        self.status.setText(status)
        message = tr({"idle": "Wavelog · Synchroniser pour identifier les DXCC manquants.",
                      "loading": "Lecture du profil Wavelog…", "missing": "Configurer Wavelog dans Journal et outils.",
                      "error": "Wavelog indisponible · Vérifier le profil et les droits de lecture. Priorité DXCC suspendue.",
                      "ready": "Double-clique sur une date ou une note pour la modifier. Aucun envoi automatique."}[self.state])
        if self.log:
            counts = tr("Profil {} · {} indicatifs · {} QSL en attente", self.log.profile, len(self.log.worked),
                        len(self.log.worked) - len(self.log.confirmed))
            if self.state == "ready":
                self.summary.setText(counts)
                message = counts + " · " + message
            else:
                self.summary.setText(message)
                message += " · " + tr("Dernière liste connue")
        else:
            self.summary.setText(message)
        self.sync.setEnabled(not self.preview and self.state != "loading")
        self.dx_refresh.setEnabled(self.sync.isEnabled())
        self.dx_total.setText(tr("Profil {} · Entités DXCC par bande · {} QSO non classés",
                                 self.log.profile, self.log.unclassified)
                              if self.log and self.state == "ready" else message)
        if not self.feedback.property("editError"):
            self.feedback.setText(message)

    def set_log(self, log, notes=None):
        # Commit an in-progress edit to the old profile before replacing rows.
        if self.table.state() == QAbstractItemView.State.EditingState:
            self.search.setFocus()
        self.log, self.notes = log, notes
        self.state = "ready" if log else "idle"
        self._render_progress()
        self.feedback.setProperty("editError", False)
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
            if log:
                annotations = notes.load()
                calls = log.pending
                self.table.setRowCount(len(calls))
                for row, call in enumerate(calls):
                    for col, value in enumerate((call, *annotations.get(call, ("", "")))):
                        item = QTableWidgetItem(value)
                        item.setData(Qt.ItemDataRole.UserRole, value)
                        if col == 0:
                            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        self.table.setItem(row, col, item)
        self.filter()
        self.render()

    def filter(self):
        query = self.search.text().strip().upper()
        for i in range(self.table.rowCount()):
            self.table.setRowHidden(i, query not in self.table.item(i, 0).text())
        self.selection()

    def selection(self):
        row = self.table.currentRow()
        enabled = row >= 0 and not self.table.isRowHidden(row)
        self.qrz.setEnabled(enabled)
        self.today.setEnabled(enabled)

    def open_qrz(self):
        if self.qrz.isEnabled():
            call = self.table.item(self.table.currentRow(), 0).text()
            QDesktopServices.openUrl(QUrl("https://www.qrz.com/db/" + quote(call, safe="")))

    def mark_today(self):
        if self.today.isEnabled():
            self.table.item(self.table.currentRow(), 1).setText(date.today().isoformat())

    def edit_note(self, item):
        if item.column() == 0:
            return
        with QSignalBlocker(self.table):
            try:
                self.notes.save(*(self.table.item(item.row(), i).text() for i in range(3)))
            except (ValueError, sqlite3.Error):
                item.setText(item.data(Qt.ItemDataRole.UserRole))
                self.feedback.setProperty("editError", True)
                self.feedback.setText(self.lang("Échec de sauvegarde · Vérifier la date AAAA-MM-JJ et le stockage local."))
            else:
                item.setData(Qt.ItemDataRole.UserRole, item.text())
                self.feedback.setProperty("editError", False)
                self.render()
