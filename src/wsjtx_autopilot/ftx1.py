"""FTX-1 CAT-2 manual band-drive profiles."""

import logging
import re
from dataclasses import dataclass
from typing import Callable, Protocol

try:
    import serial
except ImportError:  # pragma: no cover - exercised by packaged dependency checks
    serial = None  # type: ignore[assignment]


LOGGER = logging.getLogger(__name__)
FTX1_BANDS = ("160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m")

# CAT-2 HF ANT SELECT menu: EX 03 07 04 (0 = ANT1, 1 = ANT2).
FTX1_ANTENNA_SELECT_PREFIX = "EX030704"
FTX1_DEFAULT_ANTENNA_MAP: dict[str, int] = {
    "160m": 2,
    "80m": 2,
    "60m": 2,
    "40m": 1,
    "30m": 1,
    "20m": 1,
    "17m": 2,
    "15m": 2,
    "12m": 2,
    "10m": 2,
    "6m": 2,
}


def normalize_antenna_map(values: dict[str, int] | None) -> dict[str, int]:
    """Return a complete, validated ANT1/ANT2 map for every FTX-1 HF band."""
    result = dict(FTX1_DEFAULT_ANTENNA_MAP)
    if not isinstance(values, dict):
        return result
    for band, value in values.items():
        normalized_band = str(band).strip().lower()
        if normalized_band not in FTX1_BANDS:
            continue
        try:
            antenna = int(value)
        except (TypeError, ValueError):
            continue
        if antenna in {1, 2}:
            result[normalized_band] = antenna
    return result


@dataclass(frozen=True, slots=True)
class FTX1BandDriveProfile:
    band: str
    usb_mod_gain: int
    tx_audio_attenuation: int

    def to_settings(self) -> dict[str, int]:
        return {"tx_audio_attenuation": self.tx_audio_attenuation}


class FTX1Serial(Protocol):
    def close(self) -> None: ...
    def write(self, data: bytes) -> int: ...
    def flush(self) -> None: ...
    def read_until(self, expected: bytes = b";") -> bytes: ...


