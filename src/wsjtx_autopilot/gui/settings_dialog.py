"""Application settings dialog."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wsjtx_autopilot.config import ActivityPolicy, DirectCallPolicy, UserSettings
from wsjtx_autopilot.config.windows import valid_window
from wsjtx_autopilot.engine.scoring import valid_exclusion
from wsjtx_autopilot.logbooks import validate as validate_logbooks

from .instruments import symbol
from .language import Language
from .settings_pages import PREFERENCES_STYLE, hint, normalized
from .settings_tabs import SettingsTabsMixin
from .settings_widgets import _csv_set
from .window_frame import Prompt, WindowBar


class SettingsSearch(QLineEdit):
    def keyPressEvent(self, event):
        # A QDialogButtonBox can promote Save to the default when shown.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.returnPressed.emit()
            event.accept()
        elif event.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
            event.accept()
        else:
            super().keyPressEvent(event)


class SettingsDialog(QDialog, SettingsTabsMixin):
    settings_applied = Signal(object)
    restore_check = Signal()

    def __init__(self, settings: UserSettings, parent: QWidget | None = None, ap1_available: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle("Préférences · AutoPilot")
        self.language = getattr(parent, "language", None) or Language()
        self.title_bar = WindowBar(self, caption="Préférences")
        self.setObjectName("preferences")
        self.setStyleSheet(PREFERENCES_STYLE)
        available = self._available_size(parent)
        self.setMinimumSize(min(650, available.width()), min(450, available.height()))
        self.resize(self._size_for_available_geometry(available))
        self._settings = settings
        self._restore_candidate = None
        if worker := getattr(parent, "_worker", None):
            self.restore_check.connect(worker.check_restore_ready)
            worker.restore_ready.connect(self._finish_restore)
        self._ap1_available = ap1_available
        self.pages = {
            "station": self._station_tab(),
            "reply": self._reply_tab(),
            "bands": self._bands_tab(),
            "radio": self._radio_tab(),
            "journal": self._journal_tab(),
        }
        self.search = SettingsSearch()
        self.search.setPlaceholderText("Rechercher…")
        self.search.setAccessibleName("Rechercher un réglage")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Rechercher dans toutes les rubriques (Ctrl+F)")
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._focus_search)
        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.navigation.setAccessibleName("Rubriques")
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.navigation.setFixedWidth(164)
        self.search.setFixedWidth(164)
        self.stack = QStackedWidget()
        self.heading = QLabel()
        self.heading.setObjectName("pageTitle")
        for key, page in self.pages.items():
            self.navigation.addItem(QListWidgetItem(symbol(key), page.name))
            self.stack.addWidget(page)
            for section in page.sections:
                section.build_index()
        self.empty = hint("Essaie un autre mot, par exemple « bande », « SWR » ou « LoTW ».")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.stack.addWidget(self.empty)
        self.navigation.currentRowChanged.connect(self._display)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self.navigation.setFocus)
        self.navigation.setCurrentRow(0)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        for kind, title in (("Apply", "Appliquer"), ("Ok", "Enregistrer"), ("Cancel", "Annuler")):
            button = self.buttons.button(getattr(QDialogButtonBox.StandardButton, kind))
            button.setText(title)
            if kind == "Ok":
                button.setObjectName("save")
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self._apply)
        root = QVBoxLayout(self)
        root.setMenuBar(self.title_bar)
        root.setContentsMargins(18, 12, 10, 14)
        root.setSpacing(12)
        columns = QHBoxLayout()
        columns.setSpacing(18)
        left = QVBoxLayout()
        left.addWidget(self.search)
        left.addWidget(self.navigation, 1)
        columns.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(self.heading)
        right.addWidget(self.stack, 1)
        columns.addLayout(right, 1)
        root.addLayout(columns, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 10, 0)
        self.notice = hint("Les changements techniques redémarrent AutoPilot désarmé.")
        footer.addWidget(self.notice, 1)
        footer.addWidget(self.buttons)
        root.addLayout(footer)
        self._initial = self._values()
        self.language.changed.connect(self._translate)
        self._translate()

    def _translate(self):
        self.language.apply(self)
        self.rotation_windows.start.setAccessibleName(self.language("Début UTC"))
        self.rotation_windows.end.setAccessibleName(self.language("Fin UTC"))
        self._logbook_status()
        # An unknown Hamlib ID uses a generated caption. Preserve any model search in progress.
        index = self.hamlib_radio.findData(self._settings.hamlib_rig_model)
        if index >= 0:
            label = self.hamlib_radio.itemText(index)
            if label in {f"Modèle Hamlib {self._settings.hamlib_rig_model}", f"Hamlib model {self._settings.hamlib_rig_model}"}:
                current = self.hamlib_radio.currentText()
                self.hamlib_radio.setItemText(index, self.language("Modèle Hamlib {}", self._settings.hamlib_rig_model))
                if self.hamlib_radio.currentIndex() == index and current != label:
                    self.hamlib_radio.setEditText(current)
        for row, page in enumerate(self.pages.values()):
            self.navigation.item(row).setText(self.language(page.name))
            for section in page.sections:
                if section.toggle:
                    section.title = self.language(section.title)
                    section.toggle.setText(("−   " if section.toggle.isChecked() else "+   ") + section.title)
                section.build_index()
        self._filter(self.search.text())

    @staticmethod
    def _available_size(parent: QWidget | None) -> QSize:
        screen = parent.screen() if parent is not None and parent.screen() is not None else QGuiApplication.primaryScreen()
        return screen.availableGeometry().size() if screen is not None else QSize(860, 680)

    @staticmethod
    def _size_for_available_geometry(available: QSize) -> QSize:
        return QSize(min(860, available.width()), min(680, available.height()))

    def preview(self) -> None:
        """Show the real controls without any station, storage or export actions."""
        self.setWindowTitle("Aperçu des préférences · AutoPilot")
        self.buttons.setStandardButtons(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Fermer")
        self.setup_button.setEnabled(False)
        self.traffic_profiles_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.backup_button.setEnabled(False)
        self.restore_button.setEnabled(False)
        self.diagnostic_button.setEnabled(False)
        self.history_button.setEnabled(False)
        self.catch_up_button.setEnabled(False)
        self.notice.setText("Aperçu hors connexion. Aucun changement ne sera enregistré.")
        self.show_page("bands")
        self._translate()

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def show_page(self, name: str) -> None:
        self.search.clear()
        self.navigation.setCurrentRow(self.stack.indexOf(self.pages[name]))

    def _display(self, row: int) -> None:
        if row < 0:
            self.stack.setCurrentWidget(self.empty)
            self.heading.setText(self.language("Aucun réglage trouvé"))
            return
        self.stack.setCurrentIndex(row)
        self.heading.setText(self.language(self.stack.currentWidget().title))

    def _filter(self, text: str) -> None:
        self._show_wave_fields()
        terms = normalized(text).split()
        visible = []
        current = self.navigation.currentRow()
        for row, page in enumerate(self.pages.values()):
            words = normalized(page.title + " " + self.language(page.title))
            matches = [section.filter(terms, words) for section in page.sections]
            self.navigation.item(row).setHidden(not any(matches))
            if any(matches):
                visible.append(row)
            page.verticalScrollBar().setValue(0)
        target = current if current in visible else next(iter(visible), -1)
        self.navigation.setCurrentRow(target)
        self._display(target)

    def _selected_bands(self):
        order = dict.fromkeys([*self._settings.allowed_auto_hop_bands, *self.auto_band_checkboxes])
        return [band for band in order if self.auto_band_checkboxes[band].isChecked()]

    def _values(self) -> dict:
        minimum_snr = None if self.minimum_snr.value() == -51 else self.minimum_snr.value()
        rare_tracking = (
            self.special_call_priority.isChecked()
            or self.rare_stations_only.isChecked()
            or self.unconfirmed_dxcc_only.isChecked()
        )
        return dict(
            local_callsign=self.callsign.text(),
            bind_address=self.bind_address.text(),
            udp_port=self.udp_port.value(),
            preferred_continents=_csv_set(self.continents.text()),
            preferred_dxcc=_csv_set(self.dxcc.text()),
            direct_call_policy=DirectCallPolicy(self.direct_policy.currentData()),
            allow_direct_call_dupes=self.dupe_policy.currentData() == "direct",
            allow_dupes=self.dupe_policy.currentData() == "all",
            exclude_previously_worked_calls=self.exclude_worked_history.isChecked(),
            minimum_snr=minimum_snr,
            favor_strong_signals=self.strong_signals.isChecked(),
            pota_policy=ActivityPolicy(self.pota_policy.currentData()),
            sota_policy=ActivityPolicy(self.sota_policy.currentData()),
            qrp_policy=ActivityPolicy(self.qrp_policy.currentData()),
            pskreporter_mqtt_enabled=rare_tracking,
            prioritize_special_calls_in_reply=self.special_call_priority.isChecked(),
            rare_stations_only=self.rare_stations_only.isChecked(),
            prioritize_favorable_path_in_reply=self.favorable_path_priority.isChecked(),
            respond_to_cq_dx=self.respond_cq_dx.isChecked(),
            selection_strategy=self.strategy.currentData(),
            minimum_distance_km=self.min_km.value(),
            do_not_call=_csv_set(self.do_not_call.text()),
            ignore_incoming=_csv_set(self.ignore_incoming.text()),
            blacklist=_csv_set(self.blacklist.text()),
            ignore_minutes=self.ignore_minutes.value(),
            cty_dat_path=self.cty_path.text().strip() or None,
            wsjtx_log_path=self.adif_path.text().strip() or None,
            launch_wsjtx_with_autopilot=self.manage_wsjtx.isChecked(),
            wsjtx_executable_path=self.wsjtx_executable_path.text().strip(),
            sync_adif_on_startup=self.sync_adif.isChecked(),
            pending_direct_ttl_seconds=float(self.direct_age.value()),
            max_call_repeats=self.call_repeats.value(),
            max_exchange_repeats=self.exchange_repeats.value(),
            max_no_progress_periods=self.max_no_progress.value(),
            max_final_retries=self.max_final_retries.value(),
            adaptive_operation_enabled=self.adaptive_enabled.isChecked(),
            adaptive_parity_enabled=self.adaptive_parity.isChecked(),
            adaptive_opportunity_quiet_minutes=float(self.opportunity_quiet.value()),
            automatic_band_hopping_enabled=self.band_mode.currentData() in ("auto", "both"),
            allowed_auto_hop_bands=self._selected_bands(),
            minimum_band_dwell_minutes=float(self.band_dwell.value()),
            maximum_band_dwell_minutes=float(self.maximum_band_dwell.value()),
            forced_band_hopping_enabled=self.band_mode.currentData() in ("timed", "both"),
            forced_band_hop_bands=[value.strip().lower() for value in self.forced_band_bands.text().split(",") if value.strip()],
            rotation_windows=self.rotation_windows.values(),
            forced_band_hop_interval_minutes=float(self.forced_band_interval.value()),
            forced_band_hop_settle_seconds=float(self.forced_band_settle.value()),
            ftx1_cat2_enabled=self.ftx1_cat2_enabled.isChecked(),
            ftx1_cat2_port=self.ftx1_cat2_port.text(),
            ftx1_cat2_baudrate=self.ftx1_cat2_baudrate.value(),
            ftx1_cat2_timeout_seconds=self.ftx1_cat2_timeout.value() / 1000,
            hamlib_rig_model=int(self.hamlib_radio.currentData() or self._settings.hamlib_rig_model),
            ftx1_alc_control_enabled=self.ftx1_alc_control.isChecked(),
            ftx1_swr_protection_enabled=self.ftx1_swr_protection.isChecked(),
            ftx1_swr_limit=self.ftx1_swr_limit.value(),
            ftx1_tuner_path=self.ftx1_tuner_path.currentData(),
            atu100_tune_on_band_change=self.atu100_automatic_tune.isChecked(),
            ftx1_auto_apply_band_profiles=self.ftx1_auto_apply_band_profiles.isChecked(),
            learn_band_activity=self.learn_band_activity.isChecked(),
            propagation_band_filter_enabled=self.ftx1_propagation_filter.isChecked(),
            propagation_min_decodes_to_keep=self.ftx1_propagation_min_decodes.value(),
            discord_presence_enabled=self.discord_presence_enabled.isChecked(),
            discord_application_id=self.discord_application_id.text().strip(),
            special_calls_api_key=self.special_calls_api_key.text().strip(),
            special_calls_refresh_minutes=self.special_calls_refresh.value(),
            special_calls_lookback_minutes=self.special_calls_lookback.value(),
            wavelog_api_url=self.wavelog_api_url.text().strip(),
            wavelog_unconfirmed_dxcc_only=self.unconfirmed_dxcc_only.isChecked(),
            wavelog_api_token=self.wavelog_api_token.text().strip(),
            wavelog_lotw_refresh_minutes=self.wavelog_lotw_refresh.value(),
            autolog_qrz=self.autolog_qrz.isChecked(),
            autolog_qrz_api_key=self.autolog_qrz_api_key.text().strip(),
            autolog_wave=self.autolog_wave.isChecked(),
            autolog_wave_profile=self.autolog_wave_profile.value(),
            autolog_lotw=self.autolog_lotw.isChecked(),
            autolog_location=self.autolog_location.text().strip(),
            autolog_tqsl_path=self.autolog_tqsl_path.text().strip(),
            autolog_udp=self.autolog_udp.isChecked(),
            autolog_udp_port=self.autolog_udp_port.value(),
            autolog_adif=self.autolog_adif.isChecked(),
            autolog_adif_path=self.autolog_adif_path.text().strip(),
            logging_level=self.logging_level.currentData(),
        )

    def settings(self) -> UserSettings:
        # Keep hidden settings and original precision when an unrelated field changes.
        values = self._values()
        changes = {key: value for key, value in values.items() if value != self._initial[key]}
        if any(
            key in changes for key in ("prioritize_special_calls_in_reply", "rare_stations_only", "wavelog_unconfirmed_dxcc_only")
        ):
            changes["pskreporter_mqtt_enabled"] = values["pskreporter_mqtt_enabled"]
        if "allow_dupes" in changes or "allow_direct_call_dupes" in changes:
            changes.update(allow_dupes=values["allow_dupes"], allow_direct_call_dupes=values["allow_direct_call_dupes"])
        if "ftx1_cat2_enabled" in changes or "hamlib_rig_model" in changes:
            changes.update(ftx1_hamlib_enabled=True, ftx1_cat2_confirmed_ftx1=False)
        for name, path in (("autolog_lotw", "autolog_tqsl_path"), ("autolog_adif", "autolog_adif_path")):
            if values[name]:
                changes[path] = values[path]
        changes["wsjtx_executable_path"] = values["wsjtx_executable_path"]
        return replace(self._settings, **changes)

    def accept(self) -> None:
        if self._apply():
            super().accept()

    def _invalid(self, name, field, message):
        self.show_page(name)
        page = self.pages[name]
        for section in page.sections:
            if section.toggle and section.isAncestorOf(field):
                section.toggle.setChecked(True)
        field.setFocus()
        QTimer.singleShot(0, lambda: page.ensureWidgetVisible(field))
        Prompt.warning(self, page.name, message)
        return False

    def _apply(self) -> bool:
        settings = self.settings()
        for key in ("do_not_call", "ignore_incoming", "blacklist"):
            for rule in getattr(settings, key):
                if not valid_exclusion(rule):
                    return self._invalid("reply", getattr(self, key),
                                         "Exclusion invalide. Exemples possibles · F4ABC, DL*, */R, DXCC:EA8, CONT:NA")
        if settings.automatic_band_hopping_enabled and not settings.allowed_auto_hop_bands:
            return self._invalid("bands", self.band_mode, "Sélectionne au moins une bande autorisée.")
        if settings.forced_band_hopping_enabled and settings.forced_band_hop_interval_minutes <= 0:
            return self._invalid("bands", self.forced_band_interval, "Choisis un intervalle de rotation supérieur à zéro.")
        if settings.forced_band_hopping_enabled and not settings.forced_band_hop_bands:
            return self._invalid("bands", self.forced_band_bands, "Indique les bandes dans l’ordre de rotation.")
        for band, window in settings.rotation_windows.items():
            if settings.forced_band_hopping_enabled and not valid_window(window):
                self.rotation_windows.band.setCurrentText(band)
                return self._invalid("bands", self.rotation_windows.start, "Choisis des heures de début et de fin différentes.")
        if settings.ftx1_cat2_enabled and not settings.ftx1_cat2_port.strip():
            return self._invalid("radio", self.ftx1_cat2_port, "Indique le port CAT du poste, par exemple COM5.")
        if issue := validate_logbooks(settings):
            name, message = issue
            return self._invalid("station" if name == "callsign" else "journal", getattr(self, name), message)
        self.settings_applied.emit(settings)
        self._settings = settings
        self._initial = self._values()
        self.notice.setText(self.language("Préférences enregistrées. Les changements techniques désarment AutoPilot."))
        return True
