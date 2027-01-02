"""Review and restore saved ALC profiles without touching the live radio."""
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidgetItem

from wsjtx_autopilot.config.settings import ftx1_power_levels
from wsjtx_autopilot.ftx1 import FTX1_BANDS, MAX_ATT_DEVIATION

from .operating_tools import table
from .settings_pages import hint
from .station_tools import ToolDialog
from .window_frame import Prompt


class ProfilesDialog(ToolDialog):
    restore_requested = Signal(str, int)
    reset_requested = Signal()

    def __init__(self, parent, worker):
        super().__init__(parent, "Profils ALC", (780, 500))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.profiles = parent._settings.ftx1_band_profiles
        self.armed = parent._armed
        self.pending = False
        self.body.addWidget(hint("La référence est le dernier niveau validé en émission. Restaurer modifie le profil au prochain chargement, sans toucher au niveau actuel de WSJT-X."))
        self.table = table(self)
        self.table.setSelectionMode(self.table.SelectionMode.SingleSelection)
        self.table.setColumnCount(5)
        for column in range(4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setVerticalScrollMode(self.table.ScrollMode.ScrollPerPixel)
        self.body.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        self.body.addWidget(self.status)
        actions = QHBoxLayout()
        self.reset = QPushButton("Effacer les profils ALC")
        self.restore = QPushButton("Restaurer la bande sélectionnée")
        for button in (self.reset, self.restore):
            button.setAutoDefault(False)
        actions.addWidget(self.reset)
        actions.addStretch()
        actions.addWidget(self.restore)
        self.body.addLayout(actions)
        self.footer()
        self.restore.clicked.connect(self.confirm_restore)
        self.reset.clicked.connect(self.confirm_reset)
        self.table.itemSelectionChanged.connect(self.selection)
        self.restore_requested.connect(worker.restore_profile)
        self.reset_requested.connect(worker.reset_all_ftx1_band_profiles)
        worker.ftx1_band_profiles_changed.connect(self.refresh)
        worker.armed_changed.connect(self.arm_state)
        worker.profile_result.connect(self.result)
        self.language.changed.connect(self.render)
        self.render()

    @Slot(bool)
    def arm_state(self, armed):
        if self.armed != armed:
            self.armed = armed
            self.selection()

    @Slot(object)
    def refresh(self, profiles):
        self.profiles = profiles
        self.render()

    def selected(self):
        items = self.table.selectedItems()
        return items[0].text() if items else ""

    def render(self):
        self.language.apply(self)
        selected = self.selected()
        self.table.setHorizontalHeaderLabels([self.language(label) for label in
                                             ("Bande", "ATT mémorisée", "ATT validée", "État", "ATT par consigne FT8")])
        self.table.horizontalHeaderItem(4).setToolTip(self.language(
            "Les niveaux à {} crans ou plus de la référence sont ignorés.", MAX_ATT_DEVIATION,
        ))
        self.table.setRowCount(0)
        for band in FTX1_BANDS:
            if band not in self.profiles:
                continue
            profile = self.profiles[band]
            value, ref = profile["tx_audio_attenuation"], profile.get("validated_attenuation")
            state = self.language("Non validé" if ref is None else "Validé" if ref == value else "À vérifier")
            if (protected := profile.get("protective_attenuation")) is not None:
                state += "\n" + self.language("Protection mémorisée · ATT {}", protected)
            levels = []
            for watts, att in sorted(ftx1_power_levels(profile).items()):
                ignored = ref is not None and abs(att - ref) >= MAX_ATT_DEVIATION
                levels.append(f"{watts} W → {att}" + (self.language(" · ignorée") if ignored else ""))
            row = self.table.rowCount()
            self.table.insertRow(row)
            for column, item in enumerate((band, value, ref if ref is not None else "—", state, "\n".join(levels) or "—")):
                cell = QTableWidgetItem(str(item))
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, cell)
            if band == selected:
                self.table.selectRow(row)
        self.table.resizeRowsToContents()
        self.selection()

    def selection(self):
        profile = self.profiles.get(self.selected(), {})
        ref = profile.get("validated_attenuation")
        idle = not self.armed and not self.pending
        self.restore.setEnabled(idle and ref is not None and ref != profile.get("tx_audio_attenuation"))
        self.reset.setEnabled(idle and bool(self.profiles))
        if self.armed:
            text = "Désarmer et attendre la réception"
        elif self.restore.isEnabled():
            self.status.setText(self.language("Restaurer {} de {} à {} ?", self.selected(), profile["tx_audio_attenuation"], ref))
            return
        elif profile.get("protective_attenuation") is not None or ftx1_power_levels(profile):
            text = "Le niveau de départ dépend de la consigne et des protections actives."
        elif not self.profiles:
            text = "Sans profil"
        else:
            text = "Sélectionnez une bande avec une référence différente du réglage mémorisé."
        self.status.setText(self.language(text))

    def approved(self, message):
        buttons = QMessageBox.StandardButton
        return Prompt.question(self, "Profils ALC", message, buttons.Yes | buttons.Cancel, buttons.Cancel) == buttons.Yes

    def confirm_restore(self):
        band = self.selected()
        profile = self.profiles.get(band, {})
        ref = profile.get("validated_attenuation")
        if not self.restore.isEnabled() or ref is None:
            return
        message = self.language("Restaurer {} de {} à {} ?", band, profile["tx_audio_attenuation"], ref)
        if self.approved(message) and not self.armed and self.profiles.get(band) == profile:
            self.pending = True
            self.selection()
            self.restore_requested.emit(band, ref)

    def confirm_reset(self):
        if self.reset.isEnabled() and self.approved(self.language("Effacer tous les profils et leurs références validées ?")):
            self.pending = True
            self.selection()
            self.reset_requested.emit()

    @Slot(bool)
    def result(self, ok):
        self.pending = False
        self.selection()
        self.status.setText(self.language("Profils mis à jour" if ok else "Opération refusée. Vérifiez la réception et les profils."))
