"""Opt-in, single-phone TLS link. No station objects or Qt calls on network threads."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import queue
import secrets
import socketserver
import ssl
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

PORT = 47836
LEASE_SECONDS = 8
PAIR_SECONDS = 120
NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8")))


def private_address(host: str) -> bool:
    try:
        address = ipaddress.IPv4Address(host)
        return any(address in net for net in NETWORKS)
    except ValueError:
        return False


def _identity(saved=None):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    if saved:
        key = serialization.load_der_private_key(base64.b64decode(saved["identity"]), password=None)
    else:
        key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "FT8 AutoPilot")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=30)).sign(key, hashes.SHA256())
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    password = secrets.token_bytes(32).hex().encode()
    with tempfile.TemporaryDirectory() as folder:
        pem = Path(folder) / "station.pem"
        pem.write_bytes(certificate.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(password)
        ))
        ctx.load_cert_chain(pem, password=password)
    # Pin the public key so renewing the self-signed certificate preserves pairing.
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    private = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return ctx, hashlib.sha256(spki).hexdigest(), base64.b64encode(private).decode()


def load_pairing(path: Path):
    import win32crypt

    return json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])


def save_pairing(path: Path, data: dict):
    import win32crypt

    encrypted = win32crypt.CryptProtectData(json.dumps(data).encode(), "FT8 Android", None, None, None, 1)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(encrypted)
    temp.replace(path)


@dataclass
class Request:
    action: str
    value: str
    context: str
    deadline: float = field(default_factory=lambda: time.monotonic() + 1.5)
    result: dict = field(default_factory=dict)
    done: threading.Event = field(default_factory=threading.Event)


class Lease:
    """Only a remote arm creates a watchdog obligation in the radio worker."""

    def __init__(self):
        self.until = 0.0
        self.revoked = False

    def valid(self) -> bool:
        return not self.revoked and time.monotonic() < self.until


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(3)
            with self.server.tls.wrap_socket(self.request, server_side=True) as conn:
                with conn.makefile("rb") as stream:
                    line = stream.readline(2049)
                if len(line) > 2048 or not line.endswith(b"\n"):
                    return
                result = self.server.exchange(json.loads(line))
                conn.sendall(json.dumps(result, allow_nan=False, separators=(",", ":")).encode() + b"\n")
        except (OSError, ValueError, RecursionError):
            return


class MobileLink(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False

    def __init__(self, host: str, port: int = PORT, *, saved=None):
        if not private_address(host):
            raise ValueError("private address required")
        self.tls, self.pin, self.identity = _identity(saved)
        self.pending = queue.Queue(maxsize=4)
        self._slots = threading.BoundedSemaphore(6)
        self._lock = threading.Lock()
        self.pair_code = secrets.token_urlsafe(32)
        self.pair_until = time.monotonic() + PAIR_SECONDS
        self.paired = bool(saved)
        self._token = bytes.fromhex(saved["token"]) if saved else b""
        self.last_seen = 0.0
        self.closed = False
        super().__init__((host, port), _Handler)
        self.thread = threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True, name="FT8 mobile")
        self.thread.start()

    @property
    def qr(self):
        host, port = self.server_address
        return f"FT8AP1|{host}|{port}|{self.pin}|{self.pair_code}"

    def credentials(self):
        if not self.paired or self.closed:
            raise ValueError("Not paired")
        return {"host": self.server_address[0], "identity": self.identity, "token": self._token.hex()}

    def verify_request(self, request, client_address):
        return private_address(client_address[0]) and self._slots.acquire(blocking=False)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def exchange(self, message):
        if not isinstance(message, dict):
            return {"error": "invalid"}
        token, action, value, context = (message.get(k, "") for k in ("key", "action", "value", "context"))
        if not all(isinstance(s, str) and len(s) <= 128 and s.isascii() for s in (token, action, value, context)):
            return {"error": "invalid"}
        with self._lock:
            if self.closed:
                return {"error": "offline"}
            if action == "pair" and not self.paired and time.monotonic() < self.pair_until:
                if secrets.compare_digest(token, self.pair_code):
                    secret = secrets.token_urlsafe(32)
                    self._token = hashlib.sha256(secret.encode()).digest()
                    self.pair_code = ""
                    self.paired = True
                    return {"key": secret}
            if not self.paired or not secrets.compare_digest(hashlib.sha256(token.encode()).digest(), self._token):
                return {"error": "denied"}
        item = Request(action, value, context)
        try:
            self.pending.put_nowait(item)
        except queue.Full:
            return {"error": "busy"}
        if not item.done.wait(1.6):
            return {"error": "timeout"}
        return item.result

    def close(self):
        with self._lock:
            self.closed = True
            self._token = b""
            self.pair_code = ""
        self.shutdown()
        self.server_close()
