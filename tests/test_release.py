import importlib.util
import json
from hashlib import sha256
from pathlib import Path

import pytest

from wsjtx_autopilot import __version__
from wsjtx_autopilot.updates import (
    CHECKSUMS_NAME,
    INSTALLER_NAME,
    GitHubUpdateClient,
    ReleaseAsset,
    UpdateRelease,
    _checksum_for,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("ft8_release_tools", REPO_ROOT / "tools" / "release.py")
assert _SPEC is not None and _SPEC.loader is not None
release_tools = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(release_tools)


def test_single_version_source_is_consistent() -> None:
    assert release_tools.read_version(REPO_ROOT) == __version__
    assert release_tools.check_version_sources(REPO_ROOT) == __version__


def test_release_script_validates_the_final_artifact() -> None:
    script = (REPO_ROOT / "packaging" / "release.ps1").read_text(encoding="utf-8")

    assert "tools\\release.py' check-artifact --dist $distDir" in script


def test_checksums_are_generated_and_verified_with_the_updater_parser(tmp_path: Path) -> None:
    installer = tmp_path / release_tools.INSTALLER_NAME
    installer.write_bytes(b"installer payload")
    expected = sha256(installer.read_bytes()).hexdigest()

    target = release_tools.write_checksums(tmp_path)

    legacy = release_tools.LEGACY_INSTALLER_NAME
    assert target.read_text(encoding="utf-8") == f"{expected} *{installer.name}\n{expected} *{legacy}\n"
    assert (tmp_path / "compat" / legacy).read_bytes() == installer.read_bytes()
    assert _checksum_for(target.read_text(encoding="utf-8"), legacy) == expected
    assert _checksum_for(target.read_text(encoding="utf-8"), installer.name) == expected
    assert release_tools.verify_checksums(tmp_path) == expected


def test_corrupted_checksum_is_rejected(tmp_path: Path) -> None:
    installer = tmp_path / release_tools.INSTALLER_NAME
    installer.write_bytes(b"installer payload")
    release_tools.write_checksums(tmp_path)
    (tmp_path / release_tools.CHECKSUMS_NAME).write_text(
        f"{'0' * 64} *{installer.name}\n", encoding="utf-8"
    )

    with pytest.raises(release_tools.ReleaseError, match="SHA-256 mismatch"):
        release_tools.verify_checksums(tmp_path)


def test_missing_checksum_entry_is_rejected(tmp_path: Path) -> None:
    installer = tmp_path / release_tools.INSTALLER_NAME
    installer.write_bytes(b"installer payload")
    (tmp_path / release_tools.CHECKSUMS_NAME).write_text(
        f"{'a' * 64} *other.exe\n", encoding="utf-8"
    )

    with pytest.raises(release_tools.ReleaseError, match="no valid entry"):
        release_tools.verify_checksums(tmp_path)


def test_missing_installer_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(release_tools.ReleaseError, match="Installer not found"):
        release_tools.write_checksums(tmp_path)


def _artifact_tree(tmp_path: Path, version: str = __version__, build_info_dir: Path = Path(".")) -> Path:
    bundle = tmp_path / release_tools.BUNDLE_NAME
    build_info_folder = bundle / build_info_dir
    build_info_folder.mkdir(parents=True)
    (bundle / release_tools.APP_EXE_NAME).write_bytes(b"exe payload")
    (build_info_folder / release_tools.BUILD_INFO_NAME).write_text(
        json.dumps(
            {
                "app_version": f"v{version}",
                "git_commit": "0123456789abcdef",
                "build_time": "2026-11-22T20:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / release_tools.INSTALLER_NAME).write_bytes(b"installer payload")
    release_tools.write_checksums(tmp_path)
    return bundle


@pytest.mark.parametrize("build_info_dir", [Path("."), Path("_internal")])
def test_built_artifact_carries_the_source_version_and_a_valid_checksum(
    tmp_path: Path, build_info_dir: Path
) -> None:
    _artifact_tree(tmp_path, build_info_dir=build_info_dir)

    details = release_tools.check_artifact(tmp_path)

    assert details["version"] == __version__
    assert details["git_commit"] == "0123456789abcdef"
    assert details["sha256"] == sha256(b"installer payload").hexdigest()


def test_artifact_with_a_foreign_version_is_rejected(tmp_path: Path) -> None:
    bundle = _artifact_tree(tmp_path, version="9.9.9")
    assert bundle.is_dir()

    with pytest.raises(release_tools.ReleaseError, match="differs from source version"):
        release_tools.check_artifact(tmp_path)


def test_artifact_without_build_info_is_rejected(tmp_path: Path) -> None:
    bundle = _artifact_tree(tmp_path)
    (bundle / release_tools.BUILD_INFO_NAME).unlink()

    with pytest.raises(release_tools.ReleaseError, match="Build info not found"):
        release_tools.check_artifact(tmp_path)


def test_release_checksums_are_accepted_by_the_updater(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"installer payload"
    installer = tmp_path / INSTALLER_NAME
    installer.write_bytes(payload)
    checksums = release_tools.write_checksums(tmp_path).read_text(encoding="utf-8")
    client = GitHubUpdateClient(timeout_seconds=1.0)
    monkeypatch.setattr(client, "_text", lambda url: checksums)
    monkeypatch.setattr(client, "_download", lambda url, target: target.write_bytes(payload))
    release = UpdateRelease(
        version=__version__,
        release_url="https://example.invalid/release",
        notes="",
        installer=ReleaseAsset(INSTALLER_NAME, "https://example.invalid/setup.exe"),
        checksums=ReleaseAsset(CHECKSUMS_NAME, "https://example.invalid/checksums.txt"),
    )

    staged = client.download_verified_installer(release, tmp_path / "staging")

    assert staged.read_bytes() == payload
    assert sha256(staged.read_bytes()).hexdigest() == _checksum_for(checksums, INSTALLER_NAME)


def test_integrated_release_requires_ap1_notice(tmp_path):
    bundle = _artifact_tree(tmp_path, build_info_dir=Path("_internal"))
    (bundle / "_internal/wsjtx-ap1").mkdir()
    with pytest.raises(release_tools.ReleaseError, match="AP1-SOURCE"):
        release_tools.check_artifact(tmp_path)


def test_compatibility_copy_must_match_the_new_installer(tmp_path):
    _artifact_tree(tmp_path)
    legacy = tmp_path / "compat" / release_tools.LEGACY_INSTALLER_NAME
    legacy.write_bytes(b"outdated installer")
    with pytest.raises(release_tools.ReleaseError, match="Compatibility installer"):
        release_tools.check_artifact(tmp_path)


def test_installer_brand_and_upgrade_identity():
    script = (REPO_ROOT / "packaging" / "FT8-AutoPilot.iss").read_text(encoding="utf-8")
    assert "AppId={{F8C1E36B-D6B9-40A2-A9D0-76B0C2AB89B8}" in script
    assert "AppName=FT8 AutoPilot" in script
    assert "UsePreviousAppDir=yes" in script
    assert f"OutputBaseFilename={Path(INSTALLER_NAME).stem}" in script
    assert "FT8-AutoPilot.exe" in script
    assert release_tools.INSTALLER_NAME == INSTALLER_NAME == "FT8-AutoPilot-Setup.exe"


def test_inventory_rejects_unknown_ap1_binary_and_missing_notice(tmp_path):
    import shutil

    runtime = tmp_path / "engine"
    runtime.mkdir()
    folder = tmp_path / "licenses"
    shutil.copytree(REPO_ROOT / "docs/licenses", folder)
    inventory = REPO_ROOT / "docs/AP1-INVENTORY.json"
    entries = json.loads(inventory.read_text(encoding="utf-8"))
    assert sum(len(row["files"]) for row in entries.values()) == 88
    assert sum("pkgbuild_sha256" in row for row in entries.values()) == 30
    (runtime / "added.dll").write_bytes(b"unexpected")
    with pytest.raises(release_tools.ReleaseError, match="added.dll"):
        release_tools.check_ap1_inventory(runtime, folder, inventory)
    (folder / "Boost.txt").write_bytes(b"")
    with pytest.raises(release_tools.ReleaseError, match="Boost.txt"):
        release_tools.check_ap1_inventory(runtime, folder, inventory)
