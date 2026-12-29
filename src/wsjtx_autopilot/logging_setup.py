import json
import logging
import os
import platform
import re
import sys
import threading
import traceback
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from wsjtx_autopilot import __version__
from wsjtx_autopilot.config import AppPaths
from wsjtx_autopilot.tx_incidents import EVENTS, MARKER, validated_incident

LOGGER = logging.getLogger(__name__)
REDACTED = "***REDACTED***"
SECRET_MARKERS = ("token", "secret", "password", "passwd", "api_key", "apikey", "credential")


@dataclass(slots=True)
class DiagnosticContext:
    wsjtx_version: str = "unknown"
    wsjtx_schema: int | None = None
    wsjtx_instance: str = "unknown"
    wsjtx_endpoint: str = "unknown"
    wsjtx_revision: str = "unknown"
    ap1_controls_available: bool = False
    band: str = "unknown"
    mode: str = "unknown"
    database_schema_version: int = 1
    feature_flags: dict[str, bool] = field(default_factory=dict)
    tx_incidents: tuple[str, ...] = ()
    tx_timeline: tuple[tuple[datetime, str], ...] = ()
    tx_flags: dict[str, bool] = field(default_factory=dict)
    pending_direct_calls: list[dict[str, object]] = field(default_factory=list)
    adaptive: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LoggingSession:
    path: Path
    started_at: datetime
    level: int
    context: DiagnosticContext


_CURRENT_SESSION: LoggingSession | None = None


def configure_logging(
    paths: AppPaths,
    level: int = logging.INFO,
    console: bool = False,
    now: datetime | None = None,
) -> LoggingSession:
    global _CURRENT_SESSION
    paths.ensure_directories()
    started_at = now or datetime.now(timezone.utc)
    cleanup_logs(paths.log_dir, now=started_at)
    filename = f"FT8-AutoPilot_{started_at.astimezone(timezone.utc).strftime('%Y-%m-%d_%H%M%S_%f')[:-3]}.log"
    log_path = paths.log_dir / filename
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(level)
    handlers: list[logging.Handler] = [file_handler]
    if console:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(level)
        handlers.append(console_handler)
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s.%(msecs)03d %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        handlers=handlers,
        force=True,
    )
    _CURRENT_SESSION = LoggingSession(log_path, started_at, level, DiagnosticContext())
    install_exception_handlers()
    metadata = build_metadata(log_path)
    LOGGER.info("[APP] FT8-AutoPilot version=%s", metadata["app_version"])
    LOGGER.info("[APP] git_commit=%s", metadata["git_commit"])
    LOGGER.info("[APP] build=%s", metadata["build"])
    LOGGER.info("[APP] build_time=%s", metadata["build_time"])
    LOGGER.info("[APP] python=%s", metadata["python"])
    LOGGER.info("[APP] windows=%s", metadata["os"])
    LOGGER.info("[APP] executable=%s", metadata["executable"])
    LOGGER.info("[APP] log_file=%s", log_path)
    return _CURRENT_SESSION


def current_logging_session() -> LoggingSession | None:
    return _CURRENT_SESSION


def set_file_log_level(level_name: str) -> None:
    level = logging.DEBUG if level_name.strip().lower() == "debug" else logging.INFO
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.FileHandler):
            handler.setLevel(level)
    LOGGER.info("[APP] logging level=%s", logging.getLevelName(level))


