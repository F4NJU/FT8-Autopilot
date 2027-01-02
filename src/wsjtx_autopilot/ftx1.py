"""FTX-1 CAT-2 manual band-drive profiles."""

import logging
import re
from dataclasses import dataclass, replace
from typing import Callable, Protocol

from .config.settings import FTX1_POWER_WATTS, ftx1_power_levels

try:
    import serial
except ImportError:  # pragma: no cover - exercised by packaged dependency checks
    serial = None  # type: ignore[assignment]


LOGGER = logging.getLogger(__name__)
MAX_ATT_DEVIATION = 12
FTX1_BANDS = ("160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m")


@dataclass(frozen=True, slots=True)
class FTX1BandDriveProfile:
    band: str
    usb_mod_gain: int
    tx_audio_attenuation: int
    validated_attenuation: int | None = None
    protective_attenuation: int | None = None
    power_levels: tuple[tuple[int, int], ...] = ()

    def to_settings(self) -> dict[str, int]:
        result = {"tx_audio_attenuation": self.tx_audio_attenuation}
        if self.validated_attenuation is not None:
            result["validated_attenuation"] = self.validated_attenuation
        if self.protective_attenuation is not None:
            result["protective_attenuation"] = self.protective_attenuation
        result.update({f"att_{watts}w": att for watts, att in self.power_levels})
        return result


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

    def probe_link(self) -> bool:
        if not self.is_ready:
            return self.identify()
        return "ID0840;" in (self._query("ID;") or "")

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
    ) -> None:
        self.cat = cat
        self.profiles = self._load_profiles(profiles or {})
        self._session_cuts: dict[str, int] = {}
        self._changed = changed
        self._set_tx_audio_attenuation = set_tx_audio_attenuation
        self._is_transmitting = is_transmitting or (lambda: False)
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
        previous = self.profiles.get(profile.band)
        self.profiles[profile.band] = replace(
            profile, validated_attenuation=previous.validated_attenuation if previous else None,
        )
        self._notify()
        LOGGER.info("[FTX1] Saved manual band profile %s USB_GAIN=%d ATT=%d", profile.band, gain, attenuation)

    def remember_cut(self, band: str, attenuation: int, *, persist: bool = False) -> None:
        """A conservative restart level, separate from the validated reference."""
        profile = self.profiles.get(band)
        if (not profile or profile.validated_attenuation is None or type(attenuation) is not int
                or not max(profile.tx_audio_attenuation, profile.validated_attenuation) < attenuation <= 450):
            return
        self._session_cuts[band] = max(attenuation, self._session_cuts.get(band, 0))
        if persist and attenuation > (profile.protective_attenuation or 0):
            self.profiles[band] = replace(profile, protective_attenuation=attenuation)
            self._notify()
            LOGGER.info("[DRIVE] Saved protective start %s ATT=%d", band, attenuation)

    def start_attenuation(self, band: str) -> int:
        profile = self.profiles[band.lower()]
        return max(profile.tx_audio_attenuation, profile.protective_attenuation or 0,
                   self._session_cuts.get(profile.band, 0))

    def power_level(self, band: str, watts: int) -> int | None:
        """Return the exact FT8 level if still consistent with the band's reference."""
        profile = self.profiles.get(band.lower())
        if profile is None or type(watts) is not int or watts not in FTX1_POWER_WATTS:
            return None
        level = dict(profile.power_levels).get(watts)
        return level if level is not None and not self.anomalous(band, level) else None

    def remember_power_level(self, band: str, watts: int, attenuation: int) -> None:
        """Record a proven FT8 level in RX, without applying it or changing the base profile."""
        profile = self.profiles.get(band.lower())
        if (profile is None or type(watts) is not int or watts not in FTX1_POWER_WATTS
                or type(attenuation) is not int or not 0 <= attenuation <= 450
                or self.anomalous(band, attenuation) or self._is_transmitting()):
            return
        levels = dict(profile.power_levels)
        if levels.get(watts) == attenuation:
            return
        levels[watts] = attenuation
        self.profiles[profile.band] = replace(profile, power_levels=tuple(sorted(levels.items())))
        self._notify()

    def apply_profile(self, band: str, current_attenuation: int | None, *, force_attenuation: bool = False,
                      target_attenuation: int | None = None) -> bool:
        profile = self.profiles.get(band.lower())
        if profile is None:
            LOGGER.info("[FTX1] No saved drive profile for %s; keeping current settings", band)
            return False
        if self._is_transmitting():
            LOGGER.warning("[FTX1] Manual band profile deferred: radio is transmitting")
            return False
        if self.anomalous(band, profile.tx_audio_attenuation):
            LOGGER.warning("[BAND-DRIVE] Refusing anomalous stored profile for %s", band)
            return False
        target = self.start_attenuation(band) if target_attenuation is None else target_attenuation
        if type(target) is not int or not 0 <= target <= 450:
            LOGGER.warning("[BAND-DRIVE] Invalid target attenuation for %s", band)
            return False
        if force_attenuation or current_attenuation != target or target != profile.tx_audio_attenuation:
            if self._set_tx_audio_attenuation is None or not self._set_tx_audio_attenuation(target):
                LOGGER.error("[FTX1] Manual band profile apply failed: WSJT-X attenuation")
                return False
        LOGGER.info("[FTX1] Loaded band profile %s ATT=%d; USB MOD GAIN left untouched", profile.band, target)
        return True

    def delete_profile(self, band: str) -> bool:
        if self.profiles.pop(band.lower(), None) is None:
            return False
        self._session_cuts.pop(band.lower(), None)
        self._notify()
        LOGGER.info("[FTX1] Deleted manual band profile %s", band.lower())
        return True

    def anomalous(self, band: str, attenuation: int) -> bool:
        profile = self.profiles.get(band.lower())
        if profile is None or profile.validated_attenuation is None:
            return False
        return abs(attenuation - profile.validated_attenuation) >= MAX_ATT_DEVIATION

    def unsafe_increase(self, band: str, current: int, requested: int) -> bool:
        return (current - requested >= MAX_ATT_DEVIATION or self.anomalous(band, current)
                or self.anomalous(band, requested))

    def restore_validated(self, band: str, expected: int) -> bool:
        """Restore only the stored profile. Never send live commands from this operation."""
        profile = self.profiles.get(band)
        if (self._is_transmitting() or profile is None or profile.validated_attenuation is None
                or profile.validated_attenuation != expected or profile.tx_audio_attenuation == expected):
            return False
        self.profiles[band] = replace(profile, tx_audio_attenuation=expected)
        self._notify()
        return True

    def update_profile_attenuation(self, band: str, attenuation: int, *, validated: bool = False) -> None:
        """Create or update the automatic ALC attenuation learned for a band."""
        normalized = band.lower()
        profile = self.profiles.get(normalized)
        if normalized not in FTX1_BANDS or self.anomalous(normalized, attenuation):
            return
        reference = attenuation if validated else profile.validated_attenuation if profile else None
        candidate = self._validate_profile(normalized, profile.usb_mod_gain if profile else 0, attenuation)
        candidate = replace(candidate, validated_attenuation=reference,
                            power_levels=profile.power_levels if profile else ())
        if profile and profile.protective_attenuation and not validated:
            candidate = replace(candidate, protective_attenuation=profile.protective_attenuation)
        if validated:
            self._session_cuts.pop(normalized, None)
        if candidate == profile:
            return
        self.profiles[normalized] = candidate
        self._notify()
        LOGGER.info("[FTX1] Saved ALC-learned attenuation band=%s ATT=%d", normalized, attenuation)

    def confirm_protective_cut(self, band: str, reference: int, attenuation: int) -> bool:
        """Commit a proven reduction only. Never send a command or increase drive here."""
        profile = self.profiles.get(band)
        if (not profile or profile.validated_attenuation != reference or self._is_transmitting()
                or not max(reference, profile.tx_audio_attenuation) < attenuation <= 450):
            return False
        self._session_cuts.pop(band, None)
        self.profiles[band] = replace(profile, tx_audio_attenuation=attenuation, validated_attenuation=attenuation,
                                      protective_attenuation=None)
        self._notify()
        LOGGER.info("[DRIVE] Relearned %s after protective cut ATT=%d->%d", band, reference, attenuation)
        return True

    def reset_profiles(self) -> None:
        if self.profiles:
            self._session_cuts.clear()
            self.profiles.clear()
            self._notify()
        LOGGER.info("[FTX1] Reset all manual band profiles")

    def snapshot(self, current_band: str | None, current_attenuation: int | None) -> dict[str, object]:
        profile = self.profiles.get((current_band or "").lower())
        return {
            "connected": self.cat.is_ready,
            "band": current_band,
            "current_usb_mod_gain": None,
            "current_tx_audio_attenuation": current_attenuation,
            "saved_usb_mod_gain": None,
            "saved_tx_audio_attenuation": profile.tx_audio_attenuation if profile else None,
            "profile_count": len(self.profiles),
            "protective_start": (self.start_attenuation(profile.band) if profile and
                                 self.start_attenuation(profile.band) > profile.tx_audio_attenuation else None),
            "validated_attenuation": profile.validated_attenuation if profile else None,
            "profile_warning": bool(profile and (
                self.anomalous(profile.band, profile.tx_audio_attenuation)
                or (current_attenuation is not None and self.anomalous(profile.band, current_attenuation))
            )),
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
                profile = cls._validate_profile(
                    band,
                    value.get("usb_mod_gain", 0),
                    value["tx_audio_attenuation"],
                )
                reference = value.get("validated_attenuation")
                if type(reference) is int and 0 <= reference <= 450:
                    profile = replace(profile, validated_attenuation=reference)
                    cut = value.get("protective_attenuation")
                    if type(cut) is int and max(reference, profile.tx_audio_attenuation) < cut <= 450:
                        profile = replace(profile, protective_attenuation=cut)
                profiles[band.lower()] = replace(profile, power_levels=tuple(sorted(ftx1_power_levels(value).items())))
            except (KeyError, TypeError, ValueError):
                continue
        return profiles

    def _notify(self) -> None:
        if self._changed is not None:
            self._changed({band: profile.to_settings() for band, profile in self.profiles.items()})
