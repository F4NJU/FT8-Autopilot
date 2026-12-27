"""Loopback and offline GUI tests. Nothing opens a radio or sends WSJT-X commands."""
import hashlib
import json
import queue
import socket
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.config import UserSettings
from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.gui.mobile_panel import MobileDialog, rotation, rotation_settings
from wsjtx_autopilot.gui.worker import BackendWorker
from wsjtx_autopilot.mobile import Lease, MobileLink, Request, load_pairing, private_address, save_pairing


def exchange(server, action, token, pin):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # Verify the QR key below, before sending anything.
    with socket.create_connection(server.server_address, timeout=4) as raw, context.wrap_socket(raw) as sock:
        cert = x509.load_der_x509_certificate(sock.getpeercert(binary_form=True))
        spki = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        assert hashlib.sha256(spki).hexdigest() == pin
        sock.sendall(json.dumps({"action": action, "key": token}).encode() + b"\n")
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())


def test_single_use_pairing_and_restart():
    server = MobileLink("127.0.0.1", 0)
    try:
        _, _, _, pin, code = server.qr.split("|")
        assert exchange(server, "state", "", pin) == {"error": "denied"}
        secret = exchange(server, "pair", code, pin)["key"]
        assert exchange(server, "pair", code, pin) == {"error": "denied"}
        saved = server.credentials()
        assert secret not in json.dumps(saved)
    finally:
        server.close()
    assert server.exchange({"key": secret}) == {"error": "offline"}
    server = MobileLink("127.0.0.1", 0, saved=saved)
    try:
        assert exchange(server, "state", code, pin) == {"error": "denied"}
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(exchange, server, "state", secret, pin)
            req = server.pending.get(timeout=3)
            assert req.action == "state"
            req.result = {"online": True}
            req.done.set()
            assert result.result(timeout=3) == req.result
    finally:
        server.close()


def test_expired_code_and_private_binding():
    assert private_address("100.99.0.7") and private_address("192.168.4.2")
    for address in ("0.0.0.0", "8.8.8.8", "100.128.0.1", "localhost", "::"):
        with pytest.raises(ValueError):
            MobileLink(address, 0)
    server = MobileLink("127.0.0.1", 0)
    try:
        server.pair_until = time.monotonic() - 1
        assert server.exchange({"action": "pair", "key": server.pair_code}) == {"error": "denied"}
        assert server.exchange({"key": None}) == {"error": "invalid"}
        assert not server.paired
    finally:
        server.close()


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI")
def test_pairing_not_saved_in_plaintext(tmp_path):
    path = tmp_path / "android-link.dat"
    data = {"identity": "simulated station identity", "token": "test digest", "control": False}
    save_pairing(path, data)
    assert b"simulated station identity" not in path.read_bytes()
    assert b"test digest" not in path.read_bytes()
    assert load_pairing(path) == data
    assert not path.with_suffix(".tmp").exists()


