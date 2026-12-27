"""Qt adapter for the Android remote. Only this GUI thread touches widgets."""

from __future__ import annotations

import io
import logging
import re
import secrets
import time
from dataclasses import replace
from datetime import datetime, timezone

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkInterface
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton

from wsjtx_autopilot import __version__
from wsjtx_autopilot.config.windows import valid_window
from wsjtx_autopilot.engine.adaptive import PRIMARY_FT8_DIALS
from wsjtx_autopilot.mobile import LEASE_SECONDS, Lease, MobileLink, Request, load_pairing, private_address, save_pairing

from .ap1_version import EXPECTED_REVISION
from .station_tools import ToolDialog

LOGGER = logging.getLogger(__name__)


def rotation(settings):
    return ("manual", "auto", "timed", "both")[
        int(settings.automatic_band_hopping_enabled) + 2 * int(settings.forced_band_hopping_enabled)
    ]


def rotation_settings(settings, mode):
    if mode not in ("manual", "auto", "timed", "both"):
        return None
    auto, timed = mode in ("auto", "both"), mode in ("timed", "both")
    if auto and not settings.allowed_auto_hop_bands:
        return None
    if timed and (not settings.forced_band_hop_bands or settings.forced_band_hop_interval_minutes <= 0
                  or not all(valid_window(w) for w in settings.rotation_windows.values())):
        return None
    return replace(settings, automatic_band_hopping_enabled=auto, forced_band_hopping_enabled=timed)


FILTERS = ("exclude_previously_worked_calls", "rare_stations_only", "prioritize_favorable_path_in_reply",
           "prioritize_special_calls_in_reply", "wavelog_unconfirmed_dxcc_only")


def band_plan(settings, value, bands):
    """Apply one complete plan. Retain the PC's UTC windows and the user's order."""
    parts = value.split("|")
    if len(parts) != 4 or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9])?", parts[1]):
        return None
    mode, minutes, *lists = parts
    if not 0.1 <= float(minutes) <= 1440:
        return None
    auto, timed = (item.split(",") if item else [] for item in lists)
    for group in (auto, timed):
        if len(set(group)) != len(group) or not set(group) <= set(bands):
            return None
    if set(settings.rotation_windows) - set(timed):
        # Do not silently drop a UTC restriction when deselecting a band.
        return None
    return rotation_settings(replace(settings, allowed_auto_hop_bands=auto, forced_band_hop_bands=timed,
                                     forced_band_hop_interval_minutes=float(minutes)), mode)


class MobileDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, "Android", (495, 575))
        self.pc = window
        self.path = window._store.path.with_name("android-link.dat")
        self.saved = None
        self.save_failed = False
        if self.path.is_file():
            try:
                self.saved = load_pairing(self.path)
            except Exception:
                LOGGER.warning("Android pairing unavailable")
        self.link = None
        self.lease = Lease()
        self.context = ""
        self.previous = None
        self.reset_notice = None
        self.heartbeat = ""
        self.address = QComboBox()
        for address in sorted({a.toString() for a in QNetworkInterface.allAddresses()}):
            if private_address(address) and not address.startswith("127."):
                self.address.addItem(address)
        if self.saved:
            self.address.setCurrentText(self.saved["host"])
        self.body.addWidget(self.address)
        self.toggle = QPushButton()
        self.toggle.setObjectName("save")
        self.toggle.clicked.connect(self.toggle_server)
        self.body.addWidget(self.toggle)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.qr, 1)
        self.allow = QCheckBox("Autoriser les commandes depuis Android")
        self.allow.toggled.connect(self.permission_changed)
        self.body.addWidget(self.allow)
        self.warning = QLabel(
            "Lecture seule par défaut. Après un armement depuis Android, une perte de liaison de 8 s déclenche "
            "une demande d’arrêt TX et le désarmement. Gardez le téléphone ouvert et surveillez le poste."
        )
        self.warning.setWordWrap(True)
        self.body.addWidget(self.warning)
        self.auto = QCheckBox("Rétablir la liaison et ces droits au lancement d’AutoPilot")
        self.auto.setChecked(bool(self.saved and self.saved.get("auto")))
        self.auto.toggled.connect(self.persist)
        self.body.addWidget(self.auto)
        self.forget = QPushButton("Révoquer le téléphone")
        self.forget.clicked.connect(self.revoke)
        self.footer().insertWidget(0, self.forget)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.language.changed.connect(self.render)
        self.render()

    def restore(self):
        if self.saved and self.saved.get("auto") and self.address.currentText() == self.saved["host"]:
            self.toggle_server()

    def persist(self):
        if not self.link or not self.link.paired:
            return
        self.saved = dict(self.link.credentials(), auto=self.auto.isChecked(), control=self.allow.isChecked())
        try:
            save_pairing(self.path, self.saved)
            self.save_failed = False
        except Exception:
            self.save_failed = True
            LOGGER.warning("Failed to save Android pairing")

    def revoke(self):
        self.shutdown()
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            self.status.setText(self.language("Suppression impossible. Vérifiez le fichier de liaison."))
            return
        self.saved = None
        self.save_failed = False
        self.auto.setChecked(False)
        self.render()

    def render(self):
        self.language.apply(self)
        self.address.setEnabled(self.link is None)
        self.toggle.setEnabled(self.address.count() > 0)
        self.forget.setEnabled(self.path.is_file() or bool(self.saved) or bool(self.link and self.link.paired))
        caption = "Reprendre la liaison" if self.saved else "Afficher le QR code"
        self.toggle.setText(self.language("Arrêter la liaison" if self.link else caption))
        self.allow.setEnabled(bool(self.link and self.link.paired))
        self.refresh()

    def refresh(self):
        link = self.link
        t = self.language
        if not link:
            self.status.setText(t("Choisissez l’adresse privée du PC sur le réseau du téléphone."
                                  if self.address.count() else "Aucune adresse IPv4 privée disponible."))
            self.qr.setText(t("Liaison désactivée"))
        elif link.paired:
            if not self.saved:
                self.persist()
            self.forget.setEnabled(True)
            self.allow.setEnabled(True)
            live = time.monotonic() - link.last_seen < LEASE_SECONDS and link.last_seen > 0
            self.status.setText(t("Téléphone connecté" if live else "En attente du téléphone associé"))
            self.qr.setText(t("Commandes autorisées" if self.allow.isChecked() else "Lecture seule"))
            if self.save_failed:
                self.status.setText(t("Sauvegarde de la liaison impossible."))
        else:
            remaining = max(0, int(link.pair_until - time.monotonic()))
            if remaining:
                self.status.setText(t("Scannez ce code dans FT8 AutoPilot sur Android. Expiration dans {} s.", remaining))
            else:
                self.shutdown()
                self.status.setText(t("QR code expiré. Générez un nouveau code."))

    def toggle_server(self):
        if self.link:
            self.auto.setChecked(False)
            self.shutdown()
            return
        try:
            import segno

            self.link = MobileLink(self.address.currentText(), saved=self.saved)
            if self.saved:
                self.allow.setChecked(bool(self.saved.get("control") and self.auto.isChecked()))
                self.pc.mobile_button.setText("Android")
                self.timer.start(125)
                self.render()
                return
            image = io.BytesIO()
            segno.make_qr(self.link.qr, error="m").save(image, kind="png", scale=4, border=4)
            pixmap = QPixmap()
            if not pixmap.loadFromData(image.getvalue()):
                raise ValueError("QR")
            self.qr.setPixmap(pixmap)
        except (OSError, ImportError, ValueError):
            LOGGER.exception("Mobile link startup failed")
            self.shutdown()
            self.status.setText(self.language("Liaison indisponible. Vérifiez le réseau et le port TCP 47836."))
            return
        self.pc.mobile_button.setText("Android")
        self.timer.start(125)
        self.render()

    def permission_changed(self):
        self.lease.revoked = True
        self.lease = Lease()
        self.context = ""
        self.heartbeat = ""
        self.persist()
        self.refresh()

    def shutdown(self):
        self.timer.stop()
        self.lease.revoked = True
        self.lease = Lease()
        self.heartbeat = self.context = ""
        if self.link:
            self.link.close()
            self.link = None
        self.allow.setChecked(False)
        self.pc.mobile_button.setText("")
        self.render()

    def poll(self):
        link = self.link
        if not link:
            return
        self.refresh()
        if self.reset_notice is not None:
            current = QApplication.activeModalWidget()
            if current is not self.reset_notice:
                self.reset_notice = None
            elif ((self.pc._last_adaptive or {}).get("mobile_radio") or {}).get("code") == "cleared" and not self.pc._antenna_reset_available:
                self.reset_notice = None
                current.accept()
        if self.link is None:
            return
        # A late reconnect can never revive an existing radio lease.
        if self.lease.until and not self.lease.valid():
            self.lease.revoked = True
            self.lease = Lease()
            self.context = ""
            self.heartbeat = ""
        for _ in range(4):
            if link.pending.empty():
                return
            req = link.pending.get_nowait()
            try:
                if time.monotonic() >= req.deadline:
                    req.result = {"error": "timeout"}
                    continue
                link.last_seen = time.monotonic()
                # A one-way link must not keep an unattended remote session armed.
                if req.action == "state" and self.allow.isChecked():
                    if self.heartbeat and secrets.compare_digest(req.value, self.heartbeat):
                        self.lease.until = link.last_seen + LEASE_SECONDS
                    self.heartbeat = secrets.token_hex(16)
                req.result = self.dispatch(req)
                if req.action == "state":
                    req.result["heartbeat"] = self.heartbeat
            except Exception:
                LOGGER.exception("Android command refused")
                req.result = {"error": "failed"}
            finally:
                req.done.set()

    def snapshot(self):
        w = self.pc
        a = w._last_adaptive or {}
        radio = a.get("ftx1") or {}
        contact = w._last_qso or ("IDLE", "", "")
        points = w._session_qso_points
        last = points[-1] if points else None
        bands = [w.start_band.itemData(i) for i in range(1, w.start_band.count())]
        notice = w.dx_panel.notice
        if notice:
            window = w._settings.pskreporter_mqtt_spot_max_age_seconds + 60 if notice[0] == "listen" else 60
            if not 0 <= (datetime.now(timezone.utc) - notice[3]).total_seconds() < window:
                notice = None
        session = w._last_session or {}
        state = w.cq_panel.values[0].text() if session.get("cq") else ""
        trace = w._tx_summary(session) if session.get("tx_wait") else ""
        data = {
            "watchAvailable": True, "version": __version__, "call": w._settings.local_callsign,
            "online": bool(w.connection.property("online")),
            "frequency": w.frequency.text(), "band": w.band_status.text(), "mode": w.mode.text(),
            "tx": w.tx_state.property("state") or "", "armed": w._armed, "ap1": a.get("wsjtx_revision") or "",
            "power": radio.get("power_watts"), "swr": radio.get("swr"), "alc": radio.get("alc"),
            "safety": (a.get("antenna_safety") or {}).get("level", ""), "pttUnknown": bool(radio.get("ptt_unconfirmed")),
            "traffic": w._settings.cq_mode, "rotation": rotation(w._settings), "bands": bands,
            "start": w.start_band.currentData() or "", "next": a.get("next_band") or "",
            "dx": w.dx_panel.mode, "spot": notice[1] if notice and notice[0] in ("listen", "local") else "",
            "after": bool(a.get("stop_after_qso")), "priorities": list(a.get("session_priority") or ()),
            "station": "" if contact[0] == "IDLE" else contact[1], "detail": "" if contact[0] == "IDLE" else contact[2],
            "stage": contact[0], "logged": len(points), "last": last.callsign if last else "",
            "cq": "\n".join(filter(None, (trace, state, w.cq_panel.diagnostic.text(), *w._refusal_lines(session))))[:560],
            "control": self.allow.isChecked() and not w._preview,
            "decodes": list(w.mobile_decodes)[:32],
        }
        safety = a.get("antenna_safety") or {}
        settings = w._settings
        plan = dict(auto=list(settings.allowed_auto_hop_bands), timed=list(settings.forced_band_hop_bands),
                    minutes=settings.forced_band_hop_interval_minutes, windows=dict(settings.rotation_windows))
        data.update(plan=plan, primary=PRIMARY_FT8_DIALS, operation=a.get("mobile_radio") or {},
                    excluded=list(safety.get("excluded_bands") or ()), recovering=bool(safety.get("recovering")),
                    limit=settings.ftx1_swr_limit, protection=settings.ftx1_swr_protection_enabled,
                    meters=bool(radio.get("hamlib_enabled")), rig=radio.get("radio_model") or "",
                    filters="".join("1" if getattr(settings, field) else "0" for field in FILTERS),
                    current=a.get("current_band") or "", ignoreMinutes=settings.ignore_minutes)
        idle = (data["online"] and w._dial_known and data["tx"] == "RX" and not w._armed
                and data["ap1"] == EXPECTED_REVISION and not w.cq_panel.dirty and not w._start_wait.isActive()
                and not data["pttUnknown"] and not data["operation"].get("busy") and not a.get("band_changing_to")
                and not data["recovering"] and data["stage"] == "IDLE")
        data["canReset"] = idle and (bool(data["excluded"]) or data["safety"] == "fault")
        data["ready"] = idle and data["safety"] != "fault"
        data["canTest"] = (data["ready"] and data["protection"] and data["meters"] and data["mode"] == "FT8"
                           and data["current"] not in data["excluded"] and "FTX-1" in data["rig"]
                           and data["frequency"] == f"{PRIMARY_FT8_DIALS.get(data['current'], 0) / 1e6:.6f} MHz")
        signature = tuple(data[k] for k in ("online", "call", "frequency", "mode", "armed", "traffic", "rotation",
                                            "ap1", "ready", "start", "dx", "control", "canReset", "canTest", "safety",
                                            "excluded", "plan", "filters", "limit", "protection", "operation"))
        if self.previous != signature or not self.context:
            self.previous = signature
            self.context = secrets.token_hex(12)
        data["context"] = self.context
        return data

    def dispatch(self, req: Request):
        data = self.snapshot()
        action, value = req.action, req.value
        if action == "watch":
            # Never grant a heartbeat or command context to a background notification reader.
            return {k: data[k] for k in ("online", "armed", "safety", "spot", "logged", "last", "excluded", "pttUnknown")}
        if action == "state":
            return data
        if not data["control"]:
            return {"error": "readonly"}
        w = self.pc
        if action == "stop":
            self.context = ""
            w.mobile_stop.emit()
            return {"accepted": True}
        modal = QApplication.activeModalWidget()
        blocked = modal is not None and not (action == "swrReset" and modal.property("swrNotice"))
        if (not self.lease.valid() or not req.context or self.context != req.context or blocked
                or w._start_wait.isActive() or w.cq_panel.dirty):
            return {"error": "stale"}
        self.context = ""
        if action in ("swrReset", "swrTest", "qsy"):
            valid = ((action == "swrReset" and value == "reset" and data["canReset"])
                     or (action == "swrTest" and value == "5W" and data["canTest"])
                     or (action == "qsy" and data["ready"] and data["mode"] == "FT8" and value in PRIMARY_FT8_DIALS
                         and value not in data["excluded"]))
            if not valid:
                return {"error": "busy"}
            if action == "swrReset":
                self.reset_notice = modal
            w.mobile_radio.emit(self.lease, action, value, data["frequency"], req.deadline)
        elif action == "after" and w._armed and value in ("on", "off"):
            w.stop_after_requested.emit(value == "on")
        elif action == "arm" and data["ready"]:
            if value != data["start"] or (value and value not in data["bands"]):
                return {"error": "stale"}
            if (value or data["current"]) in data["excluded"]:
                return {"error": "busy"}
            w.mobile_arm.emit(self.lease, value, data["frequency"], req.deadline)
        elif action == "ignore" and re.fullmatch(r"[A-Z0-9/]{3,15}", value) and any(
                value == row[4] for row in data["decodes"]):
            w.ignore_requested.emit(value)
        elif action == "filters" and re.fullmatch(r"[01]{5}", value):
            w._apply_settings(replace(w._settings, **{key: flag == "1" for key, flag in zip(FILTERS, value)}))
        elif action == "priority" and re.fullmatch(r"[A-Z0-9/]{3,15}", value) and (
            value in data["priorities"] or any(value == row[4] for row in data["decodes"])
        ):
            w.priority_requested.emit(value)
        elif action == "dx" and value in ("start", "stop", "pause") and data["online"]:
            if value == "start" and (w.dx_panel.targets.text() != w._settings.dx_targets
                                     or w.dx_panel.order.currentData() != w._settings.dx_order):
                return {"error": "stale"}
            w._change_dx(value)
        elif not data["ready"]:
            return {"error": "busy"}
        elif action == "band" and (value in data["bands"] or value == ""):
            w.start_band.setCurrentIndex(w.start_band.findData(value))
        elif action == "traffic" and value in ("off", "cq", "mix", "alternate"):
            if data["excluded"]:
                return {"error": "busy"}
            if not w._apply_cq(value, w._settings.cq_free_audio):
                return {"error": "busy"}
        elif action in ("rotation", "plan"):
            settings = (rotation_settings(w._settings, value) if action == "rotation"
                        else band_plan(w._settings, value, data["bands"]))
            if not settings:
                return {"error": "invalid"}
            w._store.save(settings)
            w._settings = settings
            w.mobile_rotation.emit(settings)
            w._update_reply_mode_summary()
        else:
            return {"error": "invalid"}
        LOGGER.info("[ANDROID] requested action=%s", action)
        return {"accepted": True}
