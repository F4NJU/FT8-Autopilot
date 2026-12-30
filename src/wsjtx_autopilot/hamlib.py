"""Hamlib rigctld integration for FTX-1 meters and vendor CAT commands."""

from __future__ import annotations

import logging
import math
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Callable, Protocol

LOGGER = logging.getLogger(__name__)
DEFAULT_HAMLIB_MODEL = 1051
FTX1_CAT_ID = "ID0840"
GENERIC_RADIO_NAME = "Hamlib generic"
FTX1_RADIO_NAME = "Yaesu FTX-1"
_FTX1_STOP_ACK_MARGIN = 0.100
_FTX1_STOP_ACK_CAP = 0.350

# SPA-1 PO scale, Hamlib/Hamlib commit 90ff19026d96 (FTX1_RFPOWER_METER_CAL).
_SPA1_PO = ((0, 0), (50, 5), (70, 10), (95, 20), (125, 40), (235, 150))


def _number(reply: str | None) -> float | None:
    # float() alone accepts Python digit separators, NaN and overflow to infinity.
    if not reply or "_" in reply:
        return None
    try:
        value = float(reply)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _dial_hz(reply: str | None) -> int | None:
    value = _number(reply)
    if value is None:
        return None
    hz = round(value)
    return hz if 0 < hz < 2**64 else None


def _spa1_meter_watts(raw: int) -> float | None:
    for (lo, watts), (hi, end) in zip(_SPA1_PO, _SPA1_PO[1:]):
        if lo <= raw <= hi:
            return watts + (raw - lo) * (end - watts) / (hi - lo)
    return None  # Do not extrapolate beyond the calibrated range.


def _windows_port_available(port: int) -> bool:
    """A closed Windows loopback port can take two seconds to refuse a SYN."""
    exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if os.name != "nt" or exclusive is None:
        return False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            probe.bind(("127.0.0.1", port))
    except OSError:
        return False
    return True


class VendorCatController(Protocol):
    def close(self) -> None: ...
    def identify(self) -> bool: ...
    def set_usb_mod_gain(self, gain: int) -> bool: ...
    def read_usb_mod_gain(self) -> int | None: ...
    def read_configured_power(self) -> int | None: ...


def discover_rigctld(configured_path: str = "") -> Path | None:
    """Return an explicit, PATH, or standard Windows Hamlib rigctld executable."""
    if configured_path:
        candidate = Path(configured_path).expanduser()
        return candidate if candidate.is_file() else None
    found = shutil.which("rigctld")
    if found:
        return Path(found)
    roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")]
    candidates: list[Path] = []
    for root in roots:
        if root:
            candidates.extend(Path(root).glob("hamlib-w64-*/bin/rigctld.exe"))
    return sorted(candidates, reverse=True)[0] if candidates else None