def test_rotation_keeps_station_lists():
    settings = UserSettings()
    assert rotation_settings(settings, "auto") is None
    assert rotation_settings(settings, "unknown") is None
    settings.allowed_auto_hop_bands = ["20m", "15m"]
    changed = rotation_settings(settings, "auto")
    assert rotation(changed) == "auto"
    assert changed.allowed_auto_hop_bands == ["20m", "15m"]
    assert rotation(settings) == "manual"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for name in ("APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    return QApplication.instance() or QApplication([])


def test_control_requires_consent_fresh_state_and_matching_ap1(isolated, tmp_path):
    with patch("wsjtx_autopilot.gui.main_window.list_supported_radios", return_value=[]):
        window = MainWindow(preview=True)
    try:
        window._store.path = tmp_path / "settings.json"
        window._show_connection(True)
        panel = MobileDialog(window)
        window._preview = False  # Preview created no worker. Observe only local test signals.
        arms, stops = [], []
        window.mobile_arm.connect(lambda *args: arms.append(args))
        window.mobile_stop.connect(lambda: stops.append(True))
        initial = panel.snapshot()
        assert "identity" not in initial and "token" not in initial and "settings" not in initial
        assert panel.dispatch(Request("stop", "", "")) == {"error": "readonly"}
        panel.allow.setChecked(True)
        panel.link = Mock(paired=True, last_seen=0, pending=queue.Queue())
        panel.saved = {"host": "127.0.0.1"}

        def poll(ack):
            request = Request("state", ack, "")
            panel.link.pending.put_nowait(request)
            panel.poll()
            assert request.done.is_set()
            return request.result

        first = poll("")
        watch = Request("watch", first["heartbeat"], "")
        panel.link.pending.put_nowait(watch)
        panel.poll()
        assert watch.done.is_set() and "online" in watch.result
        assert not {"context", "heartbeat", "control", "call", "decodes"} & watch.result.keys()
        assert not panel.lease.valid()
        data = poll(first["heartbeat"])
        assert panel.lease.valid()
        deadline = panel.lease.until
        watch = Request("watch", data["heartbeat"], "")
        panel.link.pending.put_nowait(watch)
        panel.poll()
        assert panel.lease.until == deadline and panel.heartbeat == data["heartbeat"]
        poll(first["heartbeat"])
        assert panel.lease.until == deadline
        panel.link = None
        assert data["ready"]
        assert panel.dispatch(Request("arm", "", initial["context"])) == {"error": "stale"}
        assert panel.dispatch(Request("arm", data["start"], data["context"])) == {"accepted": True}
        assert panel.dispatch(Request("arm", data["start"], data["context"])) == {"error": "stale"}
        window._last_adaptive["wsjtx_revision"] = "AP1-old"
        data = panel.snapshot()
        assert not data["ready"]
        assert panel.dispatch(Request("arm", data["start"], data["context"])) == {"error": "busy"}
        assert panel.dispatch(Request("stop", "", "")) == {"accepted": True}
        panel.allow.setChecked(False)
        assert len(arms) == len(stops) == 1
        assert not arms[0][0].valid()
        assert not panel.path.exists()
    finally:
        window._preview = True
        window.close()


def test_watchdog_only_stops_remote_arm(isolated):
    worker = BackendWorker(UserSettings())
    worker._runtime = Mock()
    worker.disarm = Mock()
    worker._check_phone_lease()
    worker._phone_lease = Lease()
    worker._phone_lease.until = time.monotonic() + 8
    worker._check_phone_lease()
    worker.disarm.assert_not_called()
    worker._phone_lease.until = time.monotonic() - 1
    worker._check_phone_lease()
    worker._check_phone_lease()
    worker._runtime.fail_safe_disarm.assert_called_once()
    worker.disarm.assert_called_once_with("android_stop")


def test_phone_measurement_requires_idle_rx_and_pc_stop_does_not_arm(isolated, tmp_path):
    with patch("wsjtx_autopilot.gui.main_window.list_supported_radios", return_value=[]):
        window = MainWindow(preview=True)
    try:
        window._store.path = tmp_path / "settings.json"
        window._show_connection(True)
        panel = MobileDialog(window)
        window._preview = False
        stops, radio, arms = [], [], []
        window.mobile_radio.connect(lambda *args: radio.append(args))
        window.mobile_stop.connect(lambda: stops.append(True))
        window.arm_requested.connect(lambda: arms.append(True))
        panel.allow.setChecked(True)
        panel.lease.until = time.monotonic() + 8
        window._last_adaptive["ftx1"]["hamlib_enabled"] = True
        data = panel.snapshot()
        assert data["canTest"]
        assert panel.dispatch(Request("swrTest", "50W", data["context"])) == {"error": "busy"}
        data = panel.snapshot()
        assert panel.dispatch(Request("swrTest", "5W", data["context"])) == {"accepted": True}
        assert len(radio) == 1
        snapshot = dict(window._last_adaptive, mobile_radio={"action": "swrTest", "busy": True})
        window._show_adaptive(snapshot)
        assert not panel.snapshot()["canTest"]
        assert window.arm_button.text() == window.language("ARRÊT TX")
        window._toggle_arm()
        assert stops == [True] and not arms
        window._show_adaptive(dict(snapshot, mobile_radio={}, antenna_safety={"level": "fault", "excluded_bands": ["20m"]}))
        data = panel.snapshot()
        assert data["canReset"] and not data["canTest"] and not data["ready"]
        assert panel.dispatch(Request("swrReset", "reset", data["context"])) == {"accepted": True}
        assert len(radio) == 2 and not arms
    finally:
        window._preview = True
        window.close()


def test_phone_receives_localized_cq_margins_and_refusals(isolated):
    window = MainWindow(preview=True)
    panel = MobileDialog(window)
    try:
        stats = dict(outcomes=["CQ · aucun écart de 90 Hz"], gaps=[], margin=75, margins=(75, 67),
                     decode_ms=40, nearest=1460, current=1500, minimum=90, listen=15, opportunity=30)
        window._show_session_diagnostics(dict(cq=("CQ · écoute", 0), cq_stats=stats,
                                              refusals=(("F1ABC", "working DL1ABC"),)))
        text = panel.snapshot()["cq"]
        assert "75/67 Hz" in text and "40/90 Hz" in text and "30 s" in text
        assert "F1ABC" in text and "en QSO avec DL1ABC" in text
        assert "F1ABC" in window.session_diagnostic_log.toPlainText()
        window.language.choose("en")
        assert "Possible slot in 30 s" in panel.snapshot()["cq"]
        window._show_session_diagnostics({})
        assert not panel.snapshot()["cq"]
    finally:
        panel.close()
        window.close()
