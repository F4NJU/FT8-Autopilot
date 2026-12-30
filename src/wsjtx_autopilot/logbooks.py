"""Opt-in destinations for WSJT-X QSOLogged events. No radio or GUI dependencies."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .config import AppPaths, UserSettings
from .wavelog.client import WavelogV2Client
from .worked.bands import BandResolver
from .wsjtx.models import QsoLoggedPacket

LABELS = {"adif": "ADIF", "udp": "Log4OM", "qrz": "QRZ", "wave": "Wavelog", "lotw": "LoTW"}
LOG_FIELDS = {name for name in UserSettings.__dataclass_fields__ if name.startswith("autolog_")}


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _tag(key: str, raw: str) -> str:
    # ADI uses printable ASCII. In particular a comment may not inject a second record.
    value = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode()
    value = re.sub(r"[^\x20-\x7e]|[<>]", " ", value).strip()
    return f"<{key}:{len(value)}>{value}" if value else ""


def _record_identity(packet: QsoLoggedPacket, station: str):
    call = packet.dx_call.strip().upper()
    my_call = packet.my_call.strip().upper()
    if not my_call or my_call != station.strip().upper():
        raise ValueError("station")
    mode = packet.mode.strip().upper()
    band = BandResolver().resolve(packet.tx_frequency)
    start, end = _utc(packet.time_on), _utc(packet.time_off)
    if (not band or end < start or not re.fullmatch(r"[A-Z0-9/]{3,32}", call)
            or not re.fullmatch(r"[A-Z0-9/]{3,32}", my_call) or not re.fullmatch(r"[A-Z0-9-]{1,16}", mode)):
        raise ValueError("qso")
    key = f"{my_call}|{call}|{start:%Y%m%d%H%M%S}|{band}|{mode}"
    return key, call, my_call, start, end, band, mode


def contact_key(packet: QsoLoggedPacket, station: str) -> str:
    """Validate a local history entry without creating an outgoing ADIF payload."""
    return _record_identity(packet, station)[0]


def record(packet: QsoLoggedPacket, station: str) -> tuple[str, str]:
    key, call, my_call, start, end, band, mode = _record_identity(packet, station)
    fields = {
        "CALL": call, "STATION_CALLSIGN": my_call, "OPERATOR": packet.operator_call,
        "QSO_DATE": start.strftime("%Y%m%d"), "TIME_ON": start.strftime("%H%M%S"),
        "QSO_DATE_OFF": end.strftime("%Y%m%d"), "TIME_OFF": end.strftime("%H%M%S"),
        "BAND": band, "FREQ": f"{packet.tx_frequency / 1_000_000:.6f}",
        "MODE": "MFSK" if mode == "FT4" else mode, "SUBMODE": "FT4" if mode == "FT4" else "",
        "GRIDSQUARE": packet.dx_grid, "MY_GRIDSQUARE": packet.my_grid,
        "RST_SENT": packet.report_sent, "RST_RCVD": packet.report_received,
        "STX_STRING": packet.exchange_sent, "SRX_STRING": packet.exchange_received,
        "PROP_MODE": packet.propagation_mode, "SAT_NAME": packet.satellite, "SAT_MODE": packet.satellite_mode,
        "TX_PWR": packet.tx_power if re.fullmatch(r"\d+(?:\.\d+)?", packet.tx_power) else "",
        "NAME": packet.name, "COMMENT": packet.comments,
    }
    return key, "".join(_tag(k, v) for k, v in fields.items()) + "<EOR>"


def tqsl_default() -> str:
    for root in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.getenv(root):
            for folder in ("TrustedQSL", "TrustedQSL/bin"):
                path = Path(os.environ[root]) / folder / "tqsl.exe"
                if path.is_file():
                    return str(path)
    return ""


def validate(s: UserSettings) -> tuple[str, str] | None:
    if not any(getattr(s, "autolog_" + k) for k in LABELS):
        return None
    if not re.fullmatch(r"[A-Z0-9/]{3,32}", s.local_callsign.strip().upper()):
        return "callsign", "Renseigne ton indicatif de station avant d’activer un carnet."
    if s.autolog_qrz and not s.autolog_qrz_api_key:
        return "autolog_qrz_api_key", "Indique la clé API de ton carnet QRZ."
    if s.autolog_wave:
        try:
            parts = urlsplit(s.wavelog_api_url)
            _ = parts.port
        except ValueError:
            return "wavelog_api_url", "Utilise une URL Wavelog HTTPS, ou HTTP sur cet ordinateur."
        if (not parts.hostname or parts.username is not None or parts.query or parts.fragment
                or not (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")))):
            return "wavelog_api_url", "Utilise une URL Wavelog HTTPS, ou HTTP sur cet ordinateur."
        if not s.wavelog_api_token:
            return "wavelog_api_token", "Indique un jeton Wavelog avec le droit qso:write."
        if s.autolog_wave_profile < 1:
            return "autolog_wave_profile", "Indique le numéro du profil de station Wavelog."
    if s.autolog_udp and (s.autolog_udp_port == s.udp_port or not 1 <= s.autolog_udp_port <= 65535):
        return "autolog_udp_port", "Utilise un port différent du port UDP de WSJT-X."
    if s.autolog_lotw:
        path = Path(s.autolog_tqsl_path)
        if not path.is_absolute() or path.name.lower() not in ("tqsl.exe", "tqsl") or not path.is_file():
            return "autolog_tqsl_path", "Sélectionne le programme TQSL installé sur cet ordinateur."
        if not s.autolog_location or s.autolog_location.startswith("-"):
            return "autolog_location", "Indique le nom exact de la station configurée dans TQSL."
    if s.autolog_adif:
        path = Path(s.autolog_adif_path)
        paths = AppPaths.from_environment()
        if (not path.is_absolute() or path.suffix.lower() not in (".adi", ".adif") or not path.parent.is_dir()
                or path.is_dir() or path.name.lower() == "wsjtx_log.adi"
                or path.resolve() == paths.resolve_adif_path(s.wsjtx_log_path).resolve()):
            return "autolog_adif_path", "Choisis un fichier .adi ou .adif distinct du journal WSJT-X."
    return None


@dataclass(frozen=True)
class Destination:
    kind: str
    address: str
    token: str = field(default="", repr=False)
    profile: str = ""

    def identity(self, station: str) -> str:
        # Bind retries to the original account, profile and station without storing credentials.
        raw = json.dumps([station, self.kind, self.address, self.profile, self.token])
        return hashlib.sha256(raw.encode()).hexdigest()


def destinations(s: UserSettings) -> list[Destination]:
    result = []
    if s.autolog_adif:
        result.append(Destination("adif", s.autolog_adif_path))
    if s.autolog_udp:
        result.append(Destination("udp", str(s.autolog_udp_port)))
    if s.autolog_qrz:
        result.append(Destination("qrz", "https://logbook.qrz.com/api", s.autolog_qrz_api_key))
    if s.autolog_wave:
        base = WavelogV2Client._normalize_base_url(s.wavelog_api_url)
        result.append(Destination("wave", base + "/qso", s.wavelog_api_token, str(s.autolog_wave_profile)))
    if s.autolog_lotw:
        result.append(Destination("lotw", s.autolog_tqsl_path, profile=s.autolog_location))
    return result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(target: Destination, adif: str) -> str:
    headers = {"User-Agent": f"FT8-AutoPilot/{__version__}"}
    if target.kind == "qrz":
        data = urlencode({"KEY": target.token, "ACTION": "INSERT", "ADIF": adif}).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        headers.update({"Content-Type": "application/json", "Authorization": "Bearer " + target.token})
        data = json.dumps({"import_type": "adif", "station_profile_id": int(target.profile), "adif": adif}).encode()
    request = Request(target.address, data, headers)
    with build_opener(_NoRedirect()).open(request, timeout=8) as response:
        raw = response.read(65536).decode("utf-8")
    if target.kind == "qrz":
        payload = parse_qs(raw.strip())
        if payload.get("RESULT") == ["OK"] and payload.get("COUNT", ["1"]) == ["1"]:
            return "ok"
        return "auth" if payload.get("RESULT") == ["AUTH"] else "rejected"
    summary = json.loads(raw)["data"]
    if summary.get("imported") == 1:
        return "ok"
    return "duplicate" if summary.get("skipped") == 1 else "rejected"


def deliver(target: Destination, adif: str) -> str:
    """Only return stable codes. HTTP bodies, API keys and TQSL output must never reach logs."""
    try:
        if target.kind == "adif":
            with Path(target.address).open("ab") as stream:
                stream.write((adif + "\r\n").encode("ascii"))
            return "ok"
        if target.kind == "udp":
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.sendto(adif.encode("ascii"), ("127.0.0.1", int(target.address)))
            return "sent"
        if target.kind == "lotw":
            with tempfile.TemporaryDirectory(prefix="ft8-log-") as directory:
                filename = Path(directory) / "qso.adi"
                filename.write_text(adif + "\n", encoding="ascii")
                result = subprocess.run(
                    [target.address, "-d", "-u", "-a", "compliant", "-x", "-l", target.profile, str(filename)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=45, check=False,
                )
                return {
                    0: "ok", 2: "rejected", 3: "offline", 8: "skipped", 11: "offline",
                }.get(result.returncode, "tqsl")
        return _post(target, adif)
    except HTTPError as exc:
        if exc.code >= 500 or exc.code in (408, 429):
            return "offline"
        return "auth" if exc.code in (401, 403) else "rejected"
    except (OSError, subprocess.TimeoutExpired):
        return "offline"
    except (ValueError, KeyError, TypeError, AttributeError):
        return "invalid"
