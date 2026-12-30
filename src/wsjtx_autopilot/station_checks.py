"""Read-only checks. Never pass remote responses, user tokens or filenames to the UI."""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, build_opener

from . import logbooks
from .config import UserSettings
from .wavelog.client import WavelogV2Client


@dataclass(frozen=True)
class Check:
    level: str
    message: str
    value: str = ""


def unlisted_cat_port(radio) -> str:
    """Diagnostic only, after a failed CAT check. Never open or select a port."""
    port = getattr(radio, "port", "")
    if os.name != "nt" or not isinstance(port, str) or not re.fullmatch(r"COM[0-9]+", port, re.I):
        return ""
    try:
        from serial.tools.list_ports import comports

        devices = {item.device.upper() for item in comports()}
    except (ImportError, OSError, AttributeError, ValueError):
        return ""
    return "" if port.upper() in devices else port.upper()


def radio_checks(runtime, connected: bool) -> dict[str, Check]:
    """Run on the radio worker only. Do not disturb an armed or transmitting station."""
    result = {"WSJT-X": Check("ok", "Liaison UDP active") if connected else Check("warn", "Aucun paquet récent")}
    result["Rotation"] = Check("idle", "Non vérifié")
    result["LastTX"] = Check("idle", "Aucune mesure valide pour le dernier TX")
    status = getattr(runtime, "status", None)
    dial = getattr(status, "dial_frequency", None)
    if connected and dial:
        result["WSJT-X"] = Check("ok", "Liaison UDP · {}", f"{dial / 1e6:.6f} MHz")
    elif connected:
        result["WSJT-X"] = Check("idle", "En attente de la fréquence WSJT-X")
    if connected and hasattr(runtime, "rotation_status"):
        _, (message, value) = runtime.rotation_status(runtime._last_runtime_at or datetime.now(timezone.utc))
        warning = runtime._rotation_error or runtime._blocked_band_drive_change or runtime._hamlib_swr_fault_latched
        result["Rotation"] = Check("warn" if warning else "idle", message, value)
    if connected and getattr(runtime, "last_tx_zero_watts", False):
        result["LastTX"] = Check("warn", "Dernier TX · 0 W mesuré sur toute la séquence")
    elif connected and (measurement := getattr(runtime, "last_tx_measurement", None)):
        at, hz, median, peak, watts = measurement
        details = f"{at.astimezone(timezone.utc):%H:%M:%S} UTC · {hz / 1e6:.6f} MHz · {watts:.1f} W"
        result["LastTX"] = Check("warn" if peak >= runtime.config.ftx1_swr_limit else "idle",
                                 "SWR médian / max. · {}", f"{median:.2f} / {peak:.2f} · {details}")
    result["TxDiagnosis"] = Check("idle", "Aucune mesure valide pour le dernier TX")
    if connected and (tx := getattr(runtime, "last_tx_diagnosis", None)):
        result["TxDiagnosis"] = Check("warn" if tx.warning else "ok", tx.message, tx.details)
    idle = Check("idle", "Contrôle radio désactivé")
    result.update(Hamlib=idle, Tuner=idle)
    if runtime is None or runtime.ftx1_band_drive is None or not runtime.config.ftx1_hamlib_enabled:
        return result
    if not connected or not dial:
        result.update(Hamlib=Check("idle", "En attente de la fréquence WSJT-X"), Tuner=Check("idle", "Non vérifié"))
        return result
    if (getattr(runtime.control, "armed", False) or runtime.status.transmitting or getattr(status, "tx_enabled", False)
            or runtime._swr_recovery is not None or getattr(runtime, "_pending_dial_frequency", None) is not None
            or getattr(runtime, "_pending_atu100_tune", None) is not None):
        busy = Check("idle", "Désarmer et attendre la réception")
        result.update(Hamlib=busy, Tuner=busy)
        return result
    radio = runtime.ftx1_band_drive.cat
    result.update(Hamlib=Check("warn", "Fréquence illisible"), Tuner=Check("idle", "Non vérifié"))
    try:
        frequency = radio.read_frequency()
        if not frequency or frequency <= 0:
            if port := unlisted_cat_port(radio):
                result["Hamlib"] = Check("warn", "Port CAT absent de la liste Windows · {}", port)
            elif getattr(radio, "last_config_error", ""):
                result["Hamlib"] = Check("warn", "Port CAT ou débit non confirmé par Hamlib")
            return result
        result["Hamlib"] = Check("ok", "{} MHz", f"{frequency / 1e6:.6f}")
        if dial and abs(frequency - dial) > 5:
            result["Hamlib"] = Check("warn", "Écart avec WSJT-X · {}",
                                     f"{frequency / 1e6:.6f} MHz ({frequency - dial:+.0f} Hz)")
        result["Tuner"] = Check("warn", "État de l’accordeur illisible")
        state = radio.read_tuner_state()
        if state is None:
            return result
        if not radio.is_ftx1:
            result["Tuner"] = Check("ok", "Activé" if state else "Désactivé")
            return result
        prefix = radio.ftx1_tuner_prefix
        code = f"AC{prefix}{state}"
        if prefix not in ("00", "10") or state not in (0, 1, 3):
            result["Tuner"] = Check("warn", "Mode non pris en charge · {}", code)
        elif runtime.config.ftx1_tuner_path not in ("auto", prefix):
            result["Tuner"] = Check("warn", "Accordeur différent du réglage · {}", code)
        else:
            label = "Interne (Optima) · {}" if prefix == "00" else "Externe · {}"
            result["Tuner"] = Check("ok", label, code)
    except Exception:
        # A driver error should not escalate into a control command.
        pass
    return result