def install_exception_handlers() -> None:
    def handle_exception(exc_type: type[BaseException], exc: BaseException, tb: Any) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logging.getLogger(__name__).critical(
            "[FATAL] Unhandled exception\n%s",
            "".join(traceback.format_exception(exc_type, exc, tb)),
        )

    def handle_thread_exception(args: threading.ExceptHookArgs) -> None:
        handle_exception(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = handle_exception
    threading.excepthook = handle_thread_exception


def sanitize(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    if isinstance(value, dict):
        return {
            str(key): REDACTED if _secret_key(str(key)) else sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [sanitize(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "value") and isinstance(getattr(value, "value"), (str, int, float, bool)):
        return value.value
    return value


def _event_counts(path: Path, captures=None) -> dict[str, int]:
    """Only fixed keys and counts leave the log, never a line or an identifier."""
    events = Counter()
    patterns = {
        "ptt_off_unknown": "PTT OFF confirmation unavailable",
        "ptt_rejected": "command rejected command=T ",
        "ptt_rx_after_failed_command": "command_ok=False observed_ptt=False",
        "drive_swr_unverified": "Holding drive: unverified SWR during RF",
        "hamlib_mismatch": "refusing reuse",
        "profile_failure": "profile apply failed",
        "arm_cancelled": "ARM cancelled",
        "zero_power": "TX readings report 0 W",
        "alc_saturation": "ALC saturation",
        "swr_trip": "SWR SAFETY TRIP",
        "disarm": "[CONTROL] DISARM",
    }
    with path.open("rb") as stream:
        # Keep export responsive even after days of verbose logging.
        stream.seek(max(0, path.stat().st_size - 2_000_000))
        for raw in stream:
            line = raw.decode("utf-8", errors="replace")
            if captures is not None and MARKER in line:
                incident = validated_incident(line.partition(MARKER)[2])
                if incident:
                    captures.append(incident)
                    del captures[:-5]
            for key, pattern in patterns.items():
                if pattern in line:
                    events[key] += 1
            timeout = "error=timed out" in line or "error=PTT OFF acknowledgement timed out" in line
            if timeout:
                events["hamlib_timeout"] += 1
            if "command failed command=T " in line:
                events["ptt_timeout" if timeout else "ptt_transport_error"] += 1
            if " ERROR " in line or " CRITICAL " in line:
                events["errors"] += 1
    return dict(events)


def _safe_timeline(entries, now):
    """Only relative seconds and known events, never raw messages or endpoints."""
    events = []
    for entry in entries[-192:]:
        if not isinstance(entry, tuple) or len(entry) != 2:
            continue
        at, event = entry
        if type(at) is not datetime or at.tzinfo is None or type(event) is not str or event not in EVENTS:
            continue
        age = (now - at).total_seconds()
        if 0 <= age <= 180:
            events.append([-int(age), event])
    return events


def export_diagnostic(
    paths: AppPaths,
    settings: Any,
    destination: Path | None = None,
    now: datetime | None = None,
) -> Path:
    session = current_logging_session()
    created_at = now or datetime.now(timezone.utc)
    destination = destination or paths.log_dir / f"FT8-AutoPilot-diagnostic-{created_at.strftime('%Y%m%d-%H%M%S-%f')}.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    context = session.context if session else DiagnosticContext()
    data = asdict(settings) if is_dataclass(settings) else settings
    # Deliberately opt in. New settings and free-form data must never leak by default.
    flags = (
        "ftx1_cat2_enabled", "ftx1_hamlib_enabled", "ftx1_alc_control_enabled", "ftx1_swr_protection_enabled",
        "ftx1_auto_apply_band_profiles", "automatic_band_hopping_enabled", "forced_band_hopping_enabled",
        "autolog_wave", "autolog_qrz", "autolog_lotw", "autolog_udp", "autolog_adif", "learn_band_activity",
    )
    safe_settings = {key: data[key] for key in flags if type(data.get(key)) is bool}
    for key in ("max_call_repeats", "max_exchange_repeats", "max_final_retries"):
        value = data.get(key)
        if type(value) is int and -1 <= value <= 99:
            safe_settings[key] = value
    mode = data.get("cq_mode")
    if type(mode) is str and mode in ("off", "cq", "alternate", "mix"):
        safe_settings["cq_mode"] = mode
    version = context.wsjtx_version or ""
    diagnostic = {
        "app_version": __version__,
        "build": "pyinstaller" if getattr(sys, "frozen", False) else "source",
        "python": platform.python_version(),
        "platform": sys.platform,
        "wsjtx_version": version if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}", version) else "unknown",
        "ap1": bool(context.ap1_controls_available),
        "pending_direct_count": len(context.pending_direct_calls),
        "tx": {k: context.tx_flags[k] for k in (
            "armed", "cq", "dx", "fresh_decode", "profile_pending", "band_pending", "ptt_unknown",
            "requested", "sent", "rejected", "enable_tx", "tx_seen", "rx_seen", "ptt_on", "ptt_off",
        ) if type(context.tx_flags.get(k)) is bool},
    }
    current = session.path if session and session.path.is_file() else None
    logs = sorted(paths.log_dir.glob("FT8-AutoPilot_*.log"), key=lambda path: path.stat().st_mtime, reverse=True)
    if current:
        logs = [current] + [path for path in logs if path != current]
    summary, captures = {}, {}
    for key, path in zip(("current", "previous"), logs):
        captures[key] = []
        summary[key] = _event_counts(path, captures[key])
    # A busy session can have more than 2 MB of decodes after the incident.
    memory = [event for raw in context.tx_incidents[-5:] if (event := validated_incident(raw))]
    if memory and len(memory) > len(captures.get("current", [])):
        captures["current"] = memory
    diagnostic["tx_incidents"] = captures
    diagnostic["seconds_before_export"] = _safe_timeline(context.tx_timeline, created_at)
    with zipfile.ZipFile(destination, "w") as archive:
        for name, result in (("diagnostic.json", diagnostic), ("settings-sanitized.json", safe_settings),
                             ("event-counts.json", summary)):
            archive.writestr(zipfile.ZipInfo(name), json.dumps(result, indent=2, sort_keys=True),
                             compress_type=zipfile.ZIP_DEFLATED)
    LOGGER.info("[DIAGNOSTIC] anonymized export complete")
    return destination


def cleanup_logs(
    log_dir: Path,
    retention_days: int = 14,
    max_total_bytes: int = 100_000_000,
    now: datetime | None = None,
) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    current = now or datetime.now(timezone.utc)
    cutoff = current.timestamp() - timedelta(days=retention_days).total_seconds()
    logs = sorted(log_dir.glob("FT8-AutoPilot_*.log"), key=lambda path: path.stat().st_mtime)
    for path in logs:
        if path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
    logs = sorted(log_dir.glob("FT8-AutoPilot_*.log"), key=lambda path: path.stat().st_mtime)
    total = sum(path.stat().st_size for path in logs)
    for path in logs:
        if total <= max_total_bytes:
            break
        size = path.stat().st_size
        path.unlink(missing_ok=True)
        total -= size


def build_metadata(log_path: Path | None = None) -> dict[str, Any]:
    embedded = _embedded_build_info()
    version = (
        os.environ.get("FT8_AUTOPILOT_VERSION")
        or embedded.get("app_version")
    )
    executable = Path(sys.executable)
    try:
        build_time = datetime.fromtimestamp(executable.stat().st_mtime, timezone.utc).isoformat()
    except OSError:
        build_time = "unknown"
    return {
        "app_version": version or f"v{__version__}-wip.5",
        "git_commit": (
            os.environ.get("FT8_AUTOPILOT_GIT_COMMIT")
            or os.environ.get("GITHUB_SHA")
            or embedded.get("git_commit", "unknown")
        ),
        "build": "pyinstaller" if getattr(sys, "frozen", False) else "source",
        "build_time": os.environ.get("FT8_AUTOPILOT_BUILD_TIME") or embedded.get("build_time", build_time),
        "python": platform.python_version(),
        "os": platform.platform(),
        "executable": sys.executable,
        "log_file": str(log_path) if log_path is not None else "unknown",
    }


def _secret_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return any(marker in normalized for marker in SECRET_MARKERS)


def _embedded_build_info() -> dict[str, str]:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    try:
        value = json.loads((root / "ft8-autopilot-build-info.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}