class FTX1CatController:
    """Owns only the FTX-1 Standard COM/CAT-2 serial connection."""

    def __init__(self, port: str, baudrate: int, timeout_seconds: float, serial_factory: Callable[[], FTX1Serial] | None = None) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout_seconds = timeout_seconds
        self._serial_factory = serial_factory
        self._connection: FTX1Serial | None = None
        self._identified = False
        self.last_identification_response: str | None = None
        self.last_configured_power_response: str | None = None
        self.selected_hf_antenna: int | None = None

    @staticmethod
    def usb_mod_gain_command(gain: int) -> bytes:
        if not 0 <= gain <= 100:
            raise ValueError("FTX-1 USB MOD GAIN must be between 0 and 100")
        return f"EX010414{gain:03d};".encode("ascii")

    @property
    def is_ready(self) -> bool:
        return self._connection is not None and self._identified

    def close(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            except OSError:
                pass
        self._connection = None
        self._identified = False

    def identify(self) -> bool:
        if self._identified:
            return True
        response = self._query("ID;")
        self.last_identification_response = response
        if response is not None and "ID0840;" in response:
            self._identified = True
            LOGGER.info("[FTX1] FTX-1 identified")
            return True
        LOGGER.error("[FTX1] CAT-2 identification failed: %r", response)
        self.close()
        return False

    def set_usb_mod_gain(self, gain: int) -> bool:
        LOGGER.error("[FTX1] USB MOD GAIN write blocked by policy requested=%d", gain)
        return False

    def read_usb_mod_gain(self) -> int | None:
        if not self.identify():
            return None
        value = self._parse_meter_value(self._query("EX010414;"), "EX010414")
        if value is None:
            LOGGER.warning("[FTX1] Current USB MOD GAIN unavailable")
        else:
            LOGGER.info("[FTX1] Current USB MOD GAIN=%d", value)
        return value

    def read_alc(self) -> int | None:
        # Diagnostic only; never used for automatic drive control.
        return self._parse_meter_value(self._query("RM4;") if self.identify() else None, "RM4")

    def read_power(self) -> int | None:
        # Diagnostic only; never used for automatic drive control.
        return self._parse_meter_value(self._query("RM5;") if self.identify() else None, "RM5")

    def read_configured_power(self) -> int | None:
        if not self.identify():
            return None
        response = self._query("PC;")
        self.last_configured_power_response = response
        return self._parse_configured_power(response)

    @staticmethod
    def antenna_select_command(antenna: int) -> bytes:
        if antenna not in {1, 2}:
            raise ValueError("FTX-1 HF antenna must be ANT1 or ANT2")
        return f"{FTX1_ANTENNA_SELECT_PREFIX}{antenna - 1};".encode("ascii")

    def read_hf_antenna(self) -> int | None:
        """Read the FTX-1 HF ANT SELECT menu value (1 = ANT1, 2 = ANT2)."""
        if not self.identify():
            return None
        response = self._query(f"{FTX1_ANTENNA_SELECT_PREFIX};")
        match = re.fullmatch(re.escape(FTX1_ANTENNA_SELECT_PREFIX) + r"([01]);", response or "")
        if match is None:
            LOGGER.warning("[FTX1] HF ANT SELECT read failed: %r", response)
            return None
        antenna = int(match.group(1)) + 1
        self.selected_hf_antenna = antenna
        return antenna

    def select_hf_antenna(self, antenna: int) -> bool:
        if antenna not in {1, 2}:
            raise ValueError("FTX-1 HF antenna must be ANT1 or ANT2")
        if not self.identify():
            return False
        if not self._write(self.antenna_select_command(antenna)):
            return False
        confirmed = self.read_hf_antenna()
        if confirmed is None:
            LOGGER.warning("[FTX1] HF ANT SELECT write sent without readback: ANT%d", antenna)
            self.selected_hf_antenna = antenna
            return True
        if confirmed != antenna:
            LOGGER.error("[FTX1] HF ANT SELECT confirmation failed requested=ANT%d observed=ANT%d", antenna, confirmed)
            return False
        LOGGER.info("[FTX1] HF ANT SELECT confirmed ANT%d", antenna)
        return True

    def _query(self, command: str) -> str | None:
        if not self._write(command.encode("ascii")) or self._connection is None:
            return None
        try:
            response = self._connection.read_until(b";").decode("ascii", errors="replace")
        except OSError as exc:
            LOGGER.error("[FTX1] CAT-2 read failed: %s", exc)
            self.close()
            return None
        if not response:
            LOGGER.warning("[FTX1] CAT-2 timeout")
            self.close()
            return None
        return response

    def _write(self, command: bytes) -> bool:
        if not self._connect() or self._connection is None:
            return False
        try:
            self._connection.write(command)
            self._connection.flush()
            return True
        except OSError as exc:
            LOGGER.error("[FTX1] CAT-2 write failed: %s", exc)
            self.close()
            return False

    def _connect(self) -> bool:
        if self._connection is not None:
            return True
        if not self.port:
            LOGGER.error("[FTX1] CAT-2 open failed: no port configured")
            return False
        try:
            if self._serial_factory is not None:
                self._connection = self._serial_factory()
            elif serial is not None:
                connection = serial.Serial()
                connection.port = self.port
                connection.baudrate = self.baudrate
                connection.timeout = self.timeout_seconds
                connection.write_timeout = self.timeout_seconds
                connection.rtscts = connection.dsrdtr = connection.rts = connection.dtr = False
                connection.open()
                self._connection = connection
            else:
                raise OSError("pyserial is unavailable")
        except (OSError, ValueError) as exc:
            LOGGER.error("[FTX1] CAT-2 open failed: %s", exc)
            self.close()
            return False
        return True

    @staticmethod
    def _parse_meter_value(response: str | None, prefix: str) -> int | None:
        if response is None:
            return None
        match = re.search(re.escape(prefix) + r"[^0-9]*(\d{1,3})\d*;", response)
        return int(match.group(1)) if match is not None else None

    @staticmethod
    def _parse_configured_power(response: str | None) -> int | None:
        match = re.search(r"PC([12])(\d{3});", response or "")
        if match is None:
            return None
        head, value = match.groups()
        power = int(value)
        return power if (head == "1" and 5 <= power <= 10) or (head == "2" and 5 <= power <= 100) else None


class FTX1BandDriveController:
    """Applies user-saved WSJT-X attenuation by band without changing USB MOD GAIN."""

    def __init__(
        self,
        cat: FTX1CatController,
        profiles: dict[str, dict[str, int]] | None = None,
        changed: Callable[[dict[str, dict[str, int]]], None] | None = None,
        set_tx_audio_attenuation: Callable[[int], bool] | None = None,
        is_transmitting: Callable[[], bool] | None = None,
        antenna_map: dict[str, int] | None = None,
    ) -> None:
        self.cat = cat
        self.profiles = self._load_profiles(profiles or {})
        self._changed = changed
        self._set_tx_audio_attenuation = set_tx_audio_attenuation
        self._is_transmitting = is_transmitting or (lambda: False)
        self.antenna_map = normalize_antenna_map(antenna_map)
        self.current_usb_mod_gain: int | None = None

    def close(self) -> None:
        self.cat.close()

    def save_current_profile(self, band: str, attenuation: int) -> bool:
        if self._is_transmitting():
            LOGGER.error("[FTX1] Save manual band profile failed: radio is transmitting")
            return False
        # Preserve the legacy field for settings compatibility only.  The
        # application deliberately neither reads nor writes USB MOD GAIN.
        existing = self.profiles.get(band.lower())
        gain = existing.usb_mod_gain if existing is not None else 0
        self.save_profile(band, gain, attenuation)
        LOGGER.info("[BAND-DRIVE] Saved current band profile: %s", band.lower())
        LOGGER.info("[BAND-DRIVE] TX attenuation=%d; USB MOD GAIN left untouched", attenuation)
        return True

    def save_profile(self, band: str, gain: int, attenuation: int) -> None:
        profile = self._validate_profile(band, gain, attenuation)
        self.profiles[profile.band] = profile
        self._notify()
        LOGGER.info("[FTX1] Saved manual band profile %s USB_GAIN=%d ATT=%d", profile.band, gain, attenuation)

    def apply_profile(self, band: str, current_attenuation: int | None, *, force_attenuation: bool = False) -> bool:
        profile = self.profiles.get(band.lower())
        if profile is None:
            LOGGER.info("[FTX1] No saved drive profile for %s; keeping current settings", band)
            return False
        if self._is_transmitting():
            LOGGER.warning("[FTX1] Manual band profile deferred: radio is transmitting")
            return False
        if force_attenuation or current_attenuation != profile.tx_audio_attenuation:
            if self._set_tx_audio_attenuation is None or not self._set_tx_audio_attenuation(profile.tx_audio_attenuation):
                LOGGER.error("[FTX1] Manual band profile apply failed: WSJT-X attenuation")
                return False
        LOGGER.info("[FTX1] Loaded band profile %s ATT=%d; USB MOD GAIN left untouched", profile.band, profile.tx_audio_attenuation)
        return True

    def apply_band_antenna(self, band: str) -> bool:
        """Select the configured ANT1/ANT2 jack for a confirmed band.

        Controllers without vendor CAT antenna support are treated as a no-op
        so generic Hamlib radios and injected test doubles keep their existing
        behavior.  A failed write or failed readback is reported so the runtime
        can block automatic TX instead of transmitting on an unverified jack.
        """
        select = getattr(self.cat, "select_hf_antenna", None)
        if not callable(select):
            return True
        target = self.antenna_map.get(band.lower())
        if target is None:
            return True
        if self._is_transmitting():
            LOGGER.warning("[FTX1] ANT selection deferred: radio is transmitting")
            return False
        read = getattr(self.cat, "read_hf_antenna", None)
        current = read() if callable(read) else None
        if current == target:
            LOGGER.info("[FTX1] ANT already ANT%d on %s", target, band.lower())
            return True
        if not select(target):
            LOGGER.error("[FTX1] ANT selection failed band=%s requested=ANT%d", band.lower(), target)
            return False
        confirmed = read() if callable(read) else None
        if confirmed is not None and confirmed != target:
            LOGGER.error(
                "[FTX1] ANT selection verification failed band=%s requested=ANT%d observed=ANT%d",
                band.lower(),
                target,
                confirmed,
            )
            return False
        LOGGER.info("[FTX1] ANT selected band=%s antenna=ANT%d", band.lower(), target)
        return True

    def delete_profile(self, band: str) -> bool:
        if self.profiles.pop(band.lower(), None) is None:
            return False
        self._notify()
        LOGGER.info("[FTX1] Deleted manual band profile %s", band.lower())
        return True

    def update_profile_attenuation(self, band: str, attenuation: int) -> None:
        """Create or update the automatic ALC attenuation learned for a band."""
        normalized = band.lower()
        profile = self.profiles.get(normalized)
        if profile is not None and profile.tx_audio_attenuation == attenuation:
            return
        legacy_gain = profile.usb_mod_gain if profile is not None else 0
        self.profiles[normalized] = self._validate_profile(normalized, legacy_gain, attenuation)
        self._notify()
        LOGGER.info("[FTX1] Saved ALC-learned attenuation band=%s ATT=%d", normalized, attenuation)

    def reset_profiles(self) -> None:
        if self.profiles:
            self.profiles.clear()
            self._notify()
        LOGGER.info("[FTX1] Reset all manual band profiles")

    def snapshot(self, current_band: str | None, current_attenuation: int | None) -> dict[str, object]:
        profile = self.profiles.get((current_band or "").lower())
        observed_antenna = getattr(self.cat, "selected_hf_antenna", None)
        configured = self.antenna_map.get((current_band or "").lower())
        return {
            "connected": self.cat.is_ready,
            "band": current_band,
            "current_usb_mod_gain": None,
            "current_tx_audio_attenuation": current_attenuation,
            "saved_usb_mod_gain": None,
            "saved_tx_audio_attenuation": profile.tx_audio_attenuation if profile else None,
            "profile_count": len(self.profiles),
            "hf_antenna": observed_antenna,
            "configured_hf_antenna": configured,
            "hf_antenna_map": dict(self.antenna_map),
        }

    @staticmethod
    def _validate_profile(band: str, gain: int, attenuation: int) -> FTX1BandDriveProfile:
        normalized_band = band.lower()
        if normalized_band not in FTX1_BANDS:
            raise ValueError(f"unsupported FTX-1 band: {band}")
        if not 0 <= gain <= 100 or not 0 <= attenuation <= 450:
            raise ValueError("FTX-1 profile values are out of range")
        return FTX1BandDriveProfile(normalized_band, gain, attenuation)

    @classmethod
    def _load_profiles(cls, values: dict[str, dict[str, int]]) -> dict[str, FTX1BandDriveProfile]:
        profiles: dict[str, FTX1BandDriveProfile] = {}
        for band, value in values.items():
            if not isinstance(value, dict):
                continue
            try:
                profiles[band.lower()] = cls._validate_profile(
                    band,
                    value.get("usb_mod_gain", 0),
                    value["tx_audio_attenuation"],
                )
            except (KeyError, TypeError, ValueError):
                continue
        return profiles

    def _notify(self) -> None:
        if self._changed is not None:
            self._changed({band: profile.to_settings() for band, profile in self.profiles.items()})
