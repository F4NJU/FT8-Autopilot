"""Traffic profile persistence and switching. No UI, radio or live settings."""

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from wsjtx_autopilot.config import ActivityPolicy, DirectCallPolicy, SettingsStore, UserSettings
from wsjtx_autopilot.config.traffic_profiles import PRESETS, TrafficProfiles, profile_name, restore, snapshot


@pytest.fixture
def traffic():
    return UserSettings(
        max_call_repeats=-1, max_exchange_repeats=0, stalled_qso_cooldown_seconds=240,
        minimum_snr=-17, preferred_continents={"NA", "EU"}, preferred_dxcc={"VK", "JA"},
        direct_call_policy=DirectCallPolicy.NORMAL, pota_policy=ActivityPolicy.PRIORITY,
        sota_policy=ActivityPolicy.IGNORE, qrp_policy=ActivityPolicy.PRIORITY,
        dx_targets="JA1ABC", dx_order="special,personal,dxcc", cq_mode="mix", cq_free_audio=True,
        cq_series_limit=7, cq_pause_seconds=180, cq_interval_seconds=60, cq_listen_seconds=90,
        automatic_band_hopping_enabled=True, allowed_auto_hop_bands=["40m", "20m"],
        auto_hop_band_frequencies={"20m": {"FT8": 14074000, "FT4": 14080000}},
        forced_band_hopping_enabled=True, forced_band_hop_bands=["20m", "40m"],
        rotation_windows={"40m": "21:00-03:00"}, forced_band_hop_interval_minutes=12,
    )


def test_named_profile_round_trip_has_no_shared_mutable_settings(tmp_path, traffic):
    path = tmp_path / "nested" / "settings.json"
    profiles = TrafficProfiles(path)
    assert profiles.named == {} and profiles.previous is None
    original = deepcopy(traffic)
    assert profiles.save("  E\u0301té  ", traffic) == "Été"
    assert profiles.path == path.with_name("traffic-profiles.json")
    assert not path.exists()
    traffic.preferred_dxcc.clear()
    traffic.forced_band_hop_bands.reverse()
    traffic.auto_hop_band_frequencies["20m"]["FT8"] = 1
    data = profiles.named["Été"]
    assert data == TrafficProfiles(path).named["Été"]
    assert data["preferred_dxcc"] == ["JA", "VK"]
    result = restore(UserSettings(), data)
    assert result == original
    assert result.direct_call_policy is DirectCallPolicy.NORMAL
    assert result.pota_policy is result.qrp_policy is ActivityPolicy.PRIORITY
    assert result.sota_policy is ActivityPolicy.IGNORE
    result.rotation_windows.clear()
    result.allowed_auto_hop_bands.clear()
    result.auto_hop_band_frequencies["20m"].clear()
    assert data == snapshot(original)


def test_rename_overwrite_and_delete_are_explicit(tmp_path, traffic):
    path = tmp_path / "settings.json"
    profiles = TrafficProfiles(path)
    profiles.save("DX", traffic)
    profiles.save("Été", UserSettings())
    with pytest.raises(FileExistsError):
        profiles.save(" e\u0301TÉ ", traffic)
    with pytest.raises(FileExistsError):
        profiles.rename("DX", "été")
    assert profiles.rename("DX", "dx") == "dx"
    assert profiles.rename("dx", "Soir") == "Soir"
    assert TrafficProfiles(path).named["Soir"] == snapshot(traffic)
    profiles.save("Soir", UserSettings(), overwrite=True)
    profiles.delete("Été")
    assert TrafficProfiles(path).named == {"Soir": snapshot(UserSettings())}


