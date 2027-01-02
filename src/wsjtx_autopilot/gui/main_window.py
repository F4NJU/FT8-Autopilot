import logging
from collections import deque
from copy import deepcopy
from dataclasses import fields, replace
from urllib.parse import quote

from PySide6.QtCore import QEvent, QObject, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from wsjtx_autopilot import APP_NAME
from wsjtx_autopilot.config import AppPaths, SettingsStore, UserSettings
from wsjtx_autopilot.engine.adaptive import DEFAULT_BAND_PROFILES

# Kept here because SettingsTabsMixin resolves this symbol at call time, so
# existing monkeypatches of ``main_window.list_supported_radios`` still apply.
from wsjtx_autopilot.hamlib import list_supported_radios  # noqa: F401
from wsjtx_autopilot.logbooks import LOG_FIELDS
from wsjtx_autopilot.logging_setup import build_metadata, set_file_log_level
from wsjtx_autopilot.updates import UpdateRelease, feedback_issue_url, version_key
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.wsjtx_process import verified_bundle

from .about import AboutDialog
from .activity_panel import ActivityPanelMixin
from .adaptive_panel import AdaptivePanelMixin
from .changelog import ChangelogDialog
from .cq_panel import MODES, CqPanel, CqTimingDialog
from .drive_profiles import ProfilesDialog
from .dx import DxPanel
from .hunt import HuntPanel, PskReporterMqttPoller, SpaceWeatherPoller, SpecialCallPoller, WavelogLotwPoller
from .instruments import DecodeScale, UtcClock, symbol
from .integrations import IntegrationPanelMixin
from .language import Language, StationStatusBar
from .logbook_queue import LogbookQueue
from .mobile_panel import MobileDialog
from .operating_tools import ReportDialog
from .session_map import SessionQsoMapDialog
from .settings_dialog import SettingsDialog
from .style import apply_main_window_style, fit_control_buttons
from .update_panel import UpdatePanelMixin
from .updates import UpdateCheckPoller, UpdateDownloadPoller
from .viewmodels import SessionQsoMapPoint
from .window_frame import Prompt, WindowBar
from .worker import BackendWorker

LOGGER = logging.getLogger(__name__)




class _StopKey(QObject):
    """Qt shortcuts on the parent are disabled by a modal confirmation."""

    def eventFilter(self, watched, event):
        if (event.type() != QEvent.Type.KeyPress or event.key() != Qt.Key.Key_F12
                or event.modifiers() != Qt.KeyboardModifier.NoModifier or not isinstance(watched, QWidget)):
            return False
        owner = self.parent()
        widget = watched
        while widget is not None and widget is not owner:
            widget = widget.parentWidget()
        if widget is None:
            return False
        if not event.isAutoRepeat():
            owner._emergency_stop()
            if isinstance(watched.window(), QMessageBox):
                watched.window().reject()
        return True


