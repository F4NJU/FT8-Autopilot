"""Activity, candidate, rare-worked and session-map table rendering."""

from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from wsjtx_autopilot.engine.models import EngineEvent, EngineEventKind
from wsjtx_autopilot.engine.parser import parse_ft8_message

from .instruments import ICE, LIME, MINT, snr_color
from .session_map import SessionQsoMapDialog
from .viewmodels import ActivityRow, CandidateRow, SessionQsoMapPoint, StatusView
from .window_frame import Prompt

LOGGER = logging.getLogger(__name__)


class ActivityPanelMixin:
    def _activity_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 7, 0, 0)
        layout.setSpacing(6)
        label = QLabel("DÉCODAGES")
        label.setObjectName("panelTitle")
        label.setIndent(12)
        self.activity = QTableWidget(0, 4)
        self.activity.setHorizontalHeaderLabels(["UTC", "SNR", "DF", "MESSAGE"])
        self.activity.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.activity.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.activity.verticalHeader().hide()
        activity_header = self.activity.horizontalHeader()
        self.activity.horizontalHeaderItem(3).setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        activity_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        activity_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        activity_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        activity_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.activity.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.activity.customContextMenuRequested.connect(self._activity_priority_menu)
        self.activity.itemClicked.connect(self._show_decode_reason)
        heading = QHBoxLayout()
        heading.addWidget(label)
        heading.addStretch()
        self.priority_chip = QPushButton()
        self.priority_chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._priority_calls = ()
        self.priority_chip.clicked.connect(self._manage_priorities)
        self.priority_chip.hide()
        heading.addWidget(self.priority_chip)
        layout.addLayout(heading)
        layout.addWidget(self.activity)
        return panel

    def _activity_priority_menu(self, point):
        # Resolve the row before opening the menu. New decodes insert rows at the top.
        item = self.activity.item(self.activity.rowAt(point.y()), 3)
        parsed = parse_ft8_message(item.text()) if item else None
        if not parsed or not parsed.sender or parsed.sender == self._settings.local_callsign.upper():
            return
        station = parsed.sender
        menu = QMenu(self.activity)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        label = "Retirer · {}" if station in self._priority_calls else "Priorité temporaire · {}"
        action = menu.addAction(self.language(label, station))
        action.triggered.connect(lambda: self.priority_requested.emit(station))
        menu.popup(self.activity.viewport().mapToGlobal(point))

    def _manage_priorities(self):
        if len(self._priority_calls) <= 1:
            self.priority_requested.emit("")
            return
        menu = QMenu(self.priority_chip)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for call in self._priority_calls:
            action = menu.addAction(self.language("Retirer · {}", call))
            action.triggered.connect(lambda checked=False, station=call: self.priority_requested.emit(station))
        menu.addSeparator()
        menu.addAction(self.language("Tout retirer")).triggered.connect(lambda: self.priority_requested.emit(""))
        menu.popup(self.priority_chip.mapToGlobal(self.priority_chip.rect().bottomLeft()))

    def _show_session_actions(self, priority, stopping):
        calls = (priority,) if isinstance(priority, str) and priority else tuple(priority)
        self._priority_calls = calls
        self.priority_chip.setVisible(bool(calls))
        if len(calls) > 1:
            self.priority_chip.setText(self.language("Priorités · {} +{} ▾", calls[0], len(calls) - 1))
            self.priority_chip.setToolTip(" → ".join(calls))
        elif calls:
            self.priority_chip.setText(self.language("Priorité · {}  ×", calls[0]))
            self.priority_chip.setToolTip(self.language("Retirer la priorité temporaire"))
        self.stop_after_button.setChecked(bool(stopping))
        self.stop_after_button.setText(self.language("Annuler l’arrêt" if stopping else "Arrêter après ce QSO"))
        self.stop_after_button.setToolTip(self.language(
            "Finir le contact puis désarmer. Sans QSO, désarmer maintenant." if not stopping
            else "Arrêt prévu après le QSO. Cliquer pour continuer le trafic."
        ))

    def _rare_worked_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 7, 0, 0)
        layout.setSpacing(6)
        label = QLabel("STATIONS RARES")
        label.setObjectName("panelTitle")
        label.setIndent(12)
        self.rare_worked_summary = QLabel("Aucune station rare reçue par MQTT.")
        self.rare_worked_summary.setWordWrap(True)
        self.rare_worked_summary.setObjectName("rareSummary")
        self.rare_worked = QTableWidget(0, 4)
        self.rare_worked.setHorizontalHeaderLabels(["UTC", "CALL", "BANDE", "ÉTAT"])
        self.rare_worked.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rare_worked.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rare_worked.verticalHeader().hide()
        rare_header = self.rare_worked.horizontalHeader()
        self.rare_worked.horizontalHeaderItem(1).setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        rare_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        rare_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        rare_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        rare_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._rare_worked_rows: dict[tuple[str, str], int] = {}
        # Candidate events remain handled in the background for status messages,
        # so replacing the visual panel cannot affect radio-control behavior.
        self.pending_direct_label = QLabel()
        self._pending_direct_stations: set[str] = set()
        self.candidates = QTableWidget(0, 5)
        self.candidates.setHorizontalHeaderLabels(["CALL", "SNR", "DXCC", "CONT", "SCORE"])
        self.candidates.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.candidates.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.candidates.verticalHeader().hide()
        candidate_header = self.candidates.horizontalHeader()
        for column in range(5):
            candidate_header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.candidates.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        ignore = QAction(self.candidates)
        ignore.triggered.connect(self._ignore_selected)
        blacklist = QAction(self.candidates)
        blacklist.triggered.connect(self._blacklist_selected)
        self.candidates.addAction(ignore)
        self.candidates.addAction(blacklist)
        layout.addWidget(label)
        self.pending_direct_label.setWordWrap(True)
        self.pending_direct_label.hide()
        layout.addWidget(self.pending_direct_label)
        layout.addWidget(self.rare_worked)
        layout.addWidget(self.rare_worked_summary)
        return panel

    def _translate_activity(self):
        ignore, blacklist = self.candidates.actions()
        ignore.setText(self.language("Ignorer pendant {} min", self._settings.ignore_minutes))
        blacklist.setText(self.language("Ajouter à la liste noire"))
        self._update_pending_direct_label()
        self.session_map_button.setText(self.language("Carte QSO · {}", len(self._session_qso_points)))
        for row in range(self.rare_worked.rowCount()):
            item = self.rare_worked.item(row, 3)
            if item:
                item.setText(self.language(item.data(Qt.ItemDataRole.UserRole)))
        if self.rare_worked.rowCount():
            self._update_rare_summary()

    def _toggle_diagnostics(self, expanded: bool) -> None:
        self.show_details.setText(self.language("Décisions  −" if expanded else "Décisions  +"))
        self.session_diagnostics.setVisible(expanded)
        self.session_diagnostic_log.setVisible(expanded)
        self._fit_session_details()

    def _fit_session_details(self) -> None:
        # On short screens give the log the table area instead of showing clipped rows.
        compact = self.height() < 630 and self.show_details.isChecked()
        self.activity_splitter.setVisible(not compact)
        self.session_diagnostic_log.setMaximumHeight(16777215 if compact else 59)

    def _show_session_diagnostics(self, snapshot: dict[str, object]) -> None:
        self._last_session = snapshot
        self.cq_panel.show_session(snapshot)
        selected = int(snapshot.get("candidates_selected", 0))
        sent = int(snapshot.get("replies_sent", 0))
        completed = int(snapshot.get("qso_completed", 0))
        refused = int(snapshot.get("candidates_refused", 0))
        busy = int(snapshot.get("stations_busy", 0))
        local_rejections = int(snapshot.get("local_rejections", 0))
        failures = int(snapshot.get("control_failures", 0))
        auto_watchdog = int(snapshot.get("autopilot_watchdogs", 0))
        wsjtx_watchdog = int(snapshot.get("wsjtx_watchdogs", 0))
        success_rate = snapshot.get("reply_success_percent")
        success_text = "—" if success_rate is None else f"{int(success_rate)} %"
        for metric, value in zip(self.metrics, (selected, sent, completed, success_text)):
            metric.setText(str(value))
        if "waiting" in snapshot:
            self._show_waiting(snapshot["waiting"])
        summary = self.language(
            "Écartées {} (occupées {})  ·  Refus WSJT-X {}  ·  Échecs {}  ·  Watchdogs AutoPilot {} / WSJT-X {}",
            refused, busy, local_rejections, failures, auto_watchdog, wsjtx_watchdog,
        )
        if snapshot.get("report_count"):
            sent_db, received_db = snapshot["last_reports"]
            summary += "\n" + self.language(
                "Derniers reports {} / {} dB (envoyé / reçu) · Médiane reçu − envoyé {} dB · {} paires",
                f"{sent_db:+d}", f"{received_db:+d}", f"{snapshot['report_delta']:+g}", snapshot["report_count"],
            )
        if snapshot.get("cq"):
            notice, audio = snapshot["cq"]
            summary += "  ·  " + self.language(notice, audio)
        if snapshot.get("tx_wait"):
            summary = self._tx_summary(snapshot) + "\n" + summary
        self.session_diagnostics.setText(summary)
        recent = snapshot.get("recent", ())
        if isinstance(recent, (tuple, list)):
            lines = []
            for item in recent[:3]:
                station, sep, decision = str(item).partition(" · ")
                lines.append(station + sep + self.language(decision) if sep else self.language.message(station))
            rejected = self._refusal_lines(snapshot)
            self.session_diagnostic_log.setPlainText("\n".join(rejected + lines))

    def _tx_summary(self, snapshot):
        tr = self.language
        modes = {"cq": "CQ", "mix": "MIX", "alternate": "Alterner CQ et réponses", "dx": "Chasse DX"}
        parts = [tr(modes.get(snapshot.get("tx_mode"), "Réponses")), tr(snapshot.get("tx_wait", ""))]
        if trace := snapshot.get("tx_trace"):
            at, call, step, refusal, enabled, ptt = trace
            parts.extend((f"{at} UTC · {call}", tr(step)))
            if refusal:
                parts.append(tr.reason(refusal))
            elif enabled:
                parts.append(tr("Enable Tx observé"))
            parts.append(f"PTT {ptt}")
        if count := snapshot.get("tx_incidents"):
            parts.append(tr("Incidents TX dans le diagnostic · {}", count))
        return " · ".join(parts)

    def _refusal_lines(self, snapshot):
        return [self.language("Station écartée · {} · {}", call or "—", self.language.reason(reason))
                for call, reason in snapshot.get("refusals", ())[:3]]

    def _add_rare_station_worked(self, callsign: str, band: str) -> None:
        key = (callsign.upper(), band.lower())
        row = self._rare_worked_rows.get(key)
        if row is None:
            row = self.rare_worked.rowCount()
            self.rare_worked.insertRow(row)
            self._rare_worked_rows[key] = row
        for column, value in enumerate((datetime.now().strftime("%H:%M"), callsign.upper(), band, "TRAVAILLÉ")):
            self._set_rare_cell(row, column, value)
        self._update_rare_summary()

    def _add_rare_mqtt_spot(self, spot) -> None:
        callsign = str(getattr(spot, "callsign", "")).strip().upper()
        band = str(getattr(spot, "band", "")).strip().lower()
        observed_at = getattr(spot, "observed_at", None)
        if not callsign or not band:
            return
        key = (callsign, band)
        row = self._rare_worked_rows.get(key)
        if row is None:
            row = self.rare_worked.rowCount()
            self.rare_worked.insertRow(row)
            self._rare_worked_rows[key] = row
        timestamp = observed_at.strftime("%H:%M") if isinstance(observed_at, datetime) else datetime.now().strftime("%H:%M")
        state = self.rare_worked.item(row, 3)
        status = "TRAVAILLÉ" if state is not None and state.data(Qt.ItemDataRole.UserRole) == "TRAVAILLÉ" else "VU MQTT"
        for column, value in enumerate((timestamp, callsign, band, status)):
            self._set_rare_cell(row, column, value)
        self._update_rare_summary()

    def _add_unconfirmed_dxcc_mqtt_spot(self, spot) -> None:
        """Show one accepted DXCC discovery without exposing the raw MQTT firehose."""
        callsign = str(getattr(spot, "callsign", "")).strip().upper()
        band = str(getattr(spot, "band", "")).strip().lower()
        observed_at = getattr(spot, "observed_at", None)
        if not callsign or not band:
            return
        key = (callsign, band)
        row = self._rare_worked_rows.get(key)
        if row is None:
            row = self.rare_worked.rowCount()
            self.rare_worked.insertRow(row)
            self._rare_worked_rows[key] = row
        timestamp = observed_at.strftime("%H:%M") if isinstance(observed_at, datetime) else datetime.now().strftime("%H:%M")
        state = self.rare_worked.item(row, 3)
        status = "TRAVAILLÉ" if state is not None and state.data(Qt.ItemDataRole.UserRole) == "TRAVAILLÉ" else "DXCC MQTT"
        for column, value in enumerate((timestamp, callsign, band, status)):
            self._set_rare_cell(row, column, value)
        self._update_rare_summary()

    def _set_rare_cell(self, row: int, column: int, value: str) -> None:
        item = QTableWidgetItem(value)
        if column != 1:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if column == 3:
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setText(self.language(value))
            item.setForeground(QColor({"TRAVAILLÉ": LIME, "VU MQTT": ICE}.get(value, MINT)))
        elif column == 0:
            item.setForeground(QColor("#a9bace"))
        self.rare_worked.setItem(row, column, item)

    def _update_rare_summary(self) -> None:
        seen = self.rare_worked.rowCount()
        rare_seen = sum(
            1
            for row in range(seen)
            if (item := self.rare_worked.item(row, 3)) is not None and item.data(Qt.ItemDataRole.UserRole) == "VU MQTT"
        )
        dxcc_seen = sum(
            1
            for row in range(seen)
            if (item := self.rare_worked.item(row, 3)) is not None and item.data(Qt.ItemDataRole.UserRole) == "DXCC MQTT"
        )
        worked = sum(
            1
            for row in range(seen)
            if (item := self.rare_worked.item(row, 3)) is not None and item.data(Qt.ItemDataRole.UserRole) == "TRAVAILLÉ"
        )
        self.rare_worked_summary.setText(
            self.language("MQTT  {} rares  ·  {} DXCC à confirmer  ·  {} QSO", rare_seen, dxcc_seen, worked)
        )

    def _show_decode_reason(self, item: QTableWidgetItem) -> None:
        self.statusBar().showMessage(item.toolTip(), 8000)

    def _add_activity(self, row: ActivityRow) -> None:
        target = 0
        self.decode_scale.add(row)
        self.activity.insertRow(target)
        label, detail = row.feedback
        reason = self.language(label, self.language.reason(detail)) if detail else self.language(label)
        if row.disarmed:
            reason = self.language("Désarmé au décodage · {}", reason)
        values = [
            row.observed_at.strftime("%H:%M:%S"),
            f"{row.snr:+d}",
            str(row.delta_frequency),
            row.message,
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column < 3:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                color = "#a9bace"
                if column == 1:
                    color = snr_color(row.snr)
                item.setForeground(QColor(color))
            elif row.message.startswith("CQ "):
                item.setForeground(QColor(MINT))
            elif self._settings.local_callsign and row.message.split(" ", 1)[0] == self._settings.local_callsign:
                item.setForeground(QColor(LIME))
            item.setToolTip(reason)
            self.activity.setItem(target, column, item)
        while self.activity.rowCount() > 250:
            self.activity.removeRow(self.activity.rowCount() - 1)
        parsed = parse_ft8_message(row.message)
        self.mobile_decodes.appendleft([
            values[0], row.snr, row.delta_frequency, row.message[:100], parsed.sender if parsed else "",
        ])
        if parsed is not None and row.live_band:
            self.hunt_panel.note_local_decode(parsed.sender, row.observed_at, row.live_band)

    def _handle_engine_event(self, event: EngineEvent) -> None:
        if event.kind is EngineEventKind.PENDING_DIRECT_ADDED:
            self._pending_direct_stations.add(event.station)
            self._update_pending_direct_label()
            self.statusBar().showMessage(self.language("Appel direct en attente · {}", event.station), 5000)
        elif event.kind is EngineEventKind.PENDING_DIRECT_REMOVED:
            if event.reason != "selected":
                reason = {"TTL_EXPIRED": "délai dépassé", "CONTEXT_CHANGED": "bande ou mode changé",
                          "CLEAR": "décodages effacés"}.get(event.reason, "filtre actif")
                self.statusBar().showMessage(self.language("Appel retiré · {} · {}", event.station, self.language(reason)), 5000)
            self._pending_direct_stations.discard(event.station)
            self._update_pending_direct_label()
        row = CandidateRow.from_engine_event(event)
        if event.kind is EngineEventKind.CANDIDATE_REFUSED:
            self.statusBar().showMessage(self.language("Station écartée · {} · {}", event.station or "-", self.language.reason(event.reason)), 5000)
            return
        if row is None:
            return
        if event.kind is EngineEventKind.CANDIDATE_ADDED:
            self.statusBar().show_candidate(row.station, row.kind)
        target = self._candidate_rows.get(row.station)
        if target is None:
            target = self.candidates.rowCount()
            self.candidates.insertRow(target)
            self._candidate_rows[row.station] = target
        values = [
            row.station,
            f"{row.snr:+d}",
            row.dxcc,
            row.continent,
            str(row.score),
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if event.kind is EngineEventKind.CANDIDATE_SELECTED:
                item.setBackground(QColor("#173f37"))
            self.candidates.setItem(target, column, item)
        if event.kind is EngineEventKind.CANDIDATE_SELECTED:
            self.statusBar().showMessage(self.language("Station sélectionnée · {} · {}", row.station, self.language.score(row.score_detail)), 8000)

    def _show_waiting(self, entries):
        self._pending_direct_stations = {row[0] for row in entries}
        self._update_pending_direct_label()
        if entries:
            rows = [f"{call} · {band} · {age} s" + (self.language(" · nouveau décodage requis") if stale else "")
                    for call, age, band, stale in entries]
            self.pending_direct_label.setText(self.language("Appels directs en attente · {}", len(rows)) + "\n" + rows[0])
            self.pending_direct_label.setToolTip("\n".join(rows))

    def _update_pending_direct_label(self) -> None:
        count = len(self._pending_direct_stations)
        self.pending_direct_label.setVisible(bool(count))
        next_station = next(iter(sorted(self._pending_direct_stations)), "-")
        suffix = self.language("  ·  Suivante {}", next_station) if count else ""
        self.pending_direct_label.setText(self.language("Appels directs en attente · {}", count) + suffix)

    def _show_connection(self, connected: bool) -> None:
        self.connection.setText(self.language("WSJT-X connecté" if connected else "WSJT-X hors ligne"))
        if not connected:
            self.hunt_panel.clear_local()
            self._ap1_available = False
            if self._last_adaptive is not None:
                self._last_adaptive = dict(self._last_adaptive, wsjtx_revision=None, ap1_available=False)
            self._show_ap1_revision(None)
            self._dial_known = False
            if self._start_wait.isActive():
                self._cancel_start_wait()
            self.decode_scale.clear()
            self.mobile_decodes.clear()
            self.frequency.setText("— MHz")
            self.mode.setText("—")
            self._display_tx_state("—")
        self.statusBar().showMessage("Liaison UDP établie" if connected else "En attente de la liaison UDP avec WSJT-X")
        self.connection.setProperty("online", connected)
        self.use_bundle.setEnabled(self._can_choose_bundle())
        self.connection.style().unpolish(self.connection)
        self.connection.style().polish(self.connection)

    def _show_armed(self, armed: bool) -> None:
        if self._armed != armed:
            LOGGER.warning("[GUI] ARM state divergence backend_armed=%s ui_armed=%s; resynchronizing", armed, self._armed)
        changed = self._armed != armed
        self._armed = armed
        if changed:
            if not armed:
                self._populate_start_bands()
            self._update_reply_mode_summary()
        if armed:
            self._start_wait.stop()
        waiting = self._start_wait.isActive()
        self.use_bundle.setEnabled(self._can_choose_bundle())
        self.cq_panel.set_locked(armed or waiting)
        self.start_band.setEnabled(not armed and not waiting)
        self.start_row.setVisible(not armed)
        self.stop_after_button.setVisible(armed)
        if not armed:
            self.stop_after_button.setChecked(False)
        self.arm_button.setText(self.language("DÉSARMER" if armed else "ARMER"))
        self.arm_button.setToolTip(self.language("Désarmer et demander l’arrêt TX (F12)" if armed else "Autoriser le contrôle de WSJT-X après confirmation"))
        if waiting:
            self.arm_button.setText(self.language("Annuler"))
            self.arm_button.setToolTip(self.language("En attente de la fréquence WSJT-X"))
        measuring = self._mobile_measuring()
        if measuring:
            self.arm_button.setText(self.language("ARRÊT TX"))
            self.arm_button.setToolTip(self.language("Interrompre la mesure ROS Android"))
            self.start_band.setEnabled(False)
            self.cq_panel.set_locked(True)
        self.arm_button.setProperty("armed", armed or measuring)
        self.arm_button.style().unpolish(self.arm_button)
        self.arm_button.style().polish(self.arm_button)
        self._update_swr_reset_button()
        LOGGER.info("[GUI] ARM state update armed=%s", armed)
        LOGGER.info("[GUI] control state backend_armed=%s ui_armed=%s", armed, self._armed)

    def _show_swr_safety_notification(self, message: str) -> None:
        Prompt.critical(
            self,
            "Protection SWR — AutoPilot désarmé",
            "AutoPilot a arrêté l’émission et s’est désarmé.\n\n"
            f"{message}\n\n"
            "Vérifiez l’antenne et l’accord avant de réarmer.",
        )

    def _display_tx_state(self, state: str) -> None:
        if state == self.tx_state.property("state"):
            return
        self.tx_state.setText(self.language("TX prêt" if state == "TX ENABLED" else state))
        self.tx_state.setProperty("state", state)
        self.use_bundle.setEnabled(self._can_choose_bundle())
        self.tx_state.style().unpolish(self.tx_state)
        self.tx_state.style().polish(self.tx_state)

    def _show_status(self, status: StatusView) -> None:
        if self.frequency.text() != status.frequency or self.mode.text() != status.mode:
            self.hunt_panel.clear_local()
            self.decode_scale.clear()
            self.mobile_decodes.clear()
        self.frequency.setText(status.frequency)
        self.mode.setText(status.mode)
        self._display_tx_state(status.tx_state)
        self._local_grid = status.local_grid
        self._refresh_session_qso_map()
        self._dial_known = status.dial_known
        if self._start_wait.isActive() and (self._dial_known or status.tx_state != "RX"):
            self._cancel_start_wait()
            if status.tx_state == "RX" and not self._armed:
                self._toggle_arm()
            else:
                self._link_notice("Émission active ou activée. Coupe Enable Tx dans WSJT-X et attends la réception.")

    def _add_session_qso_map_point(self, point: object) -> None:
        if not isinstance(point, SessionQsoMapPoint):
            return
        self._session_qso_points.append(point)
        self.session_map_button.setText(self.language("Carte QSO · {}", len(self._session_qso_points)))
        self._refresh_session_qso_map()

    def _show_session_qso_map(self) -> None:
        if self._session_map_dialog is None:
            self._session_map_dialog = SessionQsoMapDialog(self)
        self._refresh_session_qso_map()
        self._session_map_dialog.show()
        self._session_map_dialog.raise_()
        self._session_map_dialog.activateWindow()

    def _refresh_session_qso_map(self) -> None:
        if self._session_map_dialog is not None:
            self._session_map_dialog.set_snapshot(self._local_grid, tuple(self._session_qso_points))