@pytest.mark.parametrize("name", ["", " \t ", "A\nB", "A\x00B", "x" * 49])
def test_invalid_names_cannot_change_existing_library(tmp_path, name):
    profiles = TrafficProfiles(tmp_path / "settings.json")
    good = "é" * 48
    assert profile_name(good) == good
    profiles.save(good, UserSettings())
    before = profiles.path.read_bytes()
    with pytest.raises(ValueError):
        profiles.rename(good, name)
    with pytest.raises(ValueError):
        profiles.before_switch(UserSettings(), name)
    assert profiles.path.read_bytes() == before and profiles.previous is None


def test_switch_with_optional_name_keeps_an_independent_previous_copy(tmp_path, traffic):
    path = tmp_path / "settings.json"
    profiles = TrafficProfiles(path)
    profiles.before_switch(traffic, " Avant ")
    assert profiles.previous == profiles.named["Avant"] == snapshot(traffic)
    profiles.previous["rotation_windows"].clear()
    assert profiles.named["Avant"] == snapshot(traffic)
    profiles = TrafficProfiles(path)
    with pytest.raises(FileExistsError):
        profiles.before_switch(UserSettings(), "avant")
    assert profiles.previous == snapshot(traffic)
    current = UserSettings()
    restored = restore(current, profiles.previous)
    profiles.before_switch(current, None)
    reloaded = TrafficProfiles(path)
    assert restored == traffic
    assert reloaded.named == {"Avant": snapshot(traffic)}
    assert restore(restored, reloaded.previous) == current


def test_station_secrets_and_exclusions_never_follow_a_profile(tmp_path):
    station = UserSettings(
        local_callsign="K1ABC", udp_port=3344, ftx1_cat2_port="COM93", ftx1_swr_limit=1.6,
        ftx1_band_profiles={"20m": {"tx_audio_attenuation": 65, "att_50w": 52}},
        wavelog_api_token="private-token", special_calls_api_key="private-spots",
        autolog_qrz_api_key="private-qrz", autolog_adif_path="private-log", autolog_wave=True,
        do_not_call={"W1ABC"}, ignore_incoming={"W2ABC"}, blacklist={"W3ABC"},
    )
    path = tmp_path / "settings.json"
    path.write_text("unchanged", encoding="utf-8")
    profiles = TrafficProfiles(path)
    profiles.before_switch(station, "Base")
    profiles.save("DX", UserSettings(selection_strategy="distance"))
    assert path.read_text(encoding="utf-8") == "unchanged"
    assert "private-" not in profiles.path.read_text(encoding="utf-8")
    assert profiles.previous == profiles.named["Base"] == snapshot(UserSettings())
    applied = restore(station, profiles.named["DX"])
    assert applied == replace(station, selection_strategy="distance")
    applied.blacklist.clear()
    applied.ftx1_band_profiles["20m"].clear()
    assert station.blacklist == {"W3ABC"} and station.ftx1_band_profiles["20m"]["att_50w"] == 52


def test_presets_change_only_repeats_and_strategy(traffic):
    original = deepcopy(traffic)
    assert [(p.calls, p.stages, p.strategy) for p in PRESETS] == [
        (3, 4, "score"), (2, 3, "signal"), (5, 6, "distance"),
    ]
    for preset in PRESETS:
        result = preset.apply(traffic)
        assert result == replace(original, max_call_repeats=preset.calls - 1, max_exchange_repeats=preset.stages - 1,
                                 selection_strategy=preset.strategy)
        result.allowed_auto_hop_bands.clear()
        assert traffic == original


@pytest.mark.parametrize("field,value", [
    ("wavelog_api_token", "extra"), ("ftx1_cat2_port", "extra"), ("blacklist", []),
    ("max_call_repeats", True), ("max_exchange_repeats", 21), ("direct_call_policy", "unknown"),
    ("preferred_dxcc", ["JA", "JA"]), ("forced_band_hop_bands", "40m"), ("rotation_windows", {"10m": "03:00-05:00"}),
])
def test_restore_rejects_extra_or_inconsistent_fields(traffic, field, value):
    data = snapshot(traffic)
    data[field] = value
    with pytest.raises(ValueError):
        restore(UserSettings(), data)