class MainWindow(
    ActivityPanelMixin,
    AdaptivePanelMixin,
    UpdatePanelMixin,
    IntegrationPanelMixin,
    QMainWindow,
):
    apply_settings_requested = Signal(object)
    mobile_arm = Signal(object, str, str, float)
    mobile_stop = Signal()
    mobile_radio = Signal(object, str, str, str, float)
    mobile_rotation = Signal(object)
    traffic_requested = Signal(str, bool)
    cq_timing_requested = Signal(object)
    arm_requested = Signal(str, str, bool)
    disarm_requested = Signal(str)
    stop_after_requested = Signal(bool)
    priority_requested = Signal(str)
    ignore_requested = Signal(str)
    reset_adaptive_requested = Signal()
    reset_swr_safety_requested = Signal()
    dx_mode_requested = Signal(str, str, str)
    dx_log_received = Signal(object)
    dx_spots_received = Signal(object)
    hunt_requested = Signal(object, str)
    hunt_stop_requested = Signal()
    special_calls_updated_requested = Signal(object)
    reply_rare_tracking_requested = Signal(bool, bool)
    favorable_path_priority_requested = Signal(bool)
    rare_stations_only_requested = Signal(bool)
    unconfirmed_dxcc_only_requested = Signal(bool)
    exclude_worked_history_requested = Signal(bool)
    wavelog_lotw_updated_requested = Signal(object)
    space_weather_updated_requested = Signal(object)
    remote_spot_received = Signal(object)
    unconfirmed_dxcc_remote_spot_received = Signal(object)
    stop_requested = Signal()

    def __init__(self, settings_store: SettingsStore | None = None, *, preview: bool = False) -> None:
        super().__init__()
        self._store = settings_store or SettingsStore()
        self._preview = preview
        self.mobile_dialog = None
        self.mobile_decodes = deque(maxlen=32)
        self._settings = UserSettings(local_callsign="F4NJU") if preview else self._store.load()
        self.language = Language(None if preview else self._store.path.with_name("interface.ini"))
        self._last_adaptive = self._last_session = self._last_qso = None
        self._armed = False
        self._stop_generation = 0
        self._emergency_key = _StopKey(self)
        self._dial_known = False
        self._start_wait = QTimer(self)
        self._start_wait.setSingleShot(True)
        self._start_wait.timeout.connect(self._start_wait_expired)
        self._ap1_launch_problem = False
        self._ap1_available = False
        self._antenna_reset_available = False
        self._candidate_rows: dict[str, int] = {}
        self._dx_poller = None
        self._dx_retry = QTimer(self)
        self._dx_retry.setSingleShot(True)
        self._dx_retry.timeout.connect(self._start_pskreporter_mqtt)
        self._special_call_poller: SpecialCallPoller | None = None
        self._refresh_special_pending = False
        self._dx_calendar = {}
        self._dx_live = {}
        self._cluster_at = None
        self._cluster_spots = ()
        self._wavelog_lotw_poller: WavelogLotwPoller | None = None
        self._space_weather_poller: SpaceWeatherPoller | None = None
        self._pskreporter_mqtt: PskReporterMqttPoller | None = None
        self._update_check_poller: UpdateCheckPoller | None = None
        self._update_download_poller: UpdateDownloadPoller | None = None
        self._available_update: UpdateRelease | None = None
        self._build_metadata = build_metadata()
        self._current_version = str(self._build_metadata.get("app_version", ""))
        self._local_grid = ""
        self._session_qso_points: list[SessionQsoMapPoint] = []
        self._session_map_dialog: SessionQsoMapDialog | None = None
        self.setWindowTitle(APP_NAME)
        self.resize(1120, 700)
        self.setMinimumSize(820, 540)
        self._build_ui()
        self._apply_style()
        self.language.changed.connect(self._translate)
        self.language.save_failed.connect(self._language_error)
        self._translate()
        if preview:
            from .preview import populate

            populate(self)
            return
        self.logbooks = LogbookQueue(AppPaths.from_environment().data_dir / "logbook-queue.sqlite3", self.language, self)
        self.logbooks.notice.connect(lambda message: self.statusBar().showMessage(message, 10000))
        self.logbooks.stopped.connect(self.close, Qt.ConnectionType.QueuedConnection)
        self.logbooks.configure(self._settings)
        self._thread = QThread(self)
        self._worker = BackendWorker(self._settings)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.start)
        self.stop_requested.connect(self._worker.stop)
        self.apply_settings_requested.connect(self._worker.apply_settings)
        self.mobile_arm.connect(self._worker.arm_from_phone)
        self.mobile_stop.connect(self._worker.stop_from_phone)
        self.mobile_radio.connect(self._worker.radio_from_phone)
        self.mobile_rotation.connect(self._worker.rotation_from_phone)
        self.traffic_requested.connect(self._worker.set_traffic)
        self.cq_timing_requested.connect(self._worker.set_cq_timing)
        self.arm_requested.connect(self._worker.arm_for_tab)
        self.disarm_requested.connect(self._worker.disarm)
        self.stop_after_requested.connect(self._worker.stop_after_contact)
        self.priority_requested.connect(self._worker.set_priority)
        self.ignore_requested.connect(self._worker.ignore_station)
        self.reset_adaptive_requested.connect(self._worker.reset_adaptive_strategy)
        self.reset_swr_safety_requested.connect(self._worker.reset_swr_safety)
        self.dx_mode_requested.connect(self._worker.dx_mode)
        self.dx_log_received.connect(self._worker.dx_log)
        self.dx_spots_received.connect(self._worker.dx_spots)
        self._worker.dx_changed.connect(self.dx_panel.set_notice)
        self.hunt_requested.connect(self._worker.start_hunt)
        self.hunt_stop_requested.connect(self._worker.stop_hunt)
        self.special_calls_updated_requested.connect(self._worker.update_special_calls)
        self.reply_rare_tracking_requested.connect(self._worker.set_reply_rare_tracking)
        self.favorable_path_priority_requested.connect(self._worker.set_favorable_path_priority)
        self.rare_stations_only_requested.connect(self._worker.set_rare_stations_only)
        self.unconfirmed_dxcc_only_requested.connect(self._worker.set_unconfirmed_dxcc_only)
        self.exclude_worked_history_requested.connect(self._worker.set_exclude_worked_history)
        self.wavelog_lotw_updated_requested.connect(self._worker.update_wavelog_lotw_calls)
        self.space_weather_updated_requested.connect(self._worker.update_space_weather)
        self.remote_spot_received.connect(self._worker.update_hunt_remote_spot)
        self.unconfirmed_dxcc_remote_spot_received.connect(self._worker.update_unconfirmed_dxcc_remote_spot)
        self._worker.connection_changed.connect(self._show_connection)
        self._worker.launch_problem.connect(self._launch_problem)
        self._worker.armed_changed.connect(self._show_armed)
        self._worker.swr_safety_triggered.connect(self._show_swr_safety_notification)
        self._worker.activity_received.connect(self._add_activity)
        self._worker.engine_event.connect(self._handle_engine_event)
        self._worker.unconfirmed_dxcc_spotted.connect(self._add_unconfirmed_dxcc_mqtt_spot)
        self._worker.status_changed.connect(self._show_status)
        self._worker.adaptive_changed.connect(self._show_adaptive)
        self._worker.qso_changed.connect(self._show_qso)
        self._worker.ftx1_band_profiles_changed.connect(self._update_ftx1_band_profiles)
        self._worker.hunt_changed.connect(self._show_hunt_state)
        self._worker.rare_station_worked.connect(self._add_rare_station_worked)
        self._worker.session_qso_logged.connect(self._add_session_qso_map_point)
        self._worker.logbook_qso.connect(self.logbooks.received)
        self._worker.wavelog_lotw_changed.connect(self._show_wavelog_lotw_state)
        self._worker.diagnostics_changed.connect(self._show_session_diagnostics)
        self._worker.error.connect(self._show_error)
        self._worker.link_notice.connect(self._link_notice)
        # ``closeEvent`` waits for the worker thread.  A normal queued
        # connection would schedule QThread.quit on the GUI event loop, which
        # is precisely the loop that is waiting.  Run this thread-safe slot in
        # the worker context instead so the event loop can really terminate.
        self._worker.stopped.connect(self._thread.quit, Qt.ConnectionType.DirectConnection)
        self._thread.start()
        if self._store.path.with_name("android-link.dat").is_file():
            self._open_mobile(restore=True)
        self._update_reply_mode_summary()
        self._cluster_timer = QTimer(self)
        self._cluster_timer.setInterval(60_000)
        self._cluster_timer.timeout.connect(self._refresh_cluster)
        self._special_refresh_timer = QTimer(self)
        self._special_refresh_timer.timeout.connect(self._refresh_special_calls)
        self._restart_special_refresh_timer()
        self._wavelog_refresh_timer = QTimer(self)
        self._wavelog_refresh_timer.timeout.connect(self._refresh_wavelog_lotw)
        self._wavelog_refresh_timer.timeout.connect(self._refresh_dx_if_used)
        self._restart_wavelog_refresh_timer()
        self._space_weather_refresh_timer = QTimer(self)
        self._space_weather_refresh_timer.setInterval(15 * 60_000)
        self._space_weather_refresh_timer.timeout.connect(self._refresh_space_weather)
        self._space_weather_refresh_timer.start()
        QTimer.singleShot(0, self._refresh_special_calls)
        if self._settings.wavelog_api_url and self._settings.wavelog_api_token:
            QTimer.singleShot(0, self._refresh_wavelog_lotw)
        if self._settings.pskreporter_mqtt_enabled or self._settings.wavelog_unconfirmed_dxcc_only:
            QTimer.singleShot(0, self._start_pskreporter_mqtt)
        if self._settings.prioritize_favorable_path_in_reply:
            QTimer.singleShot(0, self._refresh_space_weather)
        if version_key(self._current_version) is not None:
            QTimer.singleShot(2_500, self._check_for_updates)

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.title_bar = WindowBar(self, main=True)
        self.setMenuWidget(self.title_bar)
        self.callsign = QLabel(self._settings.local_callsign or "—")
        self.callsign.setObjectName("callsign")
        self.callsign.setTextFormat(Qt.TextFormat.PlainText)
        self.callsign.setFixedHeight(24)
        self.title_bar.identity.addWidget(self.callsign)
        self.connection = QLabel("WSJT-X hors ligne")
        self.connection.setObjectName("statusPill")
        self.connection.setFixedHeight(28)
        self.title_bar.identity.addWidget(self.connection)
        self.mobile_button = QToolButton()
        self.mobile_button.setIcon(symbol("mobile"))
        self.mobile_button.setToolTip("Android")
        self.mobile_button.setAccessibleName("Android")
        self.mobile_button.setEnabled(not self._preview)
        self.mobile_button.clicked.connect(self._open_mobile)
        self.update_button = QToolButton()
        self.update_button.setIcon(symbol("update"))
        self.update_button.setText("MISES À JOUR")
        self.update_button.setToolTip("Vérifier les mises à jour")
        self.update_button.setObjectName("updateButton")
        self.update_button.clicked.connect(self._on_update_button_clicked)
        self.settings_button = QToolButton()
        self.settings_button.setIcon(symbol("settings"))
        self.settings_button.setText("Préférences")
        self.settings_button.setToolTip("Préférences")
        self.settings_button.clicked.connect(lambda: self._edit_settings())
        self.feedback_button = QToolButton()
        self.feedback_button.setIcon(symbol("feedback"))
        self.feedback_button.setText("SIGNALER")
        self.feedback_button.setObjectName("feedbackButton")
        self.feedback_button.setToolTip("Signaler un bug ou proposer une amélioration sur GitHub")
        self.feedback_button.clicked.connect(self._feedback_menu)
        self.about_button = QToolButton()
        self.about_button.setText("ⓘ")
        self.about_button.setFixedSize(28, 28)
        self.about_button.setStyleSheet('QToolButton { font: 17px "Segoe UI Symbol"; padding: 0; }')
        self.about_button.setToolTip("À propos")
        self.about_button.clicked.connect(self._show_about)
        self._about_dialog = None
        for button in (self.about_button, self.feedback_button, self.mobile_button, self.update_button, self.settings_button):
            self.title_bar.actions.addWidget(button)

        console = QFrame()
        console.setObjectName("console")
        instruments = QHBoxLayout(console)
        instruments.setContentsMargins(15, 9, 15, 9)
        instruments.setSpacing(16)
        dial = QVBoxLayout()
        dial.setSpacing(0)
        self.frequency = QLabel("— MHz")
        self.frequency.setObjectName("frequency")
        dial.addWidget(self.frequency)
        context = QHBoxLayout()
        context.setSpacing(12)
        self.mode = QLabel("—")
        self.mode.setObjectName("mode")
        self.band_status = QLabel("—")
        self.band_status.setObjectName("mode")
        self.use_bundle = QPushButton("Utiliser la version intégrée")
        self.use_bundle.clicked.connect(self._choose_bundle)
        self.use_bundle.hide()
        self.ap1_status = QLabel("AP1 non détecté")
        self.ap1_status.setTextFormat(Qt.TextFormat.PlainText)
        self.ap1_status.setObjectName("adaptiveUnavailable")
        for field in (self.mode, self.band_status, self.ap1_status, self.use_bundle):
            context.addWidget(field)
        context.addStretch()
        dial.addLayout(context)
        instruments.addLayout(dial)
        self.decode_scale = DecodeScale()
        instruments.addWidget(self.decode_scale, 1)
        time_box = QVBoxLayout()
        time_box.setSpacing(0)
        clock_title = QLabel("UTC")
        clock_title.setObjectName("panelTitle")
        time_box.addWidget(clock_title)
        time_box.addWidget(UtcClock())
        instruments.addLayout(time_box)
        states = QVBoxLayout()
        states.setSpacing(4)
        self.tx_state = QLabel("—")
        self.tx_state.setObjectName("txState")
        self.tx_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.antenna_indicator = QLabel("SWR  —")
        self.antenna_indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.antenna_indicator.setObjectName("antennaSafety")
        states.addWidget(self.tx_state)
        states.addWidget(self.antenna_indicator)
        instruments.addLayout(states)
        self.arm_button = QPushButton("ARMER")
        self.arm_button.setObjectName("armButton")
        self.arm_button.setAutoDefault(False)
        self.arm_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.arm_button.installEventFilter(self)
        self.arm_button.setToolTip("Autoriser AutoPilot à commander WSJT-X après confirmation")
        self.arm_button.clicked.connect(self._toggle_arm)
        start = QHBoxLayout()
        start.setSpacing(4)
        start.addWidget(QLabel("Départ"))
        self.start_band = QComboBox()
        self.start_band.setObjectName("startBand")
        self.start_band.setToolTip("Bande FT8 à l’armement. Actuelle conserve la fréquence du poste.")
        self.start_band.installEventFilter(self)
        start.addWidget(self.start_band, 1)
        controls = QVBoxLayout()
        controls.setSpacing(4)
        self.start_row = QWidget()
        start.setContentsMargins(0, 0, 0, 0)
        self.start_row.setLayout(start)
        controls.addWidget(self.start_row)
        self.stop_after_button = QPushButton("Arrêter après ce QSO")
        self.stop_after_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stop_after_button.setAutoDefault(False)
        self.stop_after_button.installEventFilter(self)
        self.stop_after_button.setCheckable(True)
        self.stop_after_button.clicked.connect(lambda checked: self.stop_after_requested.emit(checked))
        self.stop_after_button.hide()
        controls.addWidget(self.stop_after_button)
        controls.addWidget(self.arm_button)
        instruments.addLayout(controls)
        layout.addWidget(console)

        adaptive = QFrame()
        adaptive.setObjectName("telemetry")
        adaptive_layout = QVBoxLayout(adaptive)
        adaptive_layout.setContentsMargins(6, 0, 6, 0)
        adaptive_layout.setSpacing(4)
        operational_row = QHBoxLayout()
        operational_row.setSpacing(15)
        self.adaptive_status = QLabel("Stratégie en attente")
        self.adaptive_status.setWordWrap(True)
        self.adaptive_status.setMinimumWidth(146)
        self.tx_period_status = QLabel("Période TX  —")
        self.next_band_status = QLabel("Bande suivante  —")
        self.opportunity_status = QLabel("En attente des premiers décodages")
        self.opportunity_status.setObjectName("opportunityStatus")
        self.opportunity_status.setWordWrap(True)
        reset_adaptive = QPushButton("Réinitialiser la stratégie")
        reset_adaptive.clicked.connect(self.reset_adaptive_requested.emit)
        operational_row.addWidget(self.adaptive_status)
        operational_row.addWidget(self.tx_period_status)
        self.radio_details = QWidget()
        details_layout = QVBoxLayout(self.radio_details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(3)
        operational_row.addStretch()
        operational_row.addWidget(reset_adaptive)
        details_layout.addLayout(operational_row)
        self.show_radio = QPushButton("Détails radio")
        self.show_radio.setCheckable(True)
        self.show_radio.toggled.connect(self.radio_details.setVisible)
        self.radio_details.hide()
        safety_row = QHBoxLayout()
        safety_row.setSpacing(14)
        safety_row.addWidget(self.next_band_status)
        safety_row.addWidget(self.opportunity_status, 1)
        self.excluded_bands = QLabel()
        self.excluded_bands.setWordWrap(True)
        self.excluded_bands.setTextFormat(Qt.TextFormat.PlainText)
        self.excluded_bands.setObjectName("excluded")
        self.excluded_bands.hide()
        safety_row.addWidget(self.excluded_bands)
        self.reset_swr_safety_button = QPushButton("Réinitialiser SWR")
        self.reset_swr_safety_button.setObjectName("resetSwrSafetyButton")
        self.reset_swr_safety_button.setEnabled(False)
        self.reset_swr_safety_button.hide()
        self.reset_swr_safety_button.clicked.connect(self._confirm_reset_swr_safety)
        safety_row.addWidget(self.reset_swr_safety_button)
        safety_row.addWidget(self.show_radio)
        adaptive_layout.addLayout(safety_row)
        self.radio_warning = QLabel()
        self.radio_warning.setWordWrap(True)
        self.radio_warning.setTextFormat(Qt.TextFormat.PlainText)
        self.radio_warning.setStyleSheet("color:#ffc681; font-weight:600;")
        self.radio_warning.hide()
        adaptive_layout.addWidget(self.radio_warning)
        self.ftx1_status = QLabel("")
        self.ftx1_status.setWordWrap(True)
        self.ftx1_status.setTextFormat(Qt.TextFormat.PlainText)
        self.ftx1_status.setObjectName("radioDetail")
        self.ftx1_status.hide()
        self.profiles_button = QPushButton("Profils ALC")
        self.profiles_button.clicked.connect(self._show_profiles)
        self.profiles_button.hide()
        controls_row = QHBoxLayout()
        controls_row.addWidget(self.ftx1_status, 1)
        controls_row.addWidget(self.profiles_button)
        self._profile_control_buttons = (reset_adaptive, self.profiles_button)
        details_layout.addLayout(controls_row)
        adaptive_layout.addWidget(self.radio_details)
        layout.addWidget(adaptive)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.activity_splitter = splitter
        splitter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        splitter.setMinimumHeight(56)
        splitter.setHandleWidth(8)
        splitter.addWidget(self._activity_panel())
        splitter.addWidget(self._rare_worked_panel())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([660, 440])

        reply_page = QWidget()
        reply_layout = QVBoxLayout(reply_page)
        reply_layout.setContentsMargins(0, 0, 0, 0)
        reply_layout.setSpacing(8)
        reply_options = QWidget()
        buttons = QHBoxLayout(reply_options)
        buttons.setContentsMargins(0, 0, 0, 4)
        self.reply_options_button = QPushButton(symbol("settings"), "Filtres de réponse")
        self.reply_options_button.clicked.connect(lambda: self._edit_settings("reply"))
        self.session_map_button = QPushButton(symbol("map"), "Carte QSO · 0")
        self.session_map_button.setToolTip("QSO journalisés pendant cette session AutoPilot")
        self.session_map_button.clicked.connect(self._show_session_qso_map)
        buttons.addWidget(self.reply_options_button)
        buttons.addWidget(self.session_map_button)
        reply_layout.addWidget(splitter, 1)

        diagnostics_panel = QFrame()
        diagnostics_panel.setObjectName("panel")
        diagnostics_layout = QVBoxLayout(diagnostics_panel)
        diagnostics_layout.setContentsMargins(12, 6, 12, 6)
        diagnostics_layout.setSpacing(4)
        counters = QHBoxLayout()
        self.metrics = []
        for caption in ("Sélections", "Réponses", "QSO terminés", "Réussite"):
            label = QLabel(caption)
            label.setObjectName("infoText")
            value = QLabel("—")
            value.setObjectName("metric")
            self.metrics.append(value)
            counters.addWidget(label)
            counters.addWidget(value)
            counters.addStretch()
        self.show_details = QPushButton("Décisions  +")
        self.show_details.setCheckable(True)
        self.show_details.toggled.connect(self._toggle_diagnostics)
        self.report_button = QPushButton("Bilan")
        self.report_button.setEnabled(not self._preview)
        self.report_button.clicked.connect(self._station_report)
        counters.addWidget(self.report_button)
        counters.addWidget(self.show_details)
        diagnostics_layout.addLayout(counters)
        self.session_diagnostics = QLabel("En attente des premiers décodages.")
        self.session_diagnostics.setObjectName("infoText")
        self.session_diagnostics.setWordWrap(True)
        self.session_diagnostic_log = QPlainTextEdit()
        self.session_diagnostic_log.setReadOnly(True)
        self.session_diagnostic_log.setMinimumHeight(36)
        self.session_diagnostic_log.setMaximumHeight(59)
        self.session_diagnostic_log.setPlaceholderText("Les trois dernières décisions apparaîtront ici.")
        diagnostics_layout.addWidget(self.session_diagnostics)
        diagnostics_layout.addWidget(self.session_diagnostic_log)
        self._toggle_diagnostics(False)
        reply_layout.addWidget(diagnostics_panel)
        self.hunt_panel = HuntPanel(language=self.language)
        self.dx_panel = DxPanel(self._settings, self.language, self.hunt_panel, self._preview)
        if not self._preview:
            self.dx_panel.mode_requested.connect(self._change_dx)
            self.dx_panel.refresh.connect(self._refresh_dx)
            self.hunt_panel.refresh_requested.connect(self._refresh_special_calls)
            self.hunt_panel.target_requested.connect(self._start_target_hunt)
            self.hunt_panel.hunt_all_requested.connect(self._start_all_hunt)
            self.hunt_panel.stop_requested.connect(self.hunt_stop_requested.emit)
        self.cq_panel = CqPanel(self._settings, self.language)
        self.cq_panel.applied.connect(self._apply_cq)
        self.cq_panel.timing.clicked.connect(self._edit_cq_timing)
        self.operation_tabs = QTabWidget()
        self.operation_tabs.addTab(reply_page, symbol("reply"), "Réponses")
        self.operation_tabs.addTab(self.dx_panel, symbol("hunt"), "Chasse DX")
        self.operation_tabs.addTab(self.cq_panel, symbol("station"), "CQ")
        self.operation_tabs.setCornerWidget(reply_options, Qt.Corner.TopRightCorner)
        self.operation_tabs.currentChanged.connect(lambda index: reply_options.setVisible(index == 0))
        layout.addWidget(self.operation_tabs, 1)

        working = QFrame()
        working.setObjectName("qsoPanel")
        qso_layout = QHBoxLayout(working)
        qso_layout.setContentsMargins(12, 6, 12, 6)
        self.working_status = QLabel("Aucun QSO en cours")
        self.working_status.setObjectName("qsoState")
        self.working_status.setTextFormat(Qt.TextFormat.PlainText)
        self.working_status.setWordWrap(True)
        qso_layout.addWidget(self.working_status, 1)
        self.qrz_button = QPushButton("QRZ")
        self.qrz_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.qrz_button.clicked.connect(self._open_current_qrz)
        self.qrz_button.hide()
        qso_layout.addWidget(self.qrz_button)
        self.reply_mode_summary = QLabel()
        self.reply_mode_summary.setObjectName("infoText")
        self.reply_mode_summary.setWordWrap(True)
        self.reply_mode_summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        qso_layout.addWidget(self.reply_mode_summary)
        layout.addWidget(working)
        self.setCentralWidget(root)
        self.operation_tabs.currentChanged.connect(self._tab_changed)
        self.cq_panel.selection_changed.connect(self._update_reply_mode_summary)
        self._populate_start_bands()
        self.operation_tabs.setFocus()
        self.setStatusBar(StationStatusBar(self.language))
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().showMessage("En attente de la liaison UDP avec WSJT-X")

    def _language_error(self):
        self.statusBar().showMessage("Échec de l’enregistrement de la langue.", 7000)

    def _translate(self):
        self.language.apply(self)
        self.about_button.setAccessibleName(self.language("À propos"))
        self.start_band.setAccessibleName(self.language("Bande de départ FT8"))
        self._fit_control_buttons()
        self._update_reply_mode_summary()
        self._translate_activity()
        self.hunt_panel.translate_activity()
        self.dx_panel.translate()
        self.cq_panel.refresh()
        self.cq_panel.show_session(self._last_session or {})
        if self._last_qso:
            self._display_contact(*self._last_qso)
        if self._available_update and self.update_button.property("available") and self.update_button.isEnabled():
            self._update_caption(self._available_update.version)
        if self._last_adaptive is not None:
            self._show_adaptive(self._last_adaptive)
        if self._last_session is not None:
            self._show_session_diagnostics(self._last_session)
        self.decode_scale.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "use_bundle"):
            self._bundle_caption()
        if hasattr(self, "show_details"):
            self._fit_session_details()

    def _show_qso(
        self,
        state: str,
        remote: str,
        remote_detail: str,
        stage: str,
        count: int,
        maximum: int,
        remote_cq_count: int,
        remote_cq_maximum: int,
        notice: str,
    ) -> None:
        self._last_qso = state, remote, remote_detail
        self.use_bundle.setEnabled(self._can_choose_bundle())
        self._display_contact(*self._last_qso)

    def _open_current_qrz(self):
        if self._last_qso and self._last_qso[0] != "IDLE" and self._last_qso[1] not in ("", "-"):
            QDesktopServices.openUrl(QUrl("https://www.qrz.com/db/" + quote(self._last_qso[1], safe="")))

    def _display_contact(self, state, remote, remote_detail):
        self.qrz_button.setVisible(state != "IDLE" and remote not in ("", "-"))
        if state == "IDLE" or remote == "-":
            self.working_status.setText(self.language("Aucun QSO en cours"))
            return
        details = remote_detail.split(" / ") if remote_detail and remote_detail != "-" else []
        country = self.language(details[0]) if details and details[0].lower() != "unknown" else ""
        location = details[3] if len(details) > 3 else ""
        self.working_status.setText(f"QSO  ·  {remote}" + (f" {country}" if country else "") + (f" {location}" if location else ""))

    def eventFilter(self, watched, event):
        # Never let a held key or a dialog restoring focus toggle radio control.
        if watched is getattr(self, "start_band", None) and event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        if watched in (getattr(self, "arm_button", None), getattr(self, "stop_after_button", None)) and event.type() in (
            QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease
        ) and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Select):
            if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                LOGGER.info("[GUI] ARM keyboard activation ignored key=%s armed=%s", event.key(), self._armed)
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _tab_mode(self):
        tab = self.operation_tabs.currentWidget()
        if tab is self.cq_panel:
            return self.cq_panel.selection[0]
        if tab is self.dx_panel:
            return "hunt" if self.hunt_panel.is_hunting else "dx"
        return "off"

    def _traffic_label(self, mode):
        if mode in MODES:
            return self.language(MODES[mode][0])
        return self.language({"off": "Réponses", "dx": "Chasse DX", "hunt": "Chasse ciblée"}[mode])

    def _tab_changed(self):
        if self._start_wait.isActive():
            self._cancel_start_wait()
        if not self._armed:
            self._populate_start_bands()
        self._update_reply_mode_summary()

    def _populate_start_bands(self):
        previous = self.start_band.currentData()
        self.start_band.clear()
        self.start_band.addItem(self.language("Actuelle"), "")
        frequencies = {p.band: p.ft8_frequency_hz for p in DEFAULT_BAND_PROFILES}
        for band, modes in self._settings.auto_hop_band_frequencies.items():
            if self._tab_mode() not in MODES and "FT8" in modes:
                frequencies[band] = modes["FT8"]
        for band, frequency in sorted(frequencies.items(), key=lambda item: item[1] or 0):
            if frequency and BandResolver().resolve(frequency) == band:
                self.start_band.addItem(band, band)
                self.start_band.setItemData(self.start_band.count() - 1, f"{frequency / 1e6:.6f} MHz", Qt.ItemDataRole.ToolTipRole)
        self.start_band.setCurrentIndex(max(0, self.start_band.findData(previous)))

    def show_changelog(self, *, offer=False):
        dialog = self.findChild(ChangelogDialog)
        if dialog is None:
            dialog = ChangelogDialog(self)
        if not offer:
            dialog.read_notes()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _open_mobile(self, *, restore=False):
        if self._preview:
            return
        if self.mobile_dialog is None:
            self.mobile_dialog = MobileDialog(self)
        if restore:
            self.mobile_dialog.restore()
        else:
            self.mobile_dialog.show()
            self.mobile_dialog.raise_()
            self.mobile_dialog.activateWindow()

    def _show_about(self):
        if self._about_dialog is None:
            self._about_dialog = AboutDialog(self)
        self._about_dialog.show()
        self._about_dialog.raise_()
        self._about_dialog.activateWindow()

    def _cancel_start_wait(self):
        self._start_wait.stop()
        self._show_armed(self._armed)
        self.statusBar().clearMessage()

    def _start_wait_expired(self):
        self._cancel_start_wait()
        self._link_notice("Fréquence inconnue. Vérifie la liaison CAT et attends la fréquence dans WSJT-X.")

    def _emergency_stop(self) -> None:
        self._stop_generation += 1
        if self._start_wait.isActive():
            self._cancel_start_wait()
        if self._mobile_measuring():
            self.mobile_stop.emit()
        self.disarm_requested.emit("emergency_key")
        self._link_notice("Arrêt TX demandé. Vérifie le retour en réception sur le poste.")

    def _toggle_arm(self) -> None:
        if self._mobile_measuring():
            self.mobile_stop.emit()
            return
        LOGGER.info("[GUI] ARM button clicked current_ui_state=%s", self._armed)
        if self._armed:
            self.disarm_requested.emit("user_request")
            return
        if self._start_wait.isActive():
            self._cancel_start_wait()
            return
        mode = self._tab_mode()
        free = self.cq_panel.selection[1] if mode in MODES else self._settings.cq_free_audio
        band = self.start_band.currentData()
        if band and not self._dial_known:
            # Wait for the confirmation dialog, never queue an automatic ARM.
            LOGGER.info("[GUI] Waiting for WSJT-X Status before confirmation start=%s", band)
            self._start_wait.start(15000)
            self._show_armed(False)
            self.statusBar().showMessage("En attente de la fréquence WSJT-X")
            return
        frequency = self.start_band.currentData(Qt.ItemDataRole.ToolTipRole)
        target = f"{band} · {frequency}"
        prefix = self.language("QSY FT8 sur {} avant le premier appel.", target) + "\n\n" if band else ""
        prefix = self.language("Mode de départ · {}", self._traffic_label(mode)) + "\n\n" + prefix
        if mode not in ("dx", "hunt") and (self.dx_panel.running or self.hunt_panel.is_hunting):
            prefix += self.language("La chasse en cours sera arrêtée.") + "\n\n"
        if mode in MODES:
            prefix += self.language("CQ automatique actif sur les fréquences principales FT8 uniquement. AutoPilot pourra appeler CQ sans correspondant sélectionné.") + "\n\n"
        generation = self._stop_generation
        answer = Prompt.warning(
            self,
            "Armer AutoPilot ?",
            prefix + "AutoPilot pourra envoyer des réponses à WSJT-X et déclencher une émission.\n\n"
            "Le contrôle restera armé jusqu’au désarmement, à la perte de liaison, à la fermeture ou à un défaut de sécurité. Continuer ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        LOGGER.info("[GUI] ARM confirmation result=%r", answer)
        if answer == QMessageBox.StandardButton.Yes:
            if (generation != self._stop_generation or self._armed or self._mobile_measuring() or self._tab_mode() != mode
                    or self.start_band.currentData() != band
                    or (mode in MODES and self.cq_panel.selection != (mode, free))):
                return
            traffic = mode if mode in MODES else "off"
            if not self._apply_cq(traffic, free):
                return
            if mode == "dx" and not self.dx_panel.running:
                if not self._change_dx("start"):
                    return
            elif mode not in ("dx", "hunt"):
                if self.dx_panel.mode != "stop":
                    self._change_dx("stop")
                if self.hunt_panel.is_hunting:
                    self.hunt_stop_requested.emit()
            LOGGER.info("[GUI] ARM requested by operator mode=%s start=%s target=%s", mode, band or "current", frequency)
            self.arm_requested.emit(band or "", mode, free)

    def _update_swr_reset_button(self) -> None:
        self.reset_swr_safety_button.setVisible(self._antenna_reset_available)
        self.reset_swr_safety_button.setEnabled(self._antenna_reset_available and not self._armed and not self._mobile_measuring())

    def _confirm_reset_swr_safety(self) -> None:
        generation = self._stop_generation
        answer = Prompt.warning(
            self,
            "Réinitialiser la protection SWR ?",
            "Cette action efface toutes les bandes exclues et l'état d'arrêt SWR, puis réarme AutoPilot.\n\n"
            "Aucun accord ni test de bande ne sera lancé. La protection SWR restera active dès la prochaine émission.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        LOGGER.info("[GUI] SWR safety reset confirmation result=%r", answer)
        if answer == QMessageBox.StandardButton.Yes and generation == self._stop_generation:
            self.reset_swr_safety_requested.emit()

    def _show_profiles(self):
        if self._preview:
            return
        dialog = self.findChild(ProfilesDialog) or ProfilesDialog(self, self._worker)
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def _station_report(self):
        # Leave the disarm controls accessible while inspecting a report.
        dialog = self.findChild(ReportDialog)
        if dialog is None:
            dialog = ReportDialog(self, self._worker)
        else:
            dialog.load()
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def _launch_problem(self, problem: bool) -> None:
        self._ap1_launch_problem = problem
        self._show_ap1_revision((self._last_adaptive or {}).get("wsjtx_revision"))

    def _can_choose_bundle(self) -> bool:
        return (not self._preview and not self._armed and not self._start_wait.isActive()
                and not self._mobile_measuring() and (not self._last_qso or self._last_qso[0] == "IDLE")
                and (not self.connection.property("online") or self.tx_state.property("state") == "RX"))

    def _choose_bundle(self) -> None:
        if not self._can_choose_bundle():
            return
        if not verified_bundle():
            Prompt.warning(self, "WSJT-X AP1", "AP1 intégré absent ou modifié. Réinstallez FT8 AutoPilot.")
            return
        buttons = QMessageBox.StandardButton
        answer = Prompt.question(self, "WSJT-X AP1",
                                 "Utiliser AP1 intégré au prochain démarrage ? Fermez ensuite WSJT-X en réception et relancez AutoPilot. Aucun processus ne sera arrêté.",
                                 buttons.Yes | buttons.Cancel, buttons.Cancel)
        if answer != buttons.Yes or not self._can_choose_bundle():
            return
        settings = replace(self._settings, launch_wsjtx_with_autopilot=True, wsjtx_executable_path="")
        try:
            self._store.save(settings)
        except OSError:
            self._show_error("Impossible d’enregistrer le choix de WSJT-X.")
            return
        # No backend restart here. It would reset session protections or close a managed WSJT-X.
        self._settings = settings
        self.statusBar().showMessage(self.language("AP1 intégré sélectionné. Fermez WSJT-X en réception et relancez AutoPilot."), 15000)

    def _edit_cq_timing(self):
        dialog = CqTimingDialog(self, self._settings)
        try:
            if not dialog.exec() or self._armed or self._start_wait.isActive() or self._mobile_measuring():
                return
            changes = dialog.changes()
            settings = replace(self._settings, **changes)
            if settings == self._settings:
                return
            if not self._preview:
                self._store.save(settings)
            self._settings = settings
            self.cq_timing_requested.emit(changes)
        except OSError:
            self._show_error("Impossible d’enregistrer le rythme CQ.")
        finally:
            dialog.deleteLater()

    def _apply_cq(self, mode: str, free_audio: bool) -> bool:
        if self._armed or self._start_wait.isActive() or self._mobile_measuring():
            return False
        if (mode, free_audio) == (self._settings.cq_mode, self._settings.cq_free_audio):
            return True
        settings = replace(self._settings, cq_mode=mode, cq_free_audio=free_audio)
        if not self._preview:
            try:
                self._store.save(settings)
            except OSError:
                self.statusBar().showMessage("Impossible d’enregistrer le mode. AutoPilot reste désarmé.", 6000)
                return False
        self._settings = settings
        if mode != "off" or not self.cq_panel.dirty:
            self.cq_panel.load(settings)
        self.cq_panel.show_session({})
        self._update_reply_mode_summary()
        self.traffic_requested.emit(mode, free_audio)
        return True

    def _edit_settings(self, page: str = "station") -> None:
        dialog = SettingsDialog(self._settings, self, self._ap1_available)
        if self._preview:
            dialog.preview()
        else:
            dialog.settings_applied.connect(self._apply_settings)
        dialog.show_page(page)
        dialog.exec()
        dialog.deleteLater()

    def _feedback_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction(self.language("Créer un ZIP local sans envoi"), self._export_local_report)
        menu.addAction(self.language("Ouvrir le formulaire GitHub"), self._open_feedback_form)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.feedback_button.mapToGlobal(self.feedback_button.rect().bottomLeft()))

    def _export_local_report(self) -> None:
        from wsjtx_autopilot.logging_setup import export_diagnostic

        try:
            path = export_diagnostic(AppPaths.from_environment().ensure_directories(), self._settings)
        except Exception as exc:
            LOGGER.exception("Diagnostic export failed")
            Prompt.critical(self, "Échec de l’export", str(exc))
            return
        Prompt.information(self, "Diagnostic exporté", self.language("Fichier ZIP créé dans {}", path))

    def _open_feedback_form(self) -> None:
        url = QUrl(feedback_issue_url(self._build_metadata))
        if not QDesktopServices.openUrl(url):
            LOGGER.error("[GUI] unable to open feedback form url=%s", url.toString())
            Prompt.warning(
                self,
                "Signalement impossible",
                "Le navigateur n'a pas pu être ouvert. Ouvre manuellement la page des issues du projet sur GitHub.",
            )
            return
        LOGGER.info("[GUI] feedback form opened")
        self.statusBar().showMessage("Formulaire de signalement ouvert sur GitHub.", 6_000)

    def _apply_settings(self, settings: UserSettings, *, restoring: bool = False, persisted: bool = False) -> None:
        previous = self._settings
        # A normal edit must not replace a profile learned while the dialog was open.
        if not restoring:
            settings.ftx1_band_profiles = deepcopy(previous.ftx1_band_profiles)
        changed = {f.name for f in fields(settings) if getattr(previous, f.name) != getattr(settings, f.name)}
        if not changed:
            return
        if changed & {"local_callsign", "wsjtx_log_path"}:
            if report := self.findChild(ReportDialog):
                report.close()
        if self._start_wait.isActive():
            self._cancel_start_wait()
        if not persisted:
            self._store.save(settings)
        self._settings = settings
        if restoring or changed & {"cq_mode", "cq_free_audio"}:
            self.cq_panel.load(settings)
            self.cq_panel.show_session({})
        self._populate_start_bands()
        if changed & {"wavelog_api_url", "wavelog_api_token", "autolog_wave_profile", "local_callsign", "cty_dat_path"}:
            self.dx_panel.set_log(None)
            self.dx_log_received.emit(None)
            self._refresh_dx_if_used()
        if restoring:
            self.dx_panel.load(settings)
        if restoring and (profiles := self.findChild(ProfilesDialog)):
            profiles.close()
        if changed & (LOG_FIELDS | {"local_callsign", "wavelog_api_url", "wavelog_api_token", "udp_port", "wsjtx_log_path"}):
            self.logbooks.configure(settings)
        if changed <= LOG_FIELDS | {"wavelog_api_url", "wavelog_api_token", "wavelog_lotw_refresh_minutes"}:
            if "wavelog_lotw_refresh_minutes" in changed:
                self._restart_wavelog_refresh_timer()
            if settings.wavelog_unconfirmed_dxcc_only and changed & {"wavelog_api_url", "wavelog_api_token"}:
                self._refresh_wavelog_lotw()
            self.statusBar().showMessage("Carnets mis à jour.", 5000)
            return
        self.callsign.setText(settings.local_callsign or "—")
        self._update_reply_mode_summary()
        live = {
            "rare_stations_only": self.rare_stations_only_requested,
            "prioritize_favorable_path_in_reply": self.favorable_path_priority_requested,
            "wavelog_unconfirmed_dxcc_only": self.unconfirmed_dxcc_only_requested,
            "exclude_previously_worked_calls": self.exclude_worked_history_requested,
        }
        tracking = {"prioritize_special_calls_in_reply", "pskreporter_mqtt_enabled"}
        if changed <= live.keys() | tracking:
            # The former Reply menu could be used during a QSO. Keep this path
            # independent of the full backend restart and its safety disarm.
            if changed & tracking:
                self.reply_rare_tracking_requested.emit(
                    settings.pskreporter_mqtt_enabled, settings.prioritize_special_calls_in_reply
                )
            for field, signal in live.items():
                if field in changed:
                    signal.emit(getattr(settings, field))
            if "wavelog_unconfirmed_dxcc_only" in changed and settings.wavelog_unconfirmed_dxcc_only:
                self._refresh_wavelog_lotw()
            self.statusBar().showMessage("Filtres de réponse mis à jour.", 5000)
        else:
            self.dx_panel.set_mode("stop")
            self._update_reply_mode_summary()
            if self._pskreporter_mqtt:
                self._pskreporter_mqtt.dx_enabled = False
            self._dx_retry.stop()
            self.hunt_panel.set_hunting(False)
            self.hunt_stop_requested.emit()
            set_file_log_level(settings.logging_level)
            self._dial_known = False
            self.apply_settings_requested.emit(settings)
            if self.dx_panel.state == "ready":
                self.dx_log_received.emit(self.dx_panel.log)
            self._restart_special_refresh_timer()
            self._restart_wavelog_refresh_timer()
            self._refresh_special_calls()
            self._refresh_wavelog_lotw()
            self.statusBar().showMessage("Préférences enregistrées. AutoPilot redémarre désarmé.", 6000)
        self._reconcile_reply_pollers(previous)

    def _reconcile_reply_pollers(self, previous: UserSettings) -> None:
        settings = self._settings
        if self.dx_panel.running and not self._cluster_timer.isActive():
            self._cluster_timer.start()
            self._refresh_cluster()
        elif not self.dx_panel.running:
            self._cluster_timer.stop()
        needs_mqtt = self.dx_panel.running or settings.pskreporter_mqtt_enabled or settings.wavelog_unconfirmed_dxcc_only
        was_mqtt = previous.pskreporter_mqtt_enabled or previous.wavelog_unconfirmed_dxcc_only
        if needs_mqtt and (not was_mqtt or self._pskreporter_mqtt is None):
            self._start_pskreporter_mqtt()
        elif needs_mqtt and self._pskreporter_mqtt is not None:
            self._pskreporter_mqtt.set_discovery_bands(self._unconfirmed_dxcc_discovery_bands())
        elif not needs_mqtt and (was_mqtt or self._pskreporter_mqtt is not None):
            self._stop_pskreporter_mqtt()
        if settings.prioritize_favorable_path_in_reply and not previous.prioritize_favorable_path_in_reply:
            self._refresh_space_weather()

    def _update_ftx1_band_profiles(self, profiles: dict[str, dict[str, int]]) -> None:
        self._settings.ftx1_band_profiles = deepcopy(profiles)
        self._store.save(self._settings)
        self.statusBar().showMessage(self.language("Profils mis à jour"), 5000)

    def _selected_station(self) -> str | None:
        row = self.candidates.currentRow()
        item = self.candidates.item(row, 0) if row >= 0 else None
        return item.text() if item is not None else None

    def _ignore_selected(self) -> None:
        station = self._selected_station()
        if station:
            self.ignore_requested.emit(station)
            self.statusBar().showMessage(self.language("{} ignoré pendant {} minutes", station, self._settings.ignore_minutes), 5000)

    def _blacklist_selected(self) -> None:
        station = self._selected_station()
        if not station:
            return
        self._settings.blacklist.add(station)
        self._store.save(self._settings)
        self.apply_settings_requested.emit(self._settings)
        self.statusBar().showMessage(self.language("{} ajouté à la liste noire · Redémarrage désarmé", station), 5000)

    def _link_notice(self, message: str) -> None:
        self.statusBar().showMessage(self.language.message(message), 12000)

    def _show_error(self, message: str) -> None:
        self.statusBar().showMessage(self.language.message(message))
        Prompt.critical(self, "Erreur du moteur AutoPilot", message)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QApplication.instance().installEventFilter(self._emergency_key)

    def hideEvent(self, event) -> None:
        QApplication.instance().removeEventFilter(self._emergency_key)
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._start_wait.stop()
        if self._preview:
            event.accept()
            return
        # Queue the stop before waiting on any network or update thread.
        self.disarm_requested.emit("application shutdown")
        if self.mobile_dialog:
            self.mobile_dialog.shutdown()
        LOGGER.info("[SHUTDOWN] requested")
        self.logbooks.closing = True
        self._cluster_timer.stop()
        self._special_refresh_timer.stop()
        self._wavelog_refresh_timer.stop()
        self._space_weather_refresh_timer.stop()
        self._dx_retry.stop()
        if self._dx_poller is not None:
            self._dx_poller.requestInterruption()
        self._stop_pskreporter_mqtt()
        if self._special_call_poller is not None and self._special_call_poller.isRunning():
            self._special_call_poller.requestInterruption()
        if self._wavelog_lotw_poller is not None and self._wavelog_lotw_poller.isRunning():
            self._wavelog_lotw_poller.requestInterruption()
        if self._space_weather_poller is not None and self._space_weather_poller.isRunning():
            self._space_weather_poller.requestInterruption()
        if self._update_check_poller is not None and self._update_check_poller.isRunning():
            self._update_check_poller.requestInterruption()
        if self._update_download_poller is not None and self._update_download_poller.isRunning():
            self._update_download_poller.requestInterruption()
        # Every external poller has a bounded socket/request timeout.  They
        # are asked to stop before waiting so they cannot leave a hidden
        # Python/Qt process behind after the main window disappears.
        if self._pskreporter_mqtt is not None and self._pskreporter_mqtt.isRunning():
            self._pskreporter_mqtt.wait(11_000)
        if self._special_call_poller is not None and self._special_call_poller.isRunning():
            self._special_call_poller.wait(6_000)
        if self._wavelog_lotw_poller is not None and self._wavelog_lotw_poller.isRunning():
            self._wavelog_lotw_poller.wait(9_000)
        if self._space_weather_poller is not None and self._space_weather_poller.isRunning():
            self._space_weather_poller.wait(6_000)
        if self._update_check_poller is not None and self._update_check_poller.isRunning():
            self._update_check_poller.wait(9_000)
        if self._update_download_poller is not None and self._update_download_poller.isRunning():
            self._update_download_poller.wait(22_000)
        if self._dx_poller is not None:
            self._dx_poller.wait(9000)
        self.stop_requested.emit()
        if not self._thread.wait(8_000):
            # Do not hide the window while a radio-owning backend is still
            # alive.  Keeping it visible makes the incomplete shutdown clear
            # and avoids the locked executable symptom on the next update.
            LOGGER.error("[SHUTDOWN] backend thread did not stop within timeout")
            self.statusBar().showMessage("Arrêt en cours : backend radio encore actif. Réessaie dans quelques secondes.")
            event.ignore()
            return
        lingering = [
            name
            for name, poller in (
                ("MQTT", self._pskreporter_mqtt),
                ("Wavelog DX", self._dx_poller),
                ("indicatifs spéciaux", self._special_call_poller),
                ("Wavelog", self._wavelog_lotw_poller),
                ("NOAA", self._space_weather_poller),
                ("mise à jour", self._update_check_poller),
                ("téléchargement mise à jour", self._update_download_poller),
            )
            if poller is not None and poller.isRunning()
        ]
        if lingering:
            LOGGER.error("[SHUTDOWN] pollers still running: %s", ", ".join(self.language(name) for name in lingering))
            self.statusBar().showMessage(self.language("Arrêt en cours · Services encore actifs · {}", ", ".join(self.language(name) for name in lingering)))
            event.ignore()
            return
        if not self.logbooks.stop():
            self.statusBar().showMessage("Envoi au carnet en cours. Fermeture automatique après l’envoi.")
            self.logbooks.close_when_done = True
            event.ignore()
            return
        LOGGER.info("[SHUTDOWN] complete")
        event.accept()

    def _apply_style(self) -> None:
        apply_main_window_style(self)

    def _fit_control_buttons(self) -> None:
        fit_control_buttons(self._profile_control_buttons)

