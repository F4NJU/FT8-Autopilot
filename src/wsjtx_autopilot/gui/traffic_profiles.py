"""Choose an operating profile before startup or from Station preferences."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from wsjtx_autopilot.config.traffic_profiles import PRESETS, TrafficProfiles, profile_name, restore, snapshot

from .cq_panel import MODES
from .language import Language
from .settings_pages import hint
from .station_tools import ToolDialog
from .window_frame import Prompt

_TITLE = "Profils de trafic"
_CURRENT = ("current", "")
_PREVIOUS = ("previous", "")
_BUSY = "Désarme AutoPilot et attends la fin des opérations en cours. Les exclusions ROS restent protégées."
_ERROR = "Écriture impossible. Vérifie le dossier des préférences et rouvre les profils."
_TAKEN = "Ce nom existe déjà. Choisis un autre nom."
_INVALID = "Saisis un nom de profil de 1 à 48 caractères."


def _button(text, handler, *, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    if primary:
        button.setObjectName("save")
    button.clicked.connect(handler)
    return button


class ProfileNameDialog(ToolDialog):
    def __init__(self, parent, old=None):
        super().__init__(parent, "Renommer le profil" if old else "Enregistrer le profil actuel", (450, 206))
        self.old = old
        self.field = QLineEdit(old or "")
        self.field.setPlaceholderText("Nom du profil")
        self.field.setAccessibleName("Nom du profil")
        self.field.setMaxLength(48)
        self.field.selectAll()
        self.body.addWidget(self.field)
        self.warning = hint("")
        self.body.addWidget(self.warning)
        self.footer().insertWidget(0, _button("Enregistrer", self.accept, primary=True))
        self.field.returnPressed.connect(self.accept)
        self.language.changed.connect(self.render)
        self.render()
        self.field.setFocus()

    def render(self):
        self.language.apply(self)

    def accept(self):
        try:
            self.name = profile_name(self.field.text())
        except ValueError:
            self.warning.setText(self.language(_INVALID))
            return
        if any(other != self.old and other.casefold() == self.name.casefold() for other in self.parent().library.named):
            self.warning.setText(self.language(_TAKEN))
            return
        super().accept()


class TrafficProfileDialog(ToolDialog):
    check_requested = Signal()

    def __init__(self, parent, store, settings, *, main=None, first_run=False):
        super().__init__(parent, _TITLE, (766, 525))
        self.store = store
        self.current = deepcopy(settings)
        self.main = main
        self.pending = None
        self.library = TrafficProfiles(store.path)
        if main is not None:
            self.check_requested.connect(main._worker.check_profile_ready)
            main._worker.profile_ready.connect(self._checked)
        self.setStyleSheet(self.styleSheet() + """
            QLabel#profileTitle { font-size: 19px; font-weight: 600; color: #eaf3fa; }
            QLabel#choice { font-size: 16px; font-weight: 600; color: #ccf866; }
            QListWidget#profileList { background:#111923; border:1px solid #303d4e; border-radius:7px; padding:4px; }
            QListWidget#profileList::item { padding:8px; border-radius:4px; color:#d5deeb; }
            QListWidget#profileList::item:selected { background:#283f43; color:#ccf866; }
            QListWidget#profileList::item:disabled { color:#8ca1b6; padding:5px; font-size:11px; }
            QLabel#profileWarning { color:#ffbd83; }
        """)
        heading = QLabel("Choisis tes réglages de départ" if first_run else
                         "Garder tes réglages ou changer de profil ?" if main is None else "Tes profils de trafic")
        heading.setObjectName("profileTitle")
        heading.setWordWrap(True)
        self.body.addWidget(heading)
        self.body.addWidget(hint("Le poste, les protections, les exclusions et les comptes restent communs à tous les profils."))
        columns = QHBoxLayout()
        columns.setSpacing(18)
        self.body.addLayout(columns, 1)
        self.list = QListWidget()
        self.list.setObjectName("profileList")
        self.list.setAccessibleName(_TITLE)
        self.list.setMinimumWidth(222)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        columns.addWidget(self.list, 2)
        details = QVBoxLayout()
        columns.addLayout(details, 3)
        self.name = QLabel()
        self.name.setObjectName("choice")
        self.name.setWordWrap(True)
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        details.addWidget(self.name)
        self.description = hint("")
        details.addWidget(self.description)
        self.summary = hint("")
        self.summary.setObjectName("status")
        details.addWidget(self.summary)
        self.note = hint("")
        details.addWidget(self.note)
        self.actions = QWidget()
        operations = QHBoxLayout(self.actions)
        operations.setContentsMargins(0, 0, 0, 0)
        operations.addWidget(_button("Renommer", self.rename))
        operations.addWidget(_button("Remplacer", self.overwrite))
        operations.addWidget(_button("Supprimer", self.remove))
        details.addWidget(self.actions)
        details.addStretch()
        self.save_before = QCheckBox("Enregistrer aussi mes réglages actuels sous un nom")
        details.addWidget(self.save_before)
        self.warning = hint("")
        self.warning.setObjectName("profileWarning")
        self.warning.hide()
        self.body.addWidget(self.warning)
        footer = QHBoxLayout()
        self.body.addLayout(footer)
        self.save_as = _button("Enregistrer le profil actuel", self.save)
        self.keep = _button("Garder mes réglages" if main is None else "Fermer", self.reject)
        self.apply = _button("Utiliser ce profil", self.choose, primary=True)
        footer.addWidget(self.save_as)
        footer.addStretch()
        footer.addWidget(self.keep)
        footer.addWidget(self.apply)
        self.list.currentRowChanged.connect(self._preview)
        self.language.changed.connect(self.translate)
        self.translate()
        self.keep.setFocus()

    @property
    def key(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else _CURRENT

    def translate(self):
        self.language.apply(self)
        self._populate(self.key)

    def _populate(self, selected):
        t = self.language
        with QSignalBlocker(self.list):
            self.list.clear()

            def item(label, key=None):
                entry = QListWidgetItem(label, self.list)
                if key is None:
                    entry.setFlags(Qt.ItemFlag.NoItemFlags)
                else:
                    entry.setToolTip(label)
                    entry.setData(Qt.ItemDataRole.UserRole, key)
                    if key == selected:
                        self.list.setCurrentItem(entry)

            item(t("Réglages actuels"), _CURRENT)
            item(t("PRÉRÉGLAGES"))
            for index, preset in enumerate(PRESETS):
                item(t(preset.title), ("preset", index))
            if self.library.previous is not None or self.library.named:
                item(t("MES PROFILS"))
            if self.library.previous is not None:
                item(t("Avant le dernier changement"), _PREVIOUS)
            for name in sorted(self.library.named, key=str.casefold):
                item(name, ("named", name))
            if not self.list.currentItem():
                self.list.setCurrentRow(0)
        self._preview()

    def _candidate(self):
        kind, value = self.key
        if kind == "current":
            return self.current
        if kind == "preset":
            return PRESETS[value].apply(self.current)
        data = self.library.previous if kind == "previous" else self.library.named[value]
        return restore(self.current, data)

    def _preview(self):
        self.warning.hide()
        t = self.language
        kind, value = self.key
        target = self._candidate()
        self.name.setText(self.list.currentItem().text())
        if kind == "current":
            description = "Continue avec tes réglages actuels ou enregistre-les pour les retrouver plus tard."
        elif kind == "preset":
            description = PRESETS[value].description
        else:
            description = "Ce profil reprend les réponses, les filtres, le CQ, la chasse DX et la rotation."
        self.description.setText(t(description))
        strategy = {"signal": "Meilleur signal", "distance": "Distance", "score": "Score"}

        def total(repeats):
            return str(repeats + 1) if repeats >= 0 else t("Sans limite")

        bands = (target.forced_band_hop_bands if target.forced_band_hopping_enabled
                 else target.allowed_auto_hop_bands if target.automatic_band_hopping_enabled else [])
        def compare(field, display):
            before, after = display(getattr(self.current, field)), display(getattr(target, field))
            return after if before == after else f"{before} → {after}"

        rows = [t("Appels sans réponse · {}", compare("max_call_repeats", total)),
                t("Émissions par étape · {}", compare("max_exchange_repeats", total)),
                t("Classement · {}", compare("selection_strategy", lambda value: t(strategy[value])))]
        if kind != "preset":
            rows += [t("Rotation · {}", " / ".join(bands) if bands else t("Désactivée")),
                     t("Mode CQ · {}", t(MODES[target.cq_mode][0]) if target.cq_mode in MODES else t("Désactivé"))]
        self.summary.setText("\n".join(rows))
        current = snapshot(self.current)
        changed = snapshot(target) != current
        if kind == "current":
            match = next((name for name, profile in self.library.named.items() if profile == current), None)
            note = "Les nombres incluent la première émission."
            if match:
                self.name.setText(t("Réglages actuels · {}", match))
        elif not changed:
            note = "Ces réglages sont déjà appliqués."
        else:
            note = "Tu pourras revenir au profil précédent, même sans lui donner de nom."
            if kind == "preset":
                note = t("Seuls les deux plafonds et le classement changent.") + " " + t(note)
        self.note.setText(t(note))
        self.actions.setVisible(kind == "named")
        self.apply.setVisible(kind != "current")
        self.apply.setEnabled(changed)
        self.save_before.setVisible(changed)

    def _warn(self, text):
        self.warning.setText(self.language(text))
        self.warning.show()

    def _ask_name(self, old=None):
        dialog = ProfileNameDialog(self, old)
        try:
            return dialog.name if dialog.exec() else None
        finally:
            dialog.deleteLater()

    def _confirm(self, message):
        buttons = QMessageBox.StandardButton
        return Prompt.question(self, _TITLE, self.language(message, self.key[1]),
                               buttons.Yes | buttons.Cancel, buttons.Cancel) == buttons.Yes

    def save(self):
        name = self._ask_name()
        if name:
            self._manage(lambda: self.library.save(name, self.current))

    def rename(self):
        name = self._ask_name(self.key[1])
        if name:
            self._manage(lambda: self.library.rename(self.key[1], name))

    def overwrite(self):
        if self._confirm("Remplacer « {} » par les réglages actuels ?"):
            self._manage(lambda: self.library.save(self.key[1], self.current, overwrite=True))

    def remove(self):
        if self._confirm("Supprimer le profil « {} » ? Les réglages actuels resteront en place."):
            self._manage(lambda: self.library.delete(self.key[1]))

    def _manage(self, operation):
        try:
            name = operation()
        except (OSError, ValueError):
            self._warn(_ERROR)
            return
        self._populate(("named", name) if name else _CURRENT)

    def choose(self):
        if self.pending is not None or not self.apply.isEnabled() or self.key == _CURRENT:
            return
        save_as = self._ask_name() if self.save_before.isChecked() else None
        if self.save_before.isChecked() and save_as is None:
            return
        if self.main is None:
            self._switch(self.current, save_as)
        elif self._ready():
            self.pending = (self.main._stop_generation, save_as)
            self.setEnabled(False)
            self.check_requested.emit()

    def _ready(self):
        main = self.main
        if not main._can_choose_bundle() or main.dx_panel.running:
            self._warn(_BUSY)
            return False
        if (main.cq_panel.dirty or main.dx_panel.targets.text().strip().upper() != main._settings.dx_targets
                or main.dx_panel.order.currentData() != main._settings.dx_order):
            self._warn("Applique ou annule les changements en attente dans CQ ou Chasse DX.")
            return False
        if snapshot(main._settings) != snapshot(self.current):
            self._warn("Les réglages ont changé. Rouvre les profils pour les actualiser.")
            return False
        return True

    def _checked(self, ready):
        request, self.pending = self.pending, None
        if request is None or not self.isVisible():
            return
        self.setEnabled(True)
        generation, save_as = request
        if not ready or generation != self.main._stop_generation:
            self._warn(_BUSY)
        elif self._ready():
            self._switch(self.main._settings, save_as)

    def _switch(self, current, save_as):
        try:
            target = self.library.activate(self.store, current, self._candidate(), save_as)
        except (OSError, ValueError, RuntimeError):
            self._warn(_ERROR)
            return
        if self.main is not None:
            self.main._apply_settings(target, restoring=True, persisted=True)
        self.accept()


def open_profiles(parent, store, settings, *, main=None, first_run=False):
    try:
        dialog = TrafficProfileDialog(parent, store, settings, main=main, first_run=first_run)
    except (OSError, ValueError):
        Prompt.warning(parent, _TITLE, "Profils indisponibles. Tes réglages actuels sont conservés.")
        return False
    try:
        return bool(dialog.exec())
    finally:
        dialog.deleteLater()


def offer_profiles(store, settings, *, first_run):
    owner = QWidget()
    owner.language = Language(store.path.with_name("interface.ini"))
    open_profiles(owner, store, settings, first_run=first_run)