def _read(request: Request) -> bytes:
    with build_opener(logbooks._NoRedirect()).open(request, timeout=5) as response:
        return response.read(512 * 1024)


def check_wave(s: UserSettings) -> Check:
    if not s.wavelog_api_token:
        return Check("idle", "Jeton non renseigné")
    only = replace(s, autolog_wave=True, autolog_wave_profile=max(1, s.autolog_wave_profile),
                   autolog_lotw=False, autolog_qrz=False, autolog_udp=False, autolog_adif=False)
    if problem := logbooks.validate(only):
        return Check("warn", problem[1])
    base = WavelogV2Client._normalize_base_url(s.wavelog_api_url)

    def get(endpoint):
        request = Request(base + "/" + endpoint, headers={
            "Authorization": "Bearer " + s.wavelog_api_token, "Accept": "application/json",
        })
        return json.loads(_read(request))["data"]

    scopes = set(get("token")["scopes"])
    if "qso:write" not in scopes and "*" not in scopes:
        return Check("warn", "Droit qso:write manquant")
    if s.wavelog_unconfirmed_dxcc_only and "confirmation:read" not in scopes and "*" not in scopes:
        return Check("warn", "Droit confirmation:read manquant")
    if not s.autolog_wave_profile:
        return Check("warn", "Jeton valide, profil non renseigné")
    if "station:read" not in scopes and "*" not in scopes:
        return Check("warn", "Jeton valide, profil non vérifié (station:read)")
    for station in get("station"):
        if int(station["id"]) == s.autolog_wave_profile:
            if station["callsign"].upper() != s.local_callsign.strip().upper():
                return Check("warn", "Indicatif de station différent")
            return Check("ok", "Jeton et profil {} vérifiés", str(s.autolog_wave_profile))
    return Check("warn", "Profil de station introuvable")


def check_qrz(s: UserSettings) -> Check:
    if not s.autolog_qrz_api_key:
        return Check("idle", "Clé non renseignée")
    body = urlencode({"KEY": s.autolog_qrz_api_key, "ACTION": "STATUS"}).encode()
    response = parse_qs(_read(Request("https://logbook.qrz.com/api", data=body)).decode())
    if response.get("RESULT") == ["OK"]:
        return Check("ok", "Accès au carnet vérifié")
    return Check("warn", "Vérifier la clé et les droits")


def check_tqsl(s: UserSettings) -> Check:
    exe = Path(s.autolog_tqsl_path or logbooks.tqsl_default())
    if not exe.is_absolute() or exe.name.lower() not in ("tqsl", "tqsl.exe") or not exe.is_file():
        return Check("warn", "Programme TQSL introuvable")
    if not s.autolog_location:
        return Check("idle", "TQSL détecté, station non renseignée")
    folder = Path(os.environ["APPDATA"]) / "TrustedQSL" if os.name == "nt" else Path.home() / ".tqsl"
    try:
        locations = ET.parse(folder / "station_data")
    except (OSError, ET.ParseError):
        return Check("warn", "Stations TQSL illisibles")
    for item in locations.iter("StationData"):
        if item.get("name") == s.autolog_location:
            if (item.findtext("CALL") or "").strip().upper() != s.local_callsign.strip().upper():
                return Check("warn", "Indicatif de station différent")
            return Check("ok", "Station locale vérifiée, signature non testée")
    return Check("warn", "Profil de station introuvable")


def safe_check(probe, settings) -> Check:
    try:
        return probe(settings)
    except HTTPError as exc:
        if exc.code in (401, 403):
            return Check("warn", "Vérifier la clé et les droits")
        return Check("warn", "Erreur HTTP {}", str(exc.code))
    except OSError:
        return Check("warn", "Service inaccessible")
    except Exception:
        return Check("warn", "Vérification impossible")
