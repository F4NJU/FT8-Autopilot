"""FT8 power-specific AP1 levels. No radio or UDP connection."""

import json

from wsjtx_autopilot.config import SettingsStore, UserSettings
from wsjtx_autopilot.ftx1 import FTX1BandDriveController


BASE = {"tx_audio_attenuation": 38, "validated_attenuation": 38, "protective_attenuation": 62}


def test_levels_round_trip_by_band_and_watts_without_changing_the_profile(tmp_path):
    changes, sent = [], []
    drive = FTX1BandDriveController(
        object(), {"20m": BASE, "15m": BASE}, changed=changes.append,
        set_tx_audio_attenuation=lambda att: sent.append(att) or True,
    )
    drive.remember_power_level("20M", 50, 37)
    drive.remember_power_level("20m", 65, 41)
    drive.remember_power_level("15m", 50, 43)
    drive.remember_power_level("20m", 50, 39)
    drive.remember_power_level("20m", 50, 39)
    assert len(changes) == 4 and not sent
    assert changes[-1] == {
        "20m": {**BASE, "att_50w": 39, "att_65w": 41},
        "15m": {**BASE, "att_50w": 43},
    }
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(ftx1_band_profiles=changes[-1]))
    config = store.load().to_app_config(tmp_path / "worked.db")
    loaded = FTX1BandDriveController(object(), config.ftx1_band_profiles)
    assert loaded.power_level("20M", 50) == 39
    assert loaded.power_level("20m", 65) == 41
    assert loaded.power_level("15m", 50) == 43
    assert loaded.power_level("15m", 65) is None
    assert loaded.power_level("20m", 49) is None
    assert loaded.start_attenuation("20m") == 62


def test_strict_power_keys_and_values_on_settings_and_direct_load(tmp_path):
    valid = {"tx_audio_attenuation": 38, "att_5w": 0, "att_100w": 450}
    malformed = {
        "att_4w": 40, "att_101w": 40, "att_050w": 40, "att_50W": 40, "att_50.0w": 40,
        "att_50w": True, "att_51w": "38", "att_52w": 38.0, "att_53w": -1, "att_54w": 451,
    }
    profiles = {"20m": {**valid, **malformed}}
    store = SettingsStore(tmp_path / "settings.json")
    store.path.write_text(json.dumps({"ftx1_band_profiles": profiles}), encoding="utf-8")
    assert store.load().ftx1_band_profiles == {"20m": valid}
    drive = FTX1BandDriveController(object(), profiles)
    assert drive.profiles["20m"].to_settings() == valid
    assert drive.power_level("20m", 5) == 0
    assert drive.power_level("20m", 100) == 450


def test_refuse_unproven_updates_and_inexact_lookups():
    changes = []
    drive = FTX1BandDriveController(object(), {"20m": {**BASE, "att_50w": 38}}, changed=changes.append)
    for watts in (4, 101, 50.0, "50", True, None):
        drive.remember_power_level("20m", watts, 39)
        assert drive.power_level("20m", watts) is None
    for att in (-1, 451, 26, 50, 37.0, "37", True, None):
        drive.remember_power_level("20m", 50, att)
    drive.remember_power_level("10m", 50, 37)
    assert drive.power_level("10m", 50) is None
    assert drive.power_level("20m", 50) == 38
    assert not changes


def test_automatic_changes_retain_original_levels_but_recheck_current_reference():
    drive = FTX1BandDriveController(object(), {"20m": BASE})
    drive.remember_power_level("20m", 50, 37)
    drive.update_profile_attenuation("20m", 39)
    drive.update_profile_attenuation("20m", 40, validated=True)
    assert drive.power_level("20m", 50) == 37
    drive.remember_cut("20m", 61, persist=True)
    assert drive.confirm_protective_cut("20m", 40, 61)
    assert drive.profiles["20m"].to_settings()["att_50w"] == 37
    assert drive.power_level("20m", 50) is None


def test_manual_replacement_delete_and_reset_forget_learned_levels():
    drive = FTX1BandDriveController(object(), {"20m": BASE, "15m": BASE})
    for band in ("20m", "15m"):
        drive.remember_power_level(band, 50, 37)
    assert drive.save_current_profile("20m", 38)
    assert drive.power_level("20m", 50) is None
    assert drive.power_level("15m", 50) == 37
    assert drive.delete_profile("15m")
    drive.save_profile("15m", 0, 38)
    assert drive.power_level("15m", 50) is None
    drive.remember_power_level("20m", 50, 37)
    drive.reset_profiles()
    assert not drive.profiles


def test_explicit_target_respects_tx_guard_and_stored_profile_checks():
    sent = []
    transmitting = True
    drive = FTX1BandDriveController(
        object(), {"20m": BASE, "15m": {**BASE, "tx_audio_attenuation": 50}},
        set_tx_audio_attenuation=lambda att: sent.append(att) or True,
        is_transmitting=lambda: transmitting,
    )
    drive.remember_power_level("20m", 50, 37)
    assert drive.power_level("20m", 50) is None
    assert not drive.apply_profile("20m", 62, target_attenuation=37)
    transmitting = False
    assert not drive.apply_profile("15m", 62, target_attenuation=37)
    assert not drive.apply_profile("10m", 62, target_attenuation=37)
    for invalid in (-1, 451, True, 37.0, "37"):
        assert not drive.apply_profile("20m", 62, target_attenuation=invalid)
    assert not sent
    assert drive.apply_profile("20m", 62, target_attenuation=37)
    assert drive.apply_profile("20m", 38, target_attenuation=38, force_attenuation=True)
    assert drive.apply_profile("20m", 38)
    assert sent == [37, 38, 62]