@pytest.mark.parametrize("case", ["truncated", "version", "missing", "collision", "previous"])
def test_corrupt_library_is_not_overwritten(tmp_path, case):
    path = tmp_path / "settings.json"
    profiles = TrafficProfiles(path)
    profiles.before_switch(UserSettings(), "DX")
    payload = json.loads(profiles.path.read_bytes())
    if case == "version":
        payload["version"] = True
    elif case == "missing":
        del payload["profiles"]["DX"]["cq_mode"]
    elif case == "collision":
        payload["profiles"]["dx"] = payload["profiles"]["DX"]
    elif case == "previous":
        payload["previous"]["selection_strategy"] = "invalid"
    raw = b"{" if case == "truncated" else json.dumps(payload).encode()
    profiles.path.write_bytes(raw)
    with pytest.raises(ValueError):
        TrafficProfiles(path)
    assert profiles.path.read_bytes() == raw


def test_concurrent_writer_does_not_replace_profiles_or_leave_a_temporary_file(tmp_path, traffic):
    path = tmp_path / "settings.json"
    first = TrafficProfiles(path)
    first.save("A", traffic)
    stale = TrafficProfiles(path)
    first.before_switch(UserSettings(), "B")
    winner = first.path.read_bytes()
    with pytest.raises(OSError):
        stale.before_switch(traffic, "C")
    assert stale.previous is None and stale.named == {"A": snapshot(traffic)}
    assert first.path.read_bytes() == winner
    assert list(tmp_path.iterdir()) == [first.path]


def test_switch_only_writes_changed_fields_and_keeps_unrecognized_or_encrypted_settings(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    raw = {"local_callsign": "K1ABC", "future_field": {"enabled": True}, "autolog_qrz_api_key": "dpapi:unknown"}
    store.path.write_text(json.dumps(raw), encoding="utf-8")
    current = store.load()
    profiles = TrafficProfiles(store.path)
    target = replace(current, pskreporter_mqtt_enabled=True, adaptive_opportunity_quiet_minutes=8.5,
                     local_callsign="K1XYZ", autolog_qrz_api_key="not-copied")
    applied = profiles.activate(store, current, target, "Avant")
    assert applied == store.load() == replace(current, pskreporter_mqtt_enabled=True, adaptive_opportunity_quiet_minutes=8.5)
    assert json.loads(store.path.read_bytes()) == dict(raw, pskreporter_mqtt_enabled=True,
                                                      adaptive_opportunity_quiet_minutes=8.5)
    assert "dpapi" not in profiles.path.read_text(encoding="utf-8")


def test_failed_settings_replace_leaves_the_previous_profile_available(tmp_path, monkeypatch):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(store.load())
    current = store.load()
    profiles = TrafficProfiles(store.path)
    profiles.before_switch(PRESETS[1].apply(current), "Matin")
    before = profiles.path.read_bytes(), store.path.read_bytes()
    original = Path.replace

    def locked(path, dest):
        if dest == store.path:
            raise PermissionError("locked")
        return original(path, dest)

    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(PermissionError):
        profiles.activate(store, current, PRESETS[2].apply(current), "Soir")
    assert (profiles.path.read_bytes(), store.path.read_bytes()) == before
    assert profiles.previous == snapshot(PRESETS[1].apply(current)) and "Soir" not in profiles.named
    assert set(tmp_path.iterdir()) == {profiles.path, store.path}


@pytest.mark.parametrize("data", [b"{", b"[]", b'{"max_call_repeats":9}'])
def test_reject_broken_or_stale_settings_before_switch(tmp_path, data):
    store = SettingsStore(tmp_path / "settings.json")
    current = store.load()
    store.path.write_bytes(data)
    profiles = TrafficProfiles(store.path)
    with pytest.raises(ValueError):
        profiles.activate(store, current, PRESETS[1].apply(current), "Soir")
    assert store.path.read_bytes() == data and not profiles.path.exists()
