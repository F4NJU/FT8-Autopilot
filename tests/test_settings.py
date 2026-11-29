import json
from pathlib import Path

from wsjtx_autopilot.config import ActivityPolicy, DirectCallPolicy, SettingsStore, UserSettings


def test_runtime_config_keeps_alc_and_band_profile_options_independent() -> None:
    settings = UserSettings(
        ftx1_alc_control_enabled=False,
        ftx1_auto_apply_band_profiles=True,
    )

    config = settings.to_app_config(Path("worked.sqlite3"))

    assert not config.ftx1_alc_control_enabled
    assert config.ftx1_auto_apply_band_profiles


def test_legacy_max_actions_setting_is_ignored(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"max_actions": 9, "local_callsign": "F4NJU"}), encoding="utf-8")

    settings = SettingsStore(path).load()

    assert not hasattr(settings, "max_actions")
    assert settings.local_callsign == "F4NJU"


def test_legacy_alc_target_is_migrated_to_power_correlated_reference() -> None:
    settings = UserSettings(ftx1_alc_minimum=0.02, ftx1_alc_maximum=0.08)

    settings.normalize()

    assert settings.ftx1_alc_minimum == 0.23
    assert settings.ftx1_alc_maximum == 0.30


def test_settings_round_trip_without_runtime_arming(tmp_path) -> None:
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    settings = UserSettings(
        local_callsign=" f4nju ",
        preferred_continents={"eu"},
        preferred_dxcc={"on"},
        direct_call_policy=DirectCallPolicy.NORMAL,
        blacklist={" dl1bad "},
        pota_policy=ActivityPolicy.PRIORITY,
        prioritize_special_calls_in_reply=True,
        prioritize_favorable_path_in_reply=True,
        respond_to_cq_dx=True,
        exclude_previously_worked_calls=True,
        max_no_progress_periods=12,
        stalled_qso_cooldown_seconds=420,
        remote_busy_cooldown_seconds=240,
        max_remote_cq_during_attempt=3,
        remote_returned_to_cq_cooldown_seconds=75,
        finalization_hold_periods=2,
        final_tx_timeout_periods=3,
        max_final_retries=4,
        pending_direct_ttl_seconds=90,
        forced_band_hopping_enabled=True,
        forced_band_hop_bands=["20m", "30m", "40m"],
        forced_band_hop_interval_minutes=10,
        forced_band_hop_settle_seconds=30,
        allowed_auto_hop_bands=["20m", "30m", "40m"],
        ftx1_cat2_enabled=True,
        ftx1_cat2_confirmed_ftx1=True,
        ftx1_cat2_port="COM5",
        ftx1_cat2_baudrate=38_400,
        ftx1_cat2_timeout_seconds=0.4,
        ftx1_auto_apply_band_profiles=True,
        ftx1_band_profiles={"20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118}, "40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145}},
        discord_presence_enabled=True,
        discord_application_id="1561768680193400902",
        wavelog_api_url="https://wavelog.example/index.php/api/v2",
        wavelog_api_token="wl2_test-token",
        wavelog_lotw_refresh_minutes=90,
        wavelog_unconfirmed_dxcc_only=True,
        launch_wsjtx_with_autopilot=True,
        wsjtx_executable_path=" C:/Radio/WSJT-X/bin/wsjtx.exe ",
    )

    store.save(settings)
    loaded = store.load()
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert loaded.local_callsign == "F4NJU"
    assert loaded.preferred_continents == {"EU"}
    assert loaded.preferred_dxcc == {"ON"}
    assert loaded.direct_call_policy is DirectCallPolicy.NORMAL
    assert loaded.blacklist == {"DL1BAD"}
    assert loaded.pota_policy is ActivityPolicy.PRIORITY
    assert loaded.prioritize_special_calls_in_reply
    assert loaded.prioritize_favorable_path_in_reply
    assert loaded.respond_to_cq_dx
    assert loaded.exclude_previously_worked_calls
    assert loaded.max_no_progress_periods == 12
    assert loaded.stalled_qso_cooldown_seconds == 420
    assert loaded.remote_busy_cooldown_seconds == 240
    assert loaded.max_remote_cq_during_attempt == 3
    assert loaded.remote_returned_to_cq_cooldown_seconds == 75
    assert loaded.finalization_hold_periods == 2
    assert loaded.final_tx_timeout_periods == 3
    assert loaded.max_final_retries == 4
    assert loaded.pending_direct_ttl_seconds == 90
    assert loaded.forced_band_hopping_enabled
    assert loaded.forced_band_hop_bands == ["20m", "30m", "40m"]
    assert loaded.forced_band_hop_interval_minutes == 10
    assert loaded.forced_band_hop_settle_seconds == 30
    assert loaded.allowed_auto_hop_bands == ["20m", "30m", "40m"]
    assert loaded.ftx1_cat2_enabled
    assert loaded.ftx1_cat2_confirmed_ftx1
    assert loaded.ftx1_cat2_port == "COM5"
    assert loaded.ftx1_cat2_baudrate == 38_400
    assert loaded.ftx1_cat2_timeout_seconds == 0.4
    assert loaded.ftx1_auto_apply_band_profiles
    assert loaded.ftx1_band_profiles == {"20m": {"tx_audio_attenuation": 118}, "40m": {"tx_audio_attenuation": 145}}
    assert loaded.discord_presence_enabled
    assert loaded.discord_application_id == "1561768680193400902"
    assert loaded.wavelog_api_url == "https://wavelog.example/index.php/api/v2"
    assert loaded.wavelog_api_token == "wl2_test-token"
    assert loaded.wavelog_lotw_refresh_minutes == 90
    assert loaded.wavelog_unconfirmed_dxcc_only
    assert loaded.launch_wsjtx_with_autopilot
    assert loaded.wsjtx_executable_path == "C:/Radio/WSJT-X/bin/wsjtx.exe"
    assert "usb_mod_gain" not in payload["ftx1_band_profiles"]["20m"]
    assert "armed" not in payload


