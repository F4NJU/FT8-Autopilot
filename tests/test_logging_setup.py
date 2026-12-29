import json
import logging
import os
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from wsjtx_autopilot import __version__
from wsjtx_autopilot.config import AppPaths, UserSettings
from wsjtx_autopilot.logging_setup import (
    cleanup_logs,
    configure_logging,
    export_diagnostic,
    sanitize,
    set_file_log_level,
)

NOW = datetime(2026, 8, 26, 12, 34, 56, 789000, tzinfo=timezone.utc)


def test_stop_counts_separate_timeout_from_readback_and_other_failures(tmp_path):
    from wsjtx_autopilot.logging_setup import _event_counts

    log = tmp_path / "session.log"
    log.write_text(
        "command failed command=T error=timed out\n"
        "command failed command=T error=PTT OFF acknowledgement timed out\n"
        "command failed command=T error=unexpected PTT OFF reply\n"
        "command rejected command=T response=RPRT -1\n"
        "command failed command=t error=timed out\n"
        "PTT OFF reason=private command_ok=False observed_ptt=False readback_ms=300\n"
        "PTT OFF reason=private command_ok=False observed_ptt=None readback_ms=500\n"
        "Holding drive: unverified SWR during RF\n", encoding="utf-8",
    )
    assert _event_counts(log) == {
        "ptt_timeout": 2, "ptt_transport_error": 1, "ptt_rejected": 1, "hamlib_timeout": 3,
        "ptt_rx_after_failed_command": 1, "drive_swr_unverified": 1,
    }


def paths(tmp_path: Path) -> AppPaths:
    return AppPaths.from_environment(
        {
            "APPDATA": str(tmp_path / "Roaming"),
            "LOCALAPPDATA": str(tmp_path / "Local"),
            "USERPROFILE": str(tmp_path / "User"),
        }
    )


def flush_logs() -> None:
    for handler in logging.getLogger().handlers:
        handler.flush()


def test_configure_logging_creates_timestamped_session_with_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected_version = f"v{__version__}-wip.5"
    monkeypatch.setenv("FT8_AUTOPILOT_VERSION", expected_version)
    session = configure_logging(paths(tmp_path), now=NOW)
    logging.getLogger("test").info("[TEST] visible")
    flush_logs()

    assert session.path.parent == tmp_path / "Local" / "FT8-AutoPilot" / "logs"
    assert session.path.name == "FT8-AutoPilot_2026-08-26_123456_789.log"
    content = session.path.read_text(encoding="utf-8")
    assert f"[APP] FT8-AutoPilot version={expected_version}" in content
    assert "[APP] git_commit=" in content
    assert "[APP] build_time=" in content
    assert "[TEST] visible" in content


def test_normal_and_debug_file_levels_can_change_at_runtime(tmp_path: Path) -> None:
    session = configure_logging(paths(tmp_path), level=logging.INFO, now=NOW)
    logger = logging.getLogger("level-test")
    logger.debug("hidden-debug")
    set_file_log_level("debug")
    logger.debug("visible-debug")
    flush_logs()

    content = session.path.read_text(encoding="utf-8")
    assert "hidden-debug" not in content
    assert "visible-debug" in content


def test_sanitize_redacts_nested_secrets() -> None:
    safe = sanitize(
        {
            "station": "F4NJU",
            "api_key": "abc",
            "nested": {"password": "def", "access_token": "ghi"},
        }
    )

    assert safe == {
        "station": "F4NJU",
        "api_key": "***REDACTED***",
        "nested": {"password": "***REDACTED***", "access_token": "***REDACTED***"},
    }


def test_export_contains_only_anonymous_counts_and_allowed_settings(tmp_path: Path) -> None:
    app_paths = paths(tmp_path)
    session = configure_logging(app_paths, now=NOW)
    session.context.wsjtx_version = "2.7.0"
    session.context.pending_direct_calls = [{"callsign": "S51DD", "repeat_count": 2}]
    logging.getLogger("test").error("command failed command=T error=timed out S51DD JN29 token=private-key")
    session.context.wsjtx_instance = "WSJT-X F4NJU"
    session.context.wsjtx_endpoint = "192.168.10.12:2300"
    session.context.adaptive = {"station": "S51DD"}
    logging.getLogger("test").warning('[TX-CAPTURE] ["no_tx",[[-30,"reply"],[0,"tx_disabled"]]]')
    logging.getLogger("test").warning('[TX-CAPTURE] ["no_tx",[[0,"S51DD"]]]')
    session.context.tx_timeline = (
        (NOW - timedelta(seconds=121), "tx"), (NOW - timedelta(seconds=120), "armed"),
        (NOW, "private-key"), (NOW, "reply"), (NOW + timedelta(minutes=2), "cq"),
    )
    session.context.tx_flags = {"sent": True, "enable_tx": False, "tx_seen": "private-key", "S51DD": True}
    flush_logs()
    settings = {"local_callsign": "F4NJU", "api_token": "do-not-export", "autolog_wave": True,
                "ftx1_cat2_enabled": "private-key", "unknown_future_setting": "secret-user"}

    destination = export_diagnostic(app_paths, settings, now=NOW + timedelta(minutes=1))

    with zipfile.ZipFile(destination) as archive:
        assert {"event-counts.json", "diagnostic.json", "settings-sanitized.json"} == set(archive.namelist())
        assert json.loads(archive.read("event-counts.json"))["current"]["ptt_timeout"] == 1
        payload = b"".join(archive.read(name) for name in archive.namelist())
        for marker in (b"192.168.", b"S51DD", b"F4NJU", b"JN29", b"private-key", b"do-not-export", b"secret-user"):
            assert marker not in payload
        diagnostic = json.loads(archive.read("diagnostic.json"))
        exported_settings = json.loads(archive.read("settings-sanitized.json"))
    assert diagnostic["wsjtx_version"] == "2.7.0"
    assert diagnostic["pending_direct_count"] == 1
    assert diagnostic["tx_incidents"]["current"] == [
        {"cause": "no_tx", "seconds_before_failure": [[-30, "reply"], [0, "tx_disabled"]]}
    ]
    assert diagnostic["seconds_before_export"] == [[-180, "armed"], [-60, "reply"]]
    assert diagnostic["tx"] == {"sent": True, "enable_tx": False}
    assert exported_settings == {"autolog_wave": True}


def test_cleanup_applies_age_and_total_size_limits(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    old = log_dir / "FT8-AutoPilot_old.log"
    first = log_dir / "FT8-AutoPilot_first.log"
    second = log_dir / "FT8-AutoPilot_second.log"
    old.write_bytes(b"old")
    first.write_bytes(b"12345678")
    second.write_bytes(b"abcdefgh")
    os.utime(old, (NOW.timestamp() - 20 * 86_400,) * 2)
    os.utime(first, (NOW.timestamp() - 20,) * 2)
    os.utime(second, (NOW.timestamp() - 10,) * 2)

    cleanup_logs(log_dir, retention_days=14, max_total_bytes=10, now=NOW)

    assert not old.exists()
    assert not first.exists()
    assert second.exists()


def test_logging_level_setting_round_trips(tmp_path: Path) -> None:
    from wsjtx_autopilot.config import SettingsStore

    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(logging_level="debug"))

    assert store.load().logging_level == "debug"
