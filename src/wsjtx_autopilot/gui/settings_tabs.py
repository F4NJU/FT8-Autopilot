"""Preferences grouped by operating task."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyleOptionButton,
    QStyleOptionSpinBox,
    QTimeEdit,
    QWidget,
)

from wsjtx_autopilot.config import AppPaths, DirectCallPolicy
from wsjtx_autopilot.config.backup import read_backup, write_backup
from wsjtx_autopilot.logbooks import tqsl_default
from wsjtx_autopilot.logging_setup import current_logging_session, export_diagnostic

from .operating_tools import CatchUpDialog
from .rotation_windows import RotationWindows
from .settings_pages import SettingsPage, hint
from .settings_widgets import _activity_policy_combo, _path_picker
from .station_tools import DiagnosticDialog, HistoryDialog
from .window_frame import Prompt

LOGGER = logging.getLogger(__name__)


class PreferenceCheckBox(QCheckBox):
    """Keep the native input behaviour, with a mark visible on the dark theme."""

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(rect.center())
        painter.setPen(QPen(QColor("#092a23"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(-4, 0, -1, 3)
        painter.drawLine(-1, 3, 5, -3)
        painter.end()


def _check(text, value, tooltip=""):
    box = PreferenceCheckBox(text)
    box.setChecked(value)
    box.setToolTip(tooltip)
    return box


class StepButtons:
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        painter = QPainter(self)
        painter.setPen(QPen(QColor("#dde8ef" if self.isEnabled() else "#8195a3"), 1.4))
        for button in (QStyle.SubControl.SC_SpinBoxUp, QStyle.SubControl.SC_SpinBoxDown):
            rect = self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, button, self)
            x, y = rect.center().toTuple()
            painter.drawLine(x - 3, y, x + 3, y)
            if button == QStyle.SubControl.SC_SpinBoxUp:
                painter.drawLine(x, y - 3, x, y + 3)
        painter.end()

    def wheelEvent(self, event):
        # Scrolling the preferences must not silently change a threshold.
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class UtcField(StepButtons, QTimeEdit):
    pass


class IntegerField(StepButtons, QSpinBox):
    pass


class DecimalField(StepButtons, QDoubleSpinBox):
    pass


class ChoiceField(QComboBox):
    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def _number(value, low, high, suffix="", *, digits=0):
    field = DecimalField() if digits else IntegerField()
    field.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    if digits:
        field.setDecimals(digits)
        field.setSingleStep(0.1 if high <= 5 else 1)
    field.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
    field.setRange(low, high)
    field.setSuffix(suffix)
    field.setValue(value if digits else int(value))
    return field


def _choice(items, value):
    field = ChoiceField()
    field.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    for label, key in items:
        field.addItem(label, key)
    field.setCurrentIndex(max(0, field.findData(value)))
    return field


def _secret(value, placeholder):
    field = QLineEdit(value)
    field.setEchoMode(QLineEdit.EchoMode.Password)
    field.setPlaceholderText(placeholder)
    return field


class SettingsTabsMixin:
    def _setup_station(self):
        from .first_run import SetupDialog

        dialog = SetupDialog(self, self.settings())
        if dialog.exec():
            self.callsign.setText(dialog.call.text().strip().upper())
            self.udp_port.setValue(dialog.port.value())
            self.manage_wsjtx.setChecked(dialog.launch.isChecked())

    def _traffic_profiles(self):
        from .traffic_profiles import open_profiles

        main = self.parent()
        if not getattr(main, "_worker", None) or main._preview:
            return
        if self._values() != self._initial:
            Prompt.warning(self, "Profils de trafic", "Applique d’abord les changements de préférences.")
            return
        if open_profiles(self, main._store, main._settings, main=main):
            self.reject()

    def _station_tab(self) -> SettingsPage:
        s = self._settings
        page = SettingsPage("Station", "Station et WSJT-X")
        form = page.group("Ma station", "callsign indicatif UDP adresse réseau IP")
        self.setup_button = QPushButton("Assistant de station")
        self.setup_button.clicked.connect(self._setup_station)
        self.traffic_profiles_button = QPushButton("Profils de trafic")
        self.traffic_profiles_button.setEnabled(hasattr(self.parent(), "_worker"))
        self.traffic_profiles_button.clicked.connect(self._traffic_profiles)
        station_actions = QHBoxLayout()
        station_actions.addWidget(self.setup_button)
        station_actions.addWidget(self.traffic_profiles_button)
        form.addRow(station_actions)
        self.callsign = QLineEdit(s.local_callsign)
        self.bind_address = QLineEdit(s.bind_address)
        self.udp_port = _number(s.udp_port, 0 if s.udp_port == 0 else 1, 65535)
        form.addRow("Indicatif", self.callsign)
        form.addRow("Adresse UDP", self.bind_address)
        form.addRow("Port UDP", self.udp_port)
        form.addRow(hint("Utilise le même port dans WSJT-X et AutoPilot. Le port par défaut est 2237."))

        form = page.group("Démarrage de WSJT-X", "AP1 chemin exécutable")
        self.manage_wsjtx = _check("Lancer WSJT-X réduit avec AutoPilot", s.launch_wsjtx_with_autopilot)
        self.wsjtx_executable_path = QLineEdit(s.wsjtx_executable_path)
        self.wsjtx_executable_path.setPlaceholderText("AP1 intégré")
        row = _path_picker(self, self.wsjtx_executable_path, "WSJT-X (wsjtx.exe);;Programmes (*.exe)")
        self.wsjtx_browse = row.findChild(QPushButton)
        self.manage_wsjtx.toggled.connect(row.setEnabled)
        row.setEnabled(self.manage_wsjtx.isChecked())
        form.addRow(self.manage_wsjtx)
        form.addRow("Programme", row)
        form.addRow(hint("Laisse ce champ vide pour utiliser AP1 intégré. Une instance ouverte à la main reste ouverte."))

        form = page.group("Présence sur Discord", folded=True)
        self.discord_presence_enabled = _check("Afficher mon activité FT8 sur Discord", s.discord_presence_enabled)
        self.discord_application_id = QLineEdit(s.discord_application_id)
        form.addRow(self.discord_presence_enabled)
        form.addRow("Identifiant de l’application", self.discord_application_id)
        return page

    def _reply_tab(self) -> SettingsPage:
        s = self._settings
        page = SettingsPage("Réponses", "Réponses et filtres")
        form = page.group("Choix des stations", "reply priorité rares PSK Reporter MQTT")
        self.special_call_priority = _check(
            "Priorité aux indicatifs spéciaux",
            s.prioritize_special_calls_in_reply,
            "Utilise la liste de chasse DX et le suivi PSK Reporter. Un décodage local reste obligatoire.",
        )
        self.rare_stations_only = _check("Stations rares uniquement", s.rare_stations_only, "Ignore les CQ et appels classiques.")
        self.unconfirmed_dxcc_only = _check(
            "Priorité aux DXCC non confirmés sur LoTW", s.wavelog_unconfirmed_dxcc_only, "Utilise les confirmations de Wavelog."
        )
        self.favorable_path_priority = _check(
            "Privilégier les trajets favorables (SFI / Kp)", s.prioritize_favorable_path_in_reply
        )
        self.respond_cq_dx = _check("Répondre aux CQ DX compatibles avec ma station", s.respond_to_cq_dx)
        for option in (
            self.special_call_priority,
            self.rare_stations_only,
            self.unconfirmed_dxcc_only,
            self.favorable_path_priority,
            self.respond_cq_dx,
        ):
            form.addRow(option)

        form = page.group("Stations déjà contactées", "doublons historique QSO")
        self.exclude_worked_history = _check(
            "Exclure tout l’historique, toutes bandes confondues", s.exclude_previously_worked_calls
        )
        self.dupe_policy = _choice(
            [
                ("Jamais", "never"),
                ("Si la station m’appelle", "direct"),
                ("Toujours", "all"),
            ],
            "all" if s.allow_dupes else "direct" if s.allow_direct_call_dupes else "never",
        )
        form.addRow(self.exclude_worked_history)
        form.addRow("Recontacter le même jour", self.dupe_policy)
        self.exclude_worked_history.toggled.connect(self.dupe_policy.setDisabled)
        self.dupe_policy.setDisabled(self.exclude_worked_history.isChecked())

        form = page.group("Appels directs, signal et zones", "SNR dB DXCC continents score CQ distance km locator", folded=True)
        self.direct_policy = _choice(
            [
                ("Toujours prioritaires", DirectCallPolicy.ALWAYS_PRIORITY),
                ("Selon le score", DirectCallPolicy.NORMAL),
                ("Ignorer", DirectCallPolicy.IGNORE),
            ],
            s.direct_call_policy,
        )
        self.minimum_snr = _number(s.minimum_snr if s.minimum_snr is not None else -51, -51, 30, " dB")
        self.minimum_snr.setSpecialValueText("Sans limite")
        self.strong_signals = _check("Favoriser les signaux forts", s.favor_strong_signals)
        self.continents = QLineEdit(", ".join(sorted(s.preferred_continents)))
        self.dxcc = QLineEdit(", ".join(sorted(s.preferred_dxcc)))
        self.continents.setPlaceholderText("EU, NA, AS")
        self.dxcc.setPlaceholderText("F, DL, JA")
        form.addRow("Appels directs", self.direct_policy)
        form.addRow("SNR minimum", self.minimum_snr)
        self.strategy = _choice([("Score habituel", "score"), ("Meilleur signal", "signal"),
                                 ("Plus loin", "distance")], s.selection_strategy)
        self.min_km = _number(s.minimum_distance_km, 0, 20016, " km")
        self.min_km.setSpecialValueText("Sans limite")
        self.min_km.setToolTip("Pour les CQ uniquement. Sans les deux locators, le CQ est écarté si un minimum est fixé.")
        form.addRow("Choix du correspondant", self.strategy)
        form.addRow("Distance minimale des CQ", self.min_km)
        form.addRow(self.strong_signals)
        self.strategy.currentIndexChanged.connect(lambda: self.strong_signals.setEnabled(self.strategy.currentData() != "signal"))
        self.strong_signals.setEnabled(s.selection_strategy != "signal")
        form.addRow("Continents préférés", self.continents)
        form.addRow("Préfixes DXCC préférés", self.dxcc)

        form = page.group("POTA, SOTA et QRP", folded=True)
        self.pota_policy = _activity_policy_combo(s.pota_policy)
        self.sota_policy = _activity_policy_combo(s.sota_policy)
        self.qrp_policy = _activity_policy_combo(s.qrp_policy)
        form.addRow("POTA", self.pota_policy)
        form.addRow("SOTA", self.sota_policy)
        form.addRow("QRP", self.qrp_policy)

        form = page.group("Exclusions", "blacklist liste noire ignorer", folded=True)
        self.blacklist = QLineEdit(", ".join(sorted(s.blacklist)))
        self.blacklist.setPlaceholderText("Indicatifs séparés par des virgules")
        self.ignore_minutes = _number(s.ignore_minutes, 1, 1440, " min")
        self.do_not_call = QLineEdit(", ".join(sorted(s.do_not_call)))
        self.ignore_incoming = QLineEdit(", ".join(sorted(s.ignore_incoming)))
        for field in (self.do_not_call, self.ignore_incoming, self.blacklist):
            field.setPlaceholderText("F4ABC, DL*, */R, DXCC:EA8, CONT:NA")
            field.setToolTip("Indicatif, préfixe*, */suffixe, DXCC:pays ou CONT:continent. Séparer par des virgules.")
        form.addRow("Ne pas appeler", self.do_not_call)
        form.addRow("Ignorer leurs appels directs", self.ignore_incoming)
        form.addRow("Exclure dans les deux sens", self.blacklist)
        form.addRow("Ignorer temporairement", self.ignore_minutes)

        form = page.group("Appels et répétitions FT8", "CALL QSO 73 âge attente répétitions tentatives", folded=True)
        self.max_no_progress = _number(s.max_no_progress_periods, 1, 100)
        self.max_final_retries = _number(s.max_final_retries, 0, 10)
        self.call_repeats = _number(s.max_call_repeats, -1, 20)
        self.exchange_repeats = _number(s.max_exchange_repeats, -1, 20)
        for field in (self.call_repeats, self.exchange_repeats):
            field.setSpecialValueText("Sans limite")
        self.direct_age = _number(s.pending_direct_ttl_seconds, 1, 600, " s")
        self.direct_age.setToolTip("Un appel trop ancien doit être décodé à nouveau avant toute réponse.")
        form.addRow("Âge maximal en file d’attente", self.direct_age)
        form.addRow("Répétitions de l’appel initial", self.call_repeats)
        form.addRow("Répétitions par étape du QSO", self.exchange_repeats)
        form.addRow(hint("0 autorise une seule émission. Sans limite, les protections existantes restent actives."))
        form.addRow("Cycles sans progression", self.max_no_progress)
        form.addRow("Répétitions du 73", self.max_final_retries)

        form = page.group("Indicatifs spéciaux et chasse DX", "API afu.tools clé rare FT8 HamQTH", folded=True)
        self.special_calls_api_key = _secret(s.special_calls_api_key, "Facultative · historique enrichi")
        self.special_calls_api_key.setToolTip("Sans clé, AutoPilot croise le calendrier afu.tools et les spots FT8 de HamQTH et PSK Reporter.")
        self.special_calls_refresh = _number(s.special_calls_refresh_minutes, 5, 1440, " min")
        self.special_calls_lookback = _number(s.special_calls_lookback_minutes, 60, 2880, " min")
        form.addRow("Clé API afu.tools", self.special_calls_api_key)
        form.addRow("Actualisation", self.special_calls_refresh)
        form.addRow("Durée de l’historique", self.special_calls_lookback)
        return page

    def _bands_tab(self) -> SettingsPage:
        s = self._settings
        page = SettingsPage("Bandes", "Changement de bande")
        form = page.group("Bandes autorisées", "fréquences Hunt adaptatif balayage")
        self.auto_band_checkboxes = {}
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(4)
        bands = ("160m", "80m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m")
        for i, band in enumerate(dict.fromkeys((*bands, *s.allowed_auto_hop_bands))):
            check = _check(band, band in s.allowed_auto_hop_bands)
            self.auto_band_checkboxes[band] = check
            grid.addWidget(check, i // 5, i % 5)
        form.addRow(box)
        form.addRow(hint("Ces bandes servent au mode adaptatif et à la chasse DX. La rotation programmée suit sa propre liste."))

        form = page.group("Changement automatique", "manuel activité adaptatif stagnation inactivité durée délai rotation")
        initial_mode = {
            (False, False): "manual",
            (True, False): "auto",
            (False, True): "timed",
            (True, True): "both",
        }[s.automatic_band_hopping_enabled, s.forced_band_hopping_enabled]
        self.band_mode = _choice(
            [
                ("Manuel", "manual"),
                ("Selon l’activité", "auto"),
                ("Rotation programmée", "timed"),
                ("Activité et rotation", "both"),
            ],
            initial_mode,
        )
        self.adaptive_enabled = _check("Activer la recherche adaptative", s.adaptive_operation_enabled)
        self.adaptive_parity = _check("Essayer l’autre cycle TX avant de changer de bande", s.adaptive_parity_enabled)
        self.opportunity_quiet = _number(s.adaptive_opportunity_quiet_minutes, 1, 60, " min", digits=1)
        self.band_dwell = _number(s.minimum_band_dwell_minutes, 0, 120, " min", digits=1)
        self.maximum_band_dwell = _number(s.maximum_band_dwell_minutes, 0, 1440, " min", digits=1)
        self.maximum_band_dwell.setSpecialValueText("Désactivée")
        form.addRow("Mode", self.band_mode)
        form.addRow("Durée minimale", self.band_dwell)
        form.addRow("Durée maximale", self.maximum_band_dwell)
        self.forced_band_bands = QLineEdit(", ".join(s.forced_band_hop_bands))
        self.forced_band_bands.setPlaceholderText("20m, 30m, 40m")
        self.forced_band_interval = _number(s.forced_band_hop_interval_minutes, 0, 1440, " min", digits=1)
        self.forced_band_settle = _number(s.forced_band_hop_settle_seconds, 0, 600, " s", digits=1)
        form.addRow("Ordre des bandes", self.forced_band_bands)
        self.rotation_windows = RotationWindows(self.forced_band_bands, s.rotation_windows, _check("Limiter", False),
                                                ChoiceField(), UtcField(), UtcField())
        form.addRow(self.rotation_windows)
        form.addRow("Intervalle de rotation", self.forced_band_interval)
        form.addRow("Stabilisation", self.forced_band_settle)
        self.band_hint = hint("")
        form.addRow(self.band_hint)

        def refresh():
            mode = self.band_mode.currentData()
            timed = mode in ("timed", "both")
            automatic = mode in ("auto", "both")
            for field in (self.forced_band_bands, self.rotation_windows, self.forced_band_interval, self.forced_band_settle):
                form.setRowVisible(field, timed)
            form.setRowVisible(self.band_dwell, automatic and self.adaptive_enabled.isChecked())
            form.setRowVisible(self.maximum_band_dwell, automatic and not timed)
            if automatic and not self.adaptive_enabled.isChecked():
                self.band_hint.setText(self.language(
                    "Recherche adaptative désactivée. Ouvre « Recherche adaptative et cycle TX » pour la réactiver."
                ))
            elif mode == "both":
                self.band_hint.setText(self.language("La recherche suit l’activité. À l’échéance, la rotation programmée prend le relais."))
            elif timed:
                self.band_hint.setText(self.language("Les bandes sont parcourues dans l’ordre indiqué, après la fin du QSO."))
            elif automatic:
                self.band_hint.setText(self.language("Un changement manuel relance le décompte. Les bandes exclues pour SWR restent écartées."))
            else:
                self.band_hint.setText(self.language("Aucune rotation automatique des bandes."))

        self.band_mode.currentIndexChanged.connect(refresh)
        self.adaptive_enabled.toggled.connect(refresh)
        refresh()

        adaptive = page.group("Recherche adaptative et cycle TX", "parité AP1 délai anti-stagnation", folded=True)
        adaptive.addRow(self.adaptive_enabled)
        adaptive.addRow("Sans nouveau CQ pendant", self.opportunity_quiet)
        adaptive.addRow(self.adaptive_parity)
        self.adaptive_enabled.toggled.connect(self.opportunity_quiet.setEnabled)
        self.opportunity_quiet.setEnabled(self.adaptive_enabled.isChecked())
        self.adaptive_enabled.toggled.connect(lambda enabled: self.adaptive_parity.setEnabled(enabled and self._ap1_available))
        self.adaptive_parity.setEnabled(self._ap1_available and self.adaptive_enabled.isChecked())
        if not self._ap1_available:
            adaptive.addRow(hint("Le changement de cycle TX nécessite WSJT-X AP1."))

        propagation = page.group("Propagation", "filtrage décodages favorables résultats locaux apprentissage UTC", folded=True)
        self.ftx1_propagation_filter = _check("Privilégier les bandes favorables", s.propagation_band_filter_enabled)
        self.ftx1_propagation_min_decodes = _number(s.propagation_min_decodes_to_keep, 1, 20)
        self.learn_band_activity = _check("Utiliser les résultats locaux par heure UTC", s.learn_band_activity)
        propagation.addRow(self.learn_band_activity)
        propagation.addRow(hint("En mode activité, chaque bande garde son tour. La rotation programmée conserve son ordre."))
        propagation.addRow(self.ftx1_propagation_filter)
        propagation.addRow("Décodages récents requis", self.ftx1_propagation_min_decodes)
        propagation.addRow(hint("Une bande défavorable reste prioritaire si elle atteint ce nombre de décodages."))
        self.ftx1_propagation_filter.toggled.connect(self.ftx1_propagation_min_decodes.setEnabled)
        self.ftx1_propagation_min_decodes.setEnabled(self.ftx1_propagation_filter.isChecked())
        return page

    def _radio_tab(self) -> SettingsPage:
        from . import main_window

        s = self._settings
        page = SettingsPage("Radio", "Radio et protection")
        form = page.group("Connexion CAT et Hamlib", "Hamlib USB série poste COM débit bauds FTX-1 FTX1")
        self.ftx1_cat2_enabled = _check("Activer le contrôle du poste", s.ftx1_cat2_enabled)
        if not s.ftx1_hamlib_enabled:
            form.addRow(hint("Ancien profil CAT direct. Changer de modèle ou réactiver le contrôle sélectionne Hamlib."))
        self.hamlib_radio = ChoiceField()
        self.hamlib_radio.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hamlib_radio.setEditable(True)
        self.hamlib_radio.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.hamlib_radio.setMaxVisibleItems(20)
        self.hamlib_radio.lineEdit().setPlaceholderText("Rechercher une marque ou un modèle")
        selected_index = -1
        for model_number, manufacturer, model_name in main_window.list_supported_radios(s.ftx1_hamlib_rigctld_path):
            self.hamlib_radio.addItem(f"{manufacturer} {model_name} (Hamlib {model_number})", model_number)
            if model_number == s.hamlib_rig_model:
                selected_index = self.hamlib_radio.count() - 1
        if selected_index < 0:
            self.hamlib_radio.insertItem(
                0,
                self.language("Modèle Hamlib {}", s.hamlib_rig_model),
                s.hamlib_rig_model,
            )
            selected_index = 0
        self.hamlib_radio.setCurrentIndex(selected_index)
        if self.hamlib_radio.completer() is not None:
            self.hamlib_radio.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            self.hamlib_radio.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.hamlib_radio.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.hamlib_radio.setMinimumContentsLength(12)
        self.hamlib_radio.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.ftx1_cat2_port = QLineEdit(s.ftx1_cat2_port)
        self.ftx1_cat2_port.setPlaceholderText("COM5")
        self.ftx1_cat2_baudrate = _number(s.ftx1_cat2_baudrate, 1200, 115200, " bauds")
        self.ftx1_cat2_timeout = _number(round(s.ftx1_cat2_timeout_seconds * 1000), 50, 5000, " ms")
        form.addRow(self.ftx1_cat2_enabled)
        form.addRow("Modèle du poste", self.hamlib_radio)
        form.addRow("Port CAT", self.ftx1_cat2_port)
        form.addRow("Débit", self.ftx1_cat2_baudrate)
        form.addRow("Délai de réponse", self.ftx1_cat2_timeout)

        form = page.group("Émission", "TOS ROS SWR sécurité puissance ALC gain audio tuner accordeur Optima")
        self.ftx1_swr_protection = _check("Couper l’émission si le SWR est trop élevé", s.ftx1_swr_protection_enabled)
        self.ftx1_swr_limit = _number(s.ftx1_swr_limit, 1.1, 5, digits=1)
        self.ftx1_alc_control = _check("Régler automatiquement le niveau audio (ALC)", s.ftx1_alc_control_enabled)
        self.ftx1_auto_apply_band_profiles = _check(
            "Rétablir l’atténuation audio mémorisée par bande", s.ftx1_auto_apply_band_profiles
        )
        form.addRow(self.ftx1_swr_protection)
        form.addRow("Seuil SWR", self.ftx1_swr_limit)
        self.ftx1_tuner_path = _choice(
            [("Détection par le poste", "auto"), ("Interne (Optima)", "00"), ("Externe", "10")],
            s.ftx1_tuner_path,
        )
        form.addRow("Accordeur FTX-1 après défaut SWR", self.ftx1_tuner_path)
        form.addRow(self.ftx1_alc_control)
        self.ftx1_auto_apply_band_profiles.setToolTip(
            "Sans profil, AutoPilot apprend pendant le trafic normal avec AP1, Hamlib, l’ALC et la protection ROS."
        )
        form.addRow(self.ftx1_auto_apply_band_profiles)

        form = page.group(
            "Accord externe ATU-100", "tuner tune changement bande expérimental", folded=not s.atu100_tune_on_band_change
        )
        self.atu100_automatic_tune = _check("Demander un accord après le changement de bande", s.atu100_tune_on_band_change)
        form.addRow(self.atu100_automatic_tune)
        form.addRow(
            hint(
                "Expérimental. Cette option peut déclencher une émission après un changement de bande. Surveillez le poste. L’arrêt est demandé après 5 s."
            )
        )

        def refresh():
            enabled = self.ftx1_cat2_enabled.isChecked()
            for field in (
                self.hamlib_radio,
                self.ftx1_cat2_port,
                self.ftx1_cat2_baudrate,
                self.ftx1_cat2_timeout,
                self.ftx1_alc_control,
                self.ftx1_auto_apply_band_profiles,
                self.ftx1_swr_protection,
            ):
                field.setEnabled(enabled)
            self.ftx1_swr_limit.setEnabled(enabled and self.ftx1_swr_protection.isChecked())
            self.ftx1_tuner_path.setEnabled(
                enabled and self.ftx1_swr_protection.isChecked() and self.hamlib_radio.currentData() == 1051
            )

        self.hamlib_radio.currentIndexChanged.connect(refresh)
        self.ftx1_cat2_enabled.toggled.connect(refresh)
        self.ftx1_swr_protection.toggled.connect(refresh)
        refresh()
        return page

    def _logbook_controls(self, page):
        s = self._settings
        form = page.group("Enregistrement automatique", "carnets logbook ADIF qrz rattrapage wavelog tqsl lotw log4om clé jeton export")
        form.addRow(hint("Chaque nouveau QSO enregistré par WSJT-X sur ce PC est envoyé aux carnets cochés. "
                         "Évite d’activer deux envois vers le même carnet."))
        self.autolog_qrz = _check("QRZ Logbook", s.autolog_qrz)
        self.autolog_qrz_api_key = _secret(s.autolog_qrz_api_key, "Clé du carnet QRZ (abonnement requis)")
        self.autolog_wave = _check("Wavelog", s.autolog_wave)
        self.wavelog_api_url = QLineEdit(s.wavelog_api_url)
        self.wavelog_api_url.setPlaceholderText("https://wavelog.example/index.php/api/v2")
        self.wavelog_api_token = _secret(s.wavelog_api_token, "qso:write / confirmation:read")
        self.wavelog_lotw_refresh = _number(s.wavelog_lotw_refresh_minutes, 5, 1440, " min")
        self.autolog_wave_profile = _number(s.autolog_wave_profile, 0, 2147483647)
        self.autolog_wave_profile.setSpecialValueText("À renseigner")
        self.autolog_lotw = _check("LoTW · TQSL", s.autolog_lotw)
        self.autolog_location = QLineEdit(s.autolog_location)
        self.autolog_location.setPlaceholderText("Nom exact dans TQSL")
        self.autolog_tqsl_path = QLineEdit(s.autolog_tqsl_path or tqsl_default())
        self.autolog_udp = _check("Log4OM", s.autolog_udp)
        self.autolog_udp_port = _number(s.autolog_udp_port, 1, 65535)
        self.autolog_adif = _check("Fichier ADIF séparé", s.autolog_adif)
        self.autolog_adif_path = QLineEdit(s.autolog_adif_path or str(AppPaths.from_environment().data_dir / "AutoPilot.adi"))

        def rows(option, *items):
            form.addRow(option)
            for label, field in items:
                if label:
                    form.addRow(label, field)
                else:
                    form.addRow(field)
                option.toggled.connect(lambda checked, w=field: form.setRowVisible(w, checked))
                form.setRowVisible(field, option.isChecked())

        rows(self.autolog_qrz, ("Clé API", self.autolog_qrz_api_key))
        rows(self.autolog_wave)
        self.catch_up_button = QPushButton("Rattrapage Wavelog")
        self.catch_up_button.clicked.connect(self._catch_up)
        form.addRow(self.catch_up_button)
        form.addRow("Profil de station", self.autolog_wave_profile)
        form.addRow("URL de l’API v2", self.wavelog_api_url)
        form.addRow("Jeton", self.wavelog_api_token)
        form.addRow("Actualisation LoTW", self.wavelog_lotw_refresh)
        wave_help = hint("Wavelog · qso:read et station:read pour comparer, qso:write pour envoyer, confirmation:read pour le filtre LoTW.")
        form.addRow(wave_help)

        def wave_fields():
            read = self.unconfirmed_dxcc_only.isChecked()
            show = self.autolog_wave.isChecked() or read or (
                hasattr(self, "search") and "wavelog" in self.search.text().lower()
            )
            for field in (self.autolog_wave_profile, self.wavelog_api_url, self.wavelog_api_token, wave_help):
                form.setRowVisible(field, show)
            form.setRowVisible(self.wavelog_lotw_refresh, read)

        self._show_wave_fields = wave_fields
        self.autolog_wave.toggled.connect(wave_fields)
        self.unconfirmed_dxcc_only.toggled.connect(wave_fields)
        wave_fields()
        rows(self.autolog_lotw, ("Station TQSL", self.autolog_location),
             ("TQSL", _path_picker(self, self.autolog_tqsl_path, "TQSL (tqsl.exe)")),
             ("", hint("TQSL signe et envoie les QSO avec ton certificat. Aucun mot de passe n’est enregistré.")))
        rows(self.autolog_udp, ("Port local", self.autolog_udp_port),
             ("", hint("Dans Log4OM, ajoute une entrée ADIF_MESSAGE sur ce port. L’UDP ne confirme pas la réception.")))
        rows(self.autolog_adif, ("Destination", _path_picker(self, self.autolog_adif_path, "ADIF (*.adi *.adif)", save=True)),
             ("", hint("Ajout en fin de fichier. Choisis un fichier distinct du journal WSJT-X.")))
        self.logbook_status = hint("")
        self.retry_logs = QPushButton("Réessayer les envois non confirmés")
        self.retry_logs.setAutoDefault(False)
        form.addRow(self.logbook_status)
        self.history_button = QPushButton("Historique des envois")
        self.history_button.clicked.connect(self._history)
        form.addRow(self.history_button)
        form.addRow(self.retry_logs)
        self.log_queue = getattr(self.parent(), "logbooks", None)
        self.history_button.setEnabled(self.log_queue is not None)
        self.catch_up_button.setEnabled(self.log_queue is not None)
        if self.log_queue:
            self.log_queue.changed.connect(self._logbook_status)
            self.retry_logs.clicked.connect(self._retry_logs)
        self._logbook_status()

    def _logbook_status(self):
        queue = self.log_queue
        message = queue.summary() if queue else ""
        if queue and queue.failure_count:
            message += "   " + self.language("Envois à vérifier · {}", queue.failure_count)
        self.logbook_status.setText(message.strip())
        self.logbook_status.setVisible(bool(message))
        self.retry_logs.setVisible(bool(queue and queue.failure_count))
        self.retry_logs.setEnabled(bool(queue and not queue.active))

    def _catch_up(self):
        if self._values() != self._initial:
            Prompt.warning(self, "Carnets", "Applique d’abord les changements de préférences.")
            return
        if not self._settings.wavelog_api_token or not self._settings.wavelog_api_url:
            self.search.setText("Wavelog")
            self.wavelog_api_url.setFocus()
            Prompt.information(self, "Wavelog", "Renseigne l’URL et le jeton Wavelog, puis applique les préférences.")
            return
        dialog = CatchUpDialog(self, self._settings, self.log_queue)
        dialog.exec()
        dialog.deleteLater()

    def _history(self):
        if self.log_queue is None:
            return
        if self._values() != self._initial:
            Prompt.warning(self, "Carnets", "Applique d’abord les changements de préférences.")
            return
        dialog = HistoryDialog(self, self.log_queue)
        dialog.exec()
        dialog.deleteLater()

    def _check_station(self):
        if self._values() != self._initial:
            Prompt.warning(self, "Diagnostic", "Applique d’abord les changements de préférences.")
            return
        dialog = DiagnosticDialog(self, getattr(self.parent(), "_worker", None), self._settings)
        dialog.exec()
        dialog.deleteLater()

    def _retry_logs(self):
        if self._values() != self._initial:
            Prompt.warning(self, "Carnets", "Applique d’abord les changements de préférences.")
            return
        answer = Prompt.question(self, "Carnets", "Vérifie les carnets avant de renvoyer les QSO non confirmés. Continuer ?",
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                 QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.log_queue.retry()

    def _journal_tab(self) -> SettingsPage:
        s = self._settings
        page = SettingsPage("Journal et outils", "Journal et outils")
        self._logbook_controls(page)
        form = page.group("Carnet de trafic", "log ADIF WSJT-X cty.dat fichiers historique")
        self.adif_path = QLineEdit(s.wsjtx_log_path or "")
        self.adif_path.setPlaceholderText("Journal WSJT-X par défaut")
        self.cty_path = QLineEdit(s.cty_dat_path or "")
        self.cty_path.setPlaceholderText("Détection automatique")
        self.sync_adif = _check("Synchroniser le journal ADIF au démarrage", s.sync_adif_on_startup)
        form.addRow(self.sync_adif)
        form.addRow("Fichier ADIF", _path_picker(self, self.adif_path, "ADIF (*.adi *.adif);;Tous les fichiers (*)"))
        form.addRow("Fichier cty.dat", _path_picker(self, self.cty_path, "CTY (*.dat);;Tous les fichiers (*)"))

        form = page.group("Sauvegarde", "sauvegarder restaurer paramètres préférences profils backup restore")
        form.addRow(hint("Préférences, profils ALC, langue et clés chiffrés pour ce compte Windows sur ce PC. Les journaux de QSO restent séparés."))
        backup_actions = QHBoxLayout()
        backup_actions.setSpacing(8)
        self.backup_button = QPushButton("Sauvegarder les préférences")
        self.restore_button = QPushButton("Restaurer les préférences")
        self.restore_button.setEnabled(hasattr(self.parent(), "_worker"))
        self.backup_button.clicked.connect(self._backup_settings)
        self.restore_button.clicked.connect(self._restore_settings)
        backup_actions.addWidget(self.backup_button)
        backup_actions.addWidget(self.restore_button)
        backup_actions.addStretch()
        form.addRow(backup_actions)

        form = page.group("Diagnostic", "journaux logs export zip debug traces test station WSJT-X Hamlib tuner QRZ Wavelog TQSL")
        self.diagnostic_button = QPushButton("Tester la station")
        self.diagnostic_button.clicked.connect(self._check_station)
        form.addRow(self.diagnostic_button)
        self.logging_level = _choice([("Normal", "normal"), ("Détaillé", "debug")], s.logging_level)
        form.addRow("Niveau de détail", self.logging_level)
        session = current_logging_session()
        log = QLineEdit(str(session.path if session else AppPaths.from_environment().log_dir))
        log.setReadOnly(True)
        log.setToolTip(log.text())
        log.setCursorPosition(0)
        log.setObjectName("logPath")
        form.addRow("Journal", log)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        open_folder = QPushButton("Ouvrir les journaux")
        open_folder.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(AppPaths.from_environment().log_dir)))
        )
        self.export_button = QPushButton("Exporter le ZIP anonymisé")
        self.export_button.setToolTip("Versions, options et compteurs techniques. Aucun journal brut, indicatif, chemin ou identifiant.")
        self.export_button.clicked.connect(self._export_diagnostic)
        actions.addWidget(open_folder)
        actions.addWidget(self.export_button)
        actions.addStretch()
        form.addRow(actions)
        return page

    def _backup_settings(self):
        if self._values() != self._initial:
            Prompt.warning(self, "Sauvegarde", "Applique d’abord les changements de préférences.")
            return
        name = f"AutoPilot-{datetime.now():%Y%m%d-%H%M%S}.ft8backup"
        filename, _ = QFileDialog.getSaveFileName(
            self, self.language("Sauvegarder les préférences"), str(Path.home() / name), "AutoPilot (*.ft8backup)",
        )
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() != ".ft8backup":
            Prompt.warning(self, "Sauvegarde", "Choisissez un fichier .ft8backup.")
            return
        try:
            write_backup(path, getattr(self.parent(), "_settings", self._settings), self.language.code)
        except Exception:
            Prompt.critical(self, "Sauvegarde", "Sauvegarde impossible. Vérifiez le dossier et votre compte Windows.")
            return
        Prompt.information(self, "Sauvegarde", self.language("Sauvegarde chiffrée enregistrée dans {}", path))

    def _restore_settings(self):
        if self._values() != self._initial:
            Prompt.warning(self, "Sauvegarde", "Applique d’abord les changements de préférences.")
            return
        if getattr(self.parent(), "_armed", True):
            Prompt.warning(self, "Sauvegarde", "Désarmer et attendre la réception")
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, self.language("Restaurer les préférences"), str(Path.home()), "AutoPilot (*.ft8backup)",
        )
        if not filename:
            return
        try:
            settings, language = read_backup(Path(filename))
        except Exception:
            Prompt.warning(self, "Sauvegarde", "Sauvegarde illisible, incompatible ou liée à un autre compte Windows.")
            return
        message = self.language(
            "Restaurer la station {} et ses {} profils ALC ? Les réglages, clés, chemins et carnets configurés seront remplacés. Une copie de secours sera créée. AutoPilot restera désarmé.",
            settings.local_callsign or "—", len(settings.ftx1_band_profiles),
        )
        buttons = QMessageBox.StandardButton
        if Prompt.question(self, "Restaurer les préférences", message, buttons.Yes | buttons.Cancel, buttons.Cancel) != buttons.Yes:
            return
        self._restore_candidate = (settings, language)
        self.setEnabled(False)
        self.restore_check.emit()

    def _finish_restore(self, ready):
        candidate, self._restore_candidate = self._restore_candidate, None
        if candidate is None or not self.isVisible():
            return
        self.setEnabled(True)
        parent = self.parent()
        if not ready or parent._armed:
            Prompt.warning(self, "Sauvegarde", "Désarmer et attendre la réception")
            return
        settings, language = candidate
        recovery = parent._store.path.parent / "backups" / f"AutoPilot-{datetime.now():%Y%m%d-%H%M%S-%f}.ft8backup"
        try:
            write_backup(recovery, parent._settings, self.language.code)
            parent._apply_settings(settings, restoring=True)
        except Exception:
            Prompt.critical(self, "Sauvegarde", "Restauration impossible. Vérifiez le dossier des préférences.")
            return
        self.language.choose(language)
        Prompt.information(self, "Sauvegarde", self.language("Préférences restaurées. Copie précédente dans {}", recovery))
        self.reject()

    def _export_diagnostic(self) -> None:
        try:
            path = export_diagnostic(AppPaths.from_environment().ensure_directories(), self.settings())
        except Exception as exc:
            LOGGER.exception("Diagnostic export failed")
            Prompt.critical(self, "Échec de l’export", str(exc))
            return
        Prompt.information(self, "Diagnostic exporté", self.language("Fichier ZIP créé dans {}", path))