def test_invalid_settings_fall_back_safely(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"direct_call_policy": "bad", "blacklist": null}', encoding="utf-8")

    loaded = SettingsStore(path).load()

    assert loaded.direct_call_policy is DirectCallPolicy.ALWAYS_PRIORITY
    assert loaded.blacklist == set()


def test_existing_legacy_settings_enable_bundled_ap1_once(monkeypatch, tmp_path) -> None:
    app_root = tmp_path / "app"
    bundled = app_root / "_internal" / "wsjtx-ap1" / "bin" / "wsjtx.exe"
    bundled.parent.mkdir(parents=True)
    bundled.touch()
    monkeypatch.setenv("WSJTX_AUTOPILOT_APP_DIR", str(app_root))
    path = tmp_path / "settings.json"
    path.write_text('{"local_callsign": "F4NJU"}', encoding="utf-8")

    assert SettingsStore(path).load().launch_wsjtx_with_autopilot


def test_existing_explicitly_disabled_integrated_wsjtx_is_preserved(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        '{"local_callsign": "F4NJU", "launch_wsjtx_with_autopilot": false}',
        encoding="utf-8",
    )

    assert not SettingsStore(path).load().launch_wsjtx_with_autopilot


def test_non_object_settings_fall_back_safely(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("[]", encoding="utf-8")

    assert SettingsStore(path).load() == UserSettings()


def test_legacy_retired_options_are_ignored_and_removed_on_save(tmp_path) -> None:
    path = tmp_path / "settings.json"
    retired_frequency = "_".join(("smart", "tx", "frequency"))
    retired_gap = "_".join(("smart", "tx", "find", "free"))
    path.write_text(
        json.dumps({retired_frequency: True, retired_gap: False}),
        encoding="utf-8",
    )

    loaded = SettingsStore(path).load()

    SettingsStore(path).save(loaded)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert retired_frequency not in payload
    assert retired_gap not in payload


def test_settings_store_accepts_qt_string_enum_values(tmp_path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    settings = UserSettings(
        direct_call_policy="normal",  # type: ignore[arg-type]
        pota_policy="priority",  # type: ignore[arg-type]
    )

    store.save(settings)

    loaded = store.load()
    assert loaded.direct_call_policy is DirectCallPolicy.NORMAL
    assert loaded.pota_policy is ActivityPolicy.PRIORITY


def test_ftx1_profiles_ignore_legacy_learning_data(tmp_path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    store.path.write_text('{"ftx1_auto_drive_enabled": true, "ftx1_drive_calibrations": {"20m/50": {"usb_mod_gain": 36}}, "ftx1_band_profiles": {"20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118}}}', encoding="utf-8")
    loaded = store.load()

    assert loaded.ftx1_band_profiles == {"20m": {"tx_audio_attenuation": 118}}


def test_ftx1_antenna_map_defaults_and_custom_values_survive_round_trip(tmp_path) -> None:
    from wsjtx_autopilot.ftx1 import FTX1_DEFAULT_ANTENNA_MAP

    store = SettingsStore(tmp_path / "settings.json")
    assert store.load().ftx1_antenna_map == FTX1_DEFAULT_ANTENNA_MAP

    store.save(
        UserSettings(
            ftx1_antenna_map={"20m": 2, "17m": "1", "40m": 9, "bogus": 1},
            propagation_min_decodes_to_keep=99,
        )
    )
    loaded = store.load()

    assert loaded.ftx1_antenna_map["20m"] == 2
    assert loaded.ftx1_antenna_map["17m"] == 1
    assert loaded.ftx1_antenna_map["40m"] == 1
    assert loaded.ftx1_antenna_map["160m"] == 2
    assert "bogus" not in loaded.ftx1_antenna_map
    assert loaded.propagation_min_decodes_to_keep == 20