def list_supported_radios(configured_path: str = "") -> list[tuple[int, str, str]]:
    """Read the radio catalogue from the installed Hamlib version."""
    executable = discover_rigctld(configured_path)
    if executable is None:
        return []
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            [str(executable), "-l"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        LOGGER.warning("[HAMLIB] radio catalogue unavailable: %s", exc)
        return []

    radios: list[tuple[int, str, str]] = []
    for line in result.stdout.splitlines():
        columns = re.split(r"\s{2,}", line.strip())
        if len(columns) < 3 or not columns[0].isdigit():
            continue
        model_number, manufacturer, model_name = int(columns[0]), columns[1], columns[2]
        if manufacturer.casefold() == "hamlib":
            continue
        radios.append((model_number, manufacturer, model_name))
    return sorted(radios, key=lambda radio: (radio[1].casefold(), radio[2].casefold(), radio[0]))


class HamlibFtx1Controller:
    """Own one rigctld process so Hamlib is the sole owner of the CAT-2 port."""

    def __init__(
        self,
        port: str,
        baudrate: int,
        timeout_seconds: float,
        rigctld_path: str = "",
        tcp_port: int = 4533,
        vendor_cat: VendorCatController | None = None,
        process_factory: Callable[..., subprocess.Popen[bytes]] | None = None,
        rig_model: int = DEFAULT_HAMLIB_MODEL,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout_seconds = timeout_seconds
        self.rigctld_path = rigctld_path
        self.tcp_port = tcp_port
        self.vendor_cat = vendor_cat
        self.rig_model = int(rig_model)
        self._process_factory = process_factory or subprocess.Popen
        self._process: subprocess.Popen[bytes] | None = None
        self._socket: socket.socket | None = None
        self._identified = False
        self.detected_radio_model = GENERIC_RADIO_NAME
        self.detected_cat_id: str | None = None
        self._ftx1_tuner_prefix: str | None = None
        self._use_spa1_rm5 = False
        self.last_power_rm5: int | None = None
        self._supported_get_levels: frozenset[str] | None = None
        self.last_identification_response: str | None = None
        self.last_frequency_response: str | None = None
        self.last_configured_power_response: str | None = None
        self.last_power_request_invalid = False
        self.last_config_error = ""

    @property
    def is_ready(self) -> bool:
        process_ready = self._process is None or self._process.poll() is None
        return self._identified and process_ready and self._socket is not None

    def start(self) -> bool:
        self.last_config_error = ""
        if self._socket is not None and (self._process is None or self._process.poll() is None):
            return True
        if self._process is not None and self._process.poll() is None:
            # A slow serial reply can invalidate TCP without killing our daemon.
            # Reconnect once and verify ownership before trusting the new socket.
            try:
                connection = socket.create_connection(("127.0.0.1", self.tcp_port), timeout=self.timeout_seconds)
            except OSError:
                self.close()
                return False
            if not self._existing_daemon_matches(connection):
                connection.close()
                return False
            self._socket = connection
            return True
        self.close()
        # Reuse a daemon which already owns the configured TCP port.  This is
        # important after an unclean application exit: starting another
        # rigctld on the same Windows port can appear to work while commands
        # are actually routed to the older process.
        try:
            connection = socket.create_connection(("127.0.0.1", self.tcp_port), timeout=self.timeout_seconds)
            connection.settimeout(self.timeout_seconds)
            if not self._existing_daemon_matches(connection):
                connection.close()
                LOGGER.error(
                    "[HAMLIB] existing rigctld tcp=127.0.0.1:%d does not match configured port=%s baud=%d; refusing reuse",
                    self.tcp_port,
                    self.port,
                    self.baudrate,
                )
                return False
            self._socket = connection
            LOGGER.warning(
                "[HAMLIB] reusing existing rigctld tcp=127.0.0.1:%d; process is externally owned",
                self.tcp_port,
            )
            return True
        except ConnectionRefusedError:
            pass
        except TimeoutError:
            if not _windows_port_available(self.tcp_port):
                LOGGER.warning("[HAMLIB] daemon ownership unknown, delaying startup")
                return False
            LOGGER.info("[HAMLIB] loopback timeout, exclusive bind confirmed port %d free", self.tcp_port)
        except OSError as exc:
            LOGGER.warning("[HAMLIB] daemon probe failed, delaying startup: %s", exc)
            return False
        executable = discover_rigctld(self.rigctld_path)
        if executable is None:
            LOGGER.error("[HAMLIB] rigctld not found configured=%s", self.rigctld_path or "auto")
            return False
        if not self.port:
            LOGGER.error("[HAMLIB] CAT-2 port is not configured")
            return False
        command = [
            str(executable),
            "-m", str(self.rig_model),
            "-r", self.port,
            "-s", str(self.baudrate),
            "-T", "127.0.0.1",
            "-t", str(self.tcp_port),
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._process = self._process_factory(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            LOGGER.error("[HAMLIB] rigctld start failed: %s", exc)
            self.close()
            return False
        deadline = time.monotonic() + max(4.0, self.timeout_seconds * 8)
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                LOGGER.error("[HAMLIB] rigctld exited during startup code=%s", self._process.returncode)
                self.close()
                return False
            try:
                connection = socket.create_connection(("127.0.0.1", self.tcp_port), timeout=self.timeout_seconds)
                connection.settimeout(self.timeout_seconds)
                # The port could have changed hands between probe and startup.
                if not self._existing_daemon_matches(connection):
                    connection.close()
                    LOGGER.error("[HAMLIB] startup CAT check failed: %s", self.last_config_error)
                    self.close()
                    return False
                self._socket = connection
                LOGGER.info(
                    "[HAMLIB] rigctld ready model=%d port=%s baud=%d tcp=127.0.0.1:%d",
                    self.rig_model,
                    self.port,
                    self.baudrate,
                    self.tcp_port,
                )
                return True
            except OSError:
                time.sleep(0.05)
        LOGGER.error("[HAMLIB] rigctld startup timeout port=%s", self.port)
        self.close()
        return False

    def _existing_daemon_matches(self, connection: socket.socket) -> bool:
        """Verify an externally owned rigctld before sending radio commands."""
        pathname = self._existing_daemon_config(connection, "rig_pathname")
        if not pathname:
            self.last_config_error = f"no valid rig_pathname reply (expected {self.port})"
            return False
        configured_port = self._normalize_port(self.port)
        daemon_port = self._normalize_port(pathname)
        if not configured_port or daemon_port != configured_port:
            self.last_config_error = f"CAT port mismatch (expected {configured_port})"
            return False
        serial_speed = self._existing_daemon_config(connection, "serial_speed")
        try:
            daemon_baudrate = int(serial_speed or "")
        except ValueError:
            self.last_config_error = f"no valid serial_speed reply (expected {self.baudrate})"
            return False
        if daemon_baudrate != self.baudrate:
            self.last_config_error = f"baud mismatch (expected {self.baudrate}, got {daemon_baudrate})"
            return False
        return True

    def _existing_daemon_config(self, connection: socket.socket, name: str) -> str | None:
        """Read one rigctld option, accepting both Hamlib response formats.

        Hamlib 4.7.2 prefixes ``get_conf`` replies with ``name=`` whereas
        earlier releases returned the raw value.  Treat both as the same
        option so a healthy daemon surviving an AutoPilot restart is reused.
        """
        response = self._command_on_socket(connection, f"\\get_conf {name}")
        if response is None:
            return None
        prefix = f"{name}="
        if response.casefold().startswith(prefix.casefold()):
            return response[len(prefix):].strip()
        return response

    @staticmethod
    def _normalize_port(value: str) -> str:
        normalized = value.strip().upper()
        if normalized.startswith("\\\\.\\"):
            normalized = normalized[4:]
        return normalized

    def _command_on_socket(self, connection: socket.socket, command: str) -> str | None:
        # A partial line must not reset the deadline with every fragment.
        deadline = time.monotonic() + self.timeout_seconds
        try:
            connection.sendall(command.encode("ascii") + b"\n")
            payload = bytearray()
            while b"\n" not in payload:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                connection.settimeout(remaining)
                chunk = connection.recv(512)
                if not chunk:
                    return None
                payload.extend(chunk)
                if len(payload) > 512:
                    return None
            connection.settimeout(self.timeout_seconds)
        except OSError:
            return None
        if payload.count(b"\n") != 1 or not payload.endswith(b"\n") or time.monotonic() >= deadline:
            return None
        response = payload.decode("ascii", errors="replace").strip()
        if not response or response.startswith("RPRT -"):
            return None
        return response

    def _disconnect(self) -> None:
        self._identified = False
        self._supported_get_levels = None
        self._ftx1_tuner_prefix = None
        self._use_spa1_rm5 = False
        self.last_power_rm5 = None
        self.detected_radio_model = GENERIC_RADIO_NAME
        self.detected_cat_id = None
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
        self._socket = None

    def close(self) -> None:
        self._disconnect()
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process = None

    def identify(self) -> bool:
        if self._identified:
            return True
        # A valid frequency read verifies both rigctld and the selected radio
        # backend without assuming a Yaesu-specific identification string.
        response = self._command("f")
        self.last_frequency_response = response
        if _dial_hz(response) is not None:
            self._identified = True
            self._detect_radio_model()
            if not self._identified:
                return False
            LOGGER.info(
                "[HAMLIB] radio identified backend_model=%d detected=%s cat_id=%r frequency=%s",
                self.rig_model,
                self.detected_radio_model,
                self.detected_cat_id,
                response,
            )
            return True
        LOGGER.error("[HAMLIB] radio identification failed model=%d response=%r", self.rig_model, response)
        self.close()
        return False

    @property
    def is_ftx1(self) -> bool:
        """True only after the connected radio answered with the FTX-1 CAT ID."""
        return self.detected_radio_model == FTX1_RADIO_NAME

    @property
    def tuner_reports_active_state(self) -> bool:
        """Whether tuner state 3 can confirm the complete tuning interval."""
        return self.is_ftx1

    def _detect_radio_model(self) -> None:
        """Select vendor commands from a real CAT identity, never from config alone."""
        self.detected_radio_model = GENERIC_RADIO_NAME
        self.detected_cat_id = None
        self.last_identification_response = None

        # Hamlib obtains the rig information through its selected backend.  No
        # manufacturer command is sent here, so this probe is safe for every
        # radio family supported by Hamlib.
        response = self._command("\\get_info")
        self.last_identification_response = response
        normalized = "".join((response or "").upper().split()).rstrip(";")
        if normalized == FTX1_CAT_ID:
            self.detected_cat_id = FTX1_CAT_ID
            self.detected_radio_model = FTX1_RADIO_NAME
            self._read_ftx1_tuner_prefix()
            if self._identified and self.rig_model == DEFAULT_HAMLIB_MODEL:
                self._select_power_meter()
            return

        LOGGER.info(
            "[HAMLIB] no specialized command driver for radio_info=%r; generic commands selected",
            response,
        )

    def _select_power_meter(self) -> None:
        """Only legacy SPA-1 backends require a raw PO reading. Never rescale watts."""
        self._use_spa1_rm5 = False
        banner = self._command("\\hamlib_version") or ""
        version = re.search(r"\bHamlib (\d+\.\d+\.\d+)(?=\s|$)", banner)
        release = version.group(1) if version else "unknown"
        if release in {"4.7.0", "4.7.1", "4.7.2"}:
            pc = self._command("\\send_raw ; PC;") or ""
            spa1 = re.fullmatch(r"PC2([0-9]{3});", pc)
            self._use_spa1_rm5 = bool(spa1 and 5 <= int(spa1[1]) <= 100)
        LOGGER.info("[HAMLIB] FTX-1 version=%s meter=%s", release,
                    "SPA-1 RM5 90ff190" if self._use_spa1_rm5 else "RFPOWER_METER_WATTS")

    def _read_ftx1_tuner_prefix(self) -> str | None:
        """Read and preserve the installed FTX-1 tuner path (internal/external/ATAS)."""
        response = self._command("\\send_raw ; AC;")
        match = re.fullmatch(r"AC([01])([02])[0-3];", response or "")
        if match is None:
            self._ftx1_tuner_prefix = None
            LOGGER.error("[HAMLIB] FTX-1 tuner path detection failed response=%r", response)
            return None
        self._ftx1_tuner_prefix = "".join(match.groups())
        LOGGER.info(
            "[HAMLIB] FTX-1 tuner path detected prefix=%s response=%s",
            self._ftx1_tuner_prefix,
            response,
        )
        return self._ftx1_tuner_prefix

    @property
    def ftx1_tuner_prefix(self) -> str | None:
        return self._ftx1_tuner_prefix

    def prepare_ftx1_tuner(self, path: str) -> bool:
        """Verify the selected AC path before allowing a recovery carrier."""
        if not self.is_ftx1 or path not in {"auto", "00", "10"}:
            return False
        state = self.read_tuner_state()
        observed = self._ftx1_tuner_prefix
        # P2=2 selects ATAS. Its state commands can move the antenna.
        if state not in {0, 1} or observed not in {"00", "10"}:
            LOGGER.error("[HAMLIB] unsafe tuner state prefix=%s state=%s", observed, state)
            return False
        target = observed if path == "auto" else path
        if observed != target or state != 1:
            if not self._send_ftx1_tuner_state(1, prefix=target):
                return False
            state = self.read_tuner_state()
        LOGGER.info(
            "[HAMLIB] SWR tuner observed=%s target=%s confirmed=%s state=%s",
            observed, target, self._ftx1_tuner_prefix, state,
        )
        return state == 1 and self._ftx1_tuner_prefix == target

    def _send_ftx1_tuner_state(self, state: int, *, prefix: str | None = None) -> bool:
        if state not in {0, 1, 3}:
            raise ValueError("invalid FTX-1 tuner state")
        prefix = prefix or self._ftx1_tuner_prefix or self._read_ftx1_tuner_prefix()
        if prefix not in {"00", "10"}:
            return False
        # Set commands do not return CAT data. Hamlib's zero-byte send_raw
        # transport sends immediately instead of waiting for a serial reply.
        response = self._command(f"\\send_raw 0 AC{prefix}{state};")
        accepted = response in {"No answer", "RPRT 0"}
        if not accepted:
            LOGGER.error(
                "[HAMLIB] FTX-1 tuner command rejected prefix=%s state=%d response=%r",
                prefix,
                state,
                response,
            )
        return accepted

    def set_usb_mod_gain(self, gain: int) -> bool:
        if not 0 <= gain <= 100:
            raise ValueError("FTX-1 USB MOD GAIN must be between 0 and 100")
        return bool(self._with_vendor(lambda vendor: vendor.set_usb_mod_gain(gain)))

    def read_usb_mod_gain(self) -> int | None:
        result = self._with_vendor(lambda vendor: vendor.read_usb_mod_gain())
        return result if isinstance(result, int) and not isinstance(result, bool) else None

    def read_alc(self) -> float | None:
        return self._read_level("ALC")

    def read_swr(self) -> float | None:
        if self.swr_protection_capability() != "numeric":
            return None
        return self._read_level("SWR")

    def swr_protection_capability(self) -> str:
        """Return the safety feedback genuinely exposed by this Hamlib backend.

        ``numeric`` is the only generic, threshold-capable mode.  Hamlib does
        not standardize a radio's vendor-specific high-SWR alarm, so all other
        rigs stay explicitly ``uncertain`` until a tested adapter is added.
        """
        if not self.identify():
            return "unavailable"
        if self._supported_get_levels is None:
            response = self._command("l ?")
            self._supported_get_levels = frozenset((response or "").upper().split())
            LOGGER.info("[HAMLIB] supported get levels=%s", " ".join(sorted(self._supported_get_levels)) or "none")
        return "numeric" if "SWR" in self._supported_get_levels else "uncertain"

    def read_power(self) -> float | None:
        self.last_power_rm5 = None
        if not self.identify():
            return None
        if self.is_ftx1 and self._use_spa1_rm5:
            reply = self._command("\\send_raw ; RM5;")
            # PO is in P2. Some firmware includes the optional P3 meter field.
            match = re.fullmatch(r"RM5([0-9]{3})([0-9]{3})?;", reply or "")
            if not match or (match[2] and int(match[2]) > 255):
                return None
            self.last_power_rm5 = int(match[1])
            return _spa1_meter_watts(self.last_power_rm5)
        return self._read_level("RFPOWER_METER_WATTS")

    def read_supply_meter(self, *, voltage: bool) -> int | None:
        """FTX-1 CAT RM8 (VDD) / RM7 (IDD), uncalibrated 0..255 scale."""
        if not self.identify() or not self.is_ftx1:
            return None
        meter = "RM8" if voltage else "RM7"
        reply = self._command(f"\\send_raw ; {meter};")
        match = re.fullmatch(meter + r"([0-9]{3})(?:000)?;", reply or "")
        return int(match[1]) if match and int(match[1]) <= 255 else None

    def read_configured_power(self) -> int | None:
        if self.is_ftx1:
            # Keep the existing rigctld connection open. PC is the setpoint, not PO.
            response = self._command("\\send_raw ; PC;")
            self.last_configured_power_response = response
            match = re.fullmatch(r"PC([12])([0-9]{3});", response or "")
            if match:
                watts = int(match[2])
                if 5 <= watts <= (100 if match[1] == "2" else 10):
                    return watts
            return None
        result = self._with_vendor(lambda vendor: vendor.read_configured_power())
        return result if isinstance(result, int) and not isinstance(result, bool) else None

    def read_rf_power_fraction(self) -> float | None:
        """Read Hamlib's configured RFPOWER value (0.05..1.00 on the FTX-1)."""
        self.last_power_request_invalid = False
        if not self.identify():
            return None
        response = self._command("l RFPOWER")
        fraction = _number(response)
        if fraction is None or not 0 < fraction <= 1:
            # Unsupported conversion can use ALC alone. A corrupt setting cannot.
            self.last_power_request_invalid = response is not None
            return None
        return fraction

    def read_requested_power_watts(self, frequency_hz: int, mode: str = "USB") -> float | None:
        """Convert Hamlib's relative RFPOWER setting to watts for this band/mode."""
        fraction = self.read_rf_power_fraction()
        if fraction is None or frequency_hz <= 0:
            return None
        hamlib_mode = "USB" if mode.upper() in {"FT8", "FT4", "JT65", "JT9", "Q65"} else mode.upper()
        response = self._command(f"2 {fraction:.6f} {frequency_hz} {hamlib_mode}")
        if response is None:
            return None
        milliwatts = _number(response)
        if milliwatts is None or not 0 < milliwatts < 2**32:
            self.last_power_request_invalid = True
            LOGGER.warning("[HAMLIB] invalid power2mW response: %r", response)
            return None
        return milliwatts / 1000.0

    def read_frequency(self) -> int | None:
        """Read the radio dial frequency in hertz through Hamlib."""
        if not self.identify():
            return None
        response = self._command("f")
        if response is None:
            return None
        hz = _dial_hz(response)
        if hz is None:
            LOGGER.warning("[HAMLIB] invalid frequency response: %r", response)
        return hz

    def set_frequency(self, frequency_hz: int) -> bool:
        if frequency_hz <= 0:
            raise ValueError("radio frequency must be positive")
        return self._command_ok(f"F {frequency_hz}")

    def stop_transmit(self) -> bool:
        """Force the hardware PTT to RX; WSJT-X must also cancel its TX state."""
        return self._command_ok("T 0")

    def read_ptt(self) -> bool | None:
        if not self.identify():
            return None
        response = self._command("t")
        if response not in {"0", "1"}:
            return None
        return response == "1"

    def set_rf_power_fraction(self, value: float) -> bool:
        if not 0.05 <= value <= 1.0:
            raise ValueError("FTX-1 RF power must be between 0.05 and 1.0")
        return self._command_ok(f"L RFPOWER {value:.3f}")

    def set_tuner_enabled(self, enabled: bool) -> bool:
        if not self.identify():
            return False
        if self.is_ftx1:
            return self._send_ftx1_tuner_state(1 if enabled else 0)
        return self._command_ok(f"U TUNER {1 if enabled else 0}")

    def read_tuner_enabled(self) -> bool | None:
        if not self.identify():
            return None
        response = self._command("u TUNER")
        if response not in {"0", "1"}:
            return None
        return response == "1"

    def read_tuner_state(self) -> int | None:
        """Return 0=off, 1=ready/on, or 3=tuning when the radio exposes it."""
        if not self.identify():
            return None
        if self.is_ftx1:
            response = self._command("\\send_raw ; AC;")
            match = re.fullmatch(r"AC([01])([02])([0-3]);", response or "")
            if match is None:
                LOGGER.warning("[HAMLIB] invalid FTX-1 tuner state response=%r", response)
                return None
            self._ftx1_tuner_prefix = "".join(match.groups()[:2])
            return int(match.group(3))
        enabled = self.read_tuner_enabled()
        return None if enabled is None else int(enabled)

    def start_tune(self) -> bool:
        """Start a real tuner cycle through Hamlib."""
        if not self.identify():
            return False
        if self.is_ftx1:
            return self._send_ftx1_tuner_state(3)
        return self._command_ok("G TUNE")

    def _with_vendor(self, action: Callable[[VendorCatController], object]) -> object | None:
        if self.vendor_cat is None:
            LOGGER.error("[HAMLIB] vendor CAT command unavailable")
            return None
        self.close()
        try:
            result = action(self.vendor_cat)
        finally:
            self.vendor_cat.close()
        if not self.identify():
            LOGGER.error("[HAMLIB] meter service did not recover after vendor CAT command")
        return result

    def _read_level(self, name: str) -> float | None:
        if not self.identify():
            return None
        response = self._command(f"l {name}")
        if response is None:
            return None
        try:
            return float(response)
        except ValueError:
            LOGGER.warning("[HAMLIB] invalid %s meter response: %r", name, response)
            return None

    def _command_ok(self, command: str) -> bool:
        if not self.identify():
            return False
        response = self._command(command)
        return response == "RPRT 0"

    def _command(self, command: str) -> str | None:
        # Only the read-only identity probe may be replayed after a lost connection.
        # All other commands must return to the caller for a fresh safety check.
        try:
            return self._exchange(command)
        except OSError:
            self._disconnect()
            if command == "f":
                try:
                    return self._exchange(command)
                except OSError:
                    self._disconnect()
            return None

    def _ftx1_stop_ack(self, connection: socket.socket) -> bytes:
        """Bound the entire T 0 reply, including a split status line."""
        normal = self.timeout_seconds
        budget = max(normal, min(normal + _FTX1_STOP_ACK_MARGIN, _FTX1_STOP_ACK_CAP))
        started = time.monotonic()
        payload = bytearray()
        try:
            while b"\n" not in payload:
                remaining = budget - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError("PTT OFF acknowledgement timed out")
                connection.settimeout(remaining)
                chunk = connection.recv(512)
                if not chunk:
                    raise OSError("rigctld closed the connection")
                payload.extend(chunk)
                if len(payload) > 64:
                    raise OSError("oversized PTT OFF reply")
            if not re.fullmatch(rb"RPRT -?[0-9]+\r?\n", payload):
                raise OSError("unexpected PTT OFF reply")
            return bytes(payload)
        finally:
            LOGGER.info("[HAMLIB] PTT OFF ack_wait_ms=%.1f budget_ms=%.1f",
                        (time.monotonic() - started) * 1000, budget * 1000)
            connection.settimeout(normal)

    @staticmethod
    def _read_reply(connection: socket.socket, *, multiline: bool) -> bytes | None:
        # Drain the version banner through its final status even if TCP splits it.
        payload = bytearray()
        while True:
            chunk = connection.recv(512)
            if not chunk:
                raise OSError("rigctld closed the connection")
            payload.extend(chunk)
            if len(payload) > 4096:
                raise OSError("oversized rigctld reply")
            if not multiline and b"\n" in payload:
                return bytes(payload)
            if multiline and re.search(rb"(?m)^RPRT (-?\d+)\r?\n\Z", payload):
                return bytes(payload) if payload.rstrip().endswith(b"RPRT 0") else None

    def _exchange(self, command: str) -> str | None:
        if not self.start() or self._socket is None:
            return None
        try:
            self._socket.sendall(command.encode("ascii") + b"\n")
            if command == "T 0" and self.is_ftx1:
                payload = self._ftx1_stop_ack(self._socket)
            else:
                payload = self._read_reply(self._socket, multiline=command == "\\hamlib_version")
            if payload is None:
                return None
            response = payload.split(b"\n", 1)[0].decode("ascii", errors="replace").strip()
        except OSError as exc:
            LOGGER.error("[HAMLIB] command failed command=%s error=%s", command.split(" ", 1)[0], exc)
            raise
        if response.startswith("RPRT -"):
            LOGGER.error("[HAMLIB] command rejected command=%s response=%s", command.split(" ", 1)[0], response)
            return None
        return response
