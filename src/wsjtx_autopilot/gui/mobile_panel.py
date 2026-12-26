"""Qt adapter for the Android remote. Only this GUI thread touches widgets."""

from __future__ import annotations

import io
import logging
import re
import secrets
import time
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkInterface
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton

from wsjtx_autopilot import __version__
from wsjtx_autopilot.config.windows import valid_window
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
        data = {
            "version": __version__, "call": w._settings.local_callsign, "online": bool(w.connection.property("online")),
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
            "cq": w.cq_panel.diagnostic.text()[:240], "control": self.allow.isChecked() and not w._preview,
            "decodes": list(w.mobile_decodes)[:32],
        }
        data["ready"] = (data["online"] and w._dial_known and data["tx"] == "RX" and not w._armed
                         and data["ap1"] == EXPECTED_REVISION and not w.cq_panel.dirty
                         and not w._start_wait.isActive() and not data["pttUnknown"] and data["safety"] != "fault")
        signature = tuple(data[k] for k in ("online", "call", "frequency", "mode", "armed", "traffic", "rotation",
                                            "ap1", "ready", "start", "dx", "control"))
        if self.previous != signature or not self.context:
            self.previous = signature
            self.context = secrets.token_hex(12)
        data["context"] = self.context
        return data

    def dispatch(self, req: Request):
        data = self.snapshot()
        action, value = req.action, req.value
        if action == "state":
            return data
        if not data["control"]:
            return {"error": "readonly"}
        w = self.pc
        if action == "stop":
            self.context = ""
            w.mobile_stop.emit()
            return {"accepted": True}
        if (not self.lease.valid() or not req.context or self.context != req.context or QApplication.activeModalWidget()
                or w._start_wait.isActive() or w.cq_panel.dirty):
            return {"error": "stale"}
        self.context = ""
        if action == "after" and w._armed and value in ("on", "off"):
            w.stop_after_requested.emit(value == "on")
        elif action == "arm" and data["ready"]:
            if value != data["start"] or (value and value not in data["bands"]):
                return {"error": "stale"}
            w.mobile_arm.emit(self.lease, value, data["frequency"], req.deadline)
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
            w._apply_cq(value, w._settings.cq_free_audio)
        elif action == "rotation" and (settings := rotation_settings(w._settings, value)):
            w._apply_settings(settings)
        else:
            return {"error": "invalid"}
        LOGGER.info("[ANDROID] requested action=%s", action)
        return {"accepted": True}
