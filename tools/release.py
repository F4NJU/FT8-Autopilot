"""Release helpers with one version source and one checksum format.

The published checksum file must stay byte-compatible with the updater in
``wsjtx_autopilot.updates``.  This module is used by the release script and by
CI; it never performs network I/O or launches an installer.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER_NAME = "FT8-AutoPilot-Setup.exe"
LEGACY_INSTALLER_NAME = "WSJTX-AutoPilot-Setup.exe"
CHECKSUMS_NAME = "SHA256SUMS.txt"
BUNDLE_NAME = "FT8-AutoPilot"
APP_EXE_NAME = "FT8-AutoPilot.exe"
BUILD_INFO_NAME = "ft8-autopilot-build-info.json"
# PyInstaller 6 moved bundled data into ``_internal`` for one-folder builds;
# older releases placed it at the bundle root.  Both layouts are valid inputs.
BUILD_INFO_DIRS = (Path("_internal"), Path("."))
_VERSION_ASSIGNMENT = re.compile(r'^__version__\s*=\s*"(\d+\.\d+\.\d+)"', re.MULTILINE)


class ReleaseError(RuntimeError):
    """A release input is missing or inconsistent."""


def version_file(root: Path = ROOT) -> Path:
    return root / "src" / "wsjtx_autopilot" / "__init__.py"


def read_version(root: Path = ROOT) -> str:
    source = version_file(root).read_text(encoding="utf-8")
    match = _VERSION_ASSIGNMENT.search(source)
    if match is None:
        raise ReleaseError(f"Cannot read __version__ from {version_file(root)}")
    return match.group(1)


def sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(128 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render_checksums(installer_path: Path) -> str:
    """Render the exact ``SHA256SUMS.txt`` line expected by the updater."""

    return f"{sha256_file(installer_path)} *{installer_path.name}\n"


def write_checksums(
    dist_dir: Path,
    installer_name: str = INSTALLER_NAME,
) -> Path:
    installer = dist_dir / installer_name
    if not installer.is_file():
        raise ReleaseError(f"Installer not found: {installer}")
    target = dist_dir / CHECKSUMS_NAME
    contents = render_checksums(installer)
    if installer_name == INSTALLER_NAME:
        # Clients through 1.0.18 only recognize the original GitHub asset name.
        legacy = dist_dir / "compat" / LEGACY_INSTALLER_NAME
        legacy.parent.mkdir(exist_ok=True)
        shutil.copyfile(installer, legacy)
        contents += contents.replace(INSTALLER_NAME, LEGACY_INSTALLER_NAME)
    target.write_text(contents, encoding="utf-8", newline="\n")
    return target


def verify_checksums(
    dist_dir: Path,
    installer_name: str = INSTALLER_NAME,
) -> str:
    """Verify a generated checksum file with the updater's own parser."""

    checksums = dist_dir / CHECKSUMS_NAME
    installer = dist_dir / installer_name
    if not checksums.is_file():
        raise ReleaseError(f"Checksum file not found: {checksums}")
    if not installer.is_file():
        raise ReleaseError(f"Installer not found: {installer}")
    sys.path.insert(0, str(ROOT / "src"))
    from wsjtx_autopilot.updates import _checksum_for  # noqa: PLC0415

    expected = _checksum_for(checksums.read_text(encoding="utf-8"), installer_name)
    if expected is None:
        raise ReleaseError(f"{CHECKSUMS_NAME} has no valid entry for {installer_name}")
    actual = sha256_file(installer)
    if actual.casefold() != expected.casefold():
        raise ReleaseError(f"SHA-256 mismatch for {installer_name}")
    if installer_name == INSTALLER_NAME:
        legacy = dist_dir / "compat" / LEGACY_INSTALLER_NAME
        if not legacy.is_file() or sha256_file(legacy) != actual:
            raise ReleaseError("Compatibility installer is missing or differs from FT8 AutoPilot")
        if _checksum_for(checksums.read_text(encoding="utf-8"), LEGACY_INSTALLER_NAME) != actual:
            raise ReleaseError("Invalid compatibility checksum")
    return actual


def check_ap1_inventory(runtime: Path, licenses: Path, inventory: Path) -> None:
    """Reject an unreviewed library, missing notice or changed AP1 executable."""
    reference = ROOT / "docs" / "AP1-INVENTORY.json"
    if not inventory.is_file() or inventory.read_bytes() != reference.read_bytes():
        raise ReleaseError("Missing or altered AP1-INVENTORY.json")
    groups = json.loads(reference.read_text(encoding="utf-8"))
    reviewed = {}
    for entry in groups.values():
        for name in entry["notices"]:
            notice = licenses / name
            original = ROOT / "docs" / "licenses" / name
            if not notice.is_file() or not notice.stat().st_size or notice.read_bytes() != original.read_bytes():
                raise ReleaseError(f"Missing or changed AP1 notice: {name}")
        reviewed.update(entry["files"])
    if (runtime / "bin/libhamlib-4.dll").exists() or (runtime / "AP1-CQ1-source.zip").exists():
        for name in ("AP1-CQ1.json", "AP1-CQ1.md"):
            original = ROOT / "docs" / name
            if not (licenses / name).is_file() or (licenses / name).read_bytes() != original.read_bytes():
                raise ReleaseError(f"Missing or changed CQ1 notice: {name}")
        cq = json.loads((licenses / "AP1-CQ1.json").read_text(encoding="utf-8"))["files"]
        archive = runtime / "AP1-CQ1-source.zip"
        if not archive.is_file() or sha256_file(archive) != cq.pop(archive.name):
            raise ReleaseError("Missing or altered AP1-CQ1 source archive")
        reviewed.update(cq)
    found = {p.relative_to(runtime).as_posix(): sha256_file(p)
             for p in runtime.rglob("*") if p.is_file() and p.suffix.lower() in {".dll", ".exe"}}
    if found != reviewed:
        changed = sorted(k for k in reviewed.keys() | found.keys() if reviewed.get(k) != found.get(k))
        raise ReleaseError("Review AP1 binary inventory: " + ", ".join(changed[:5]))


def check_artifact(dist_dir: Path, installer_name: str = INSTALLER_NAME) -> dict[str, str]:
    """Validate that a built bundle carries the source version and a real checksum."""

    bundle = dist_dir / BUNDLE_NAME
    executable = bundle / APP_EXE_NAME
    checksums_path = dist_dir / CHECKSUMS_NAME
    if not executable.is_file():
        raise ReleaseError(f"Built executable not found: {executable}")
    build_info_path = next(
        (bundle / folder / BUILD_INFO_NAME for folder in BUILD_INFO_DIRS if (bundle / folder / BUILD_INFO_NAME).is_file()),
        None,
    )
    if build_info_path is None:
        searched = ", ".join(str(bundle / folder / BUILD_INFO_NAME) for folder in BUILD_INFO_DIRS)
        raise ReleaseError(f"Build info not found; searched {searched}")
    if not checksums_path.is_file():
        raise ReleaseError(f"Checksum file not found: {checksums_path}")
    internal = build_info_path.parent
    if (internal / "wsjtx-ap1").is_dir():
        for item in ("wsjtx-ap1/AP1-SOURCE.txt", "wsjtx-ap1/share/doc/wsjtx/COPYING",
                     "wsjtx-ap1/share/doc/wsjtx/AUTHORS", "licenses/LICENSE", "licenses/THIRD_PARTY.md",
                     "licenses/LGPL-3.0.txt", "licenses/LGPL-2.1.txt", "licenses/GPL-2.0.txt"):
            notice = internal / item
            if not notice.is_file() or not notice.stat().st_size:
                raise ReleaseError(f"Missing distribution notice: {item}")
        check_ap1_inventory(internal / "wsjtx-ap1", internal / "licenses", internal / "licenses/AP1-INVENTORY.json")

    try:
        info = json.loads(build_info_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"Invalid build info: {exc}") from exc
    if not isinstance(info, dict):
        raise ReleaseError("Build info must be a JSON object")

    version = str(info.get("app_version", "")).strip().lstrip("vV")
    expected = read_version()
    if version != expected:
        raise ReleaseError(f"Artifact version {version!r} differs from source version {expected!r}")
    git_commit = str(info.get("git_commit", "")).strip()
    if not git_commit:
        raise ReleaseError("Artifact has no git commit")
    build_time = str(info.get("build_time", "")).strip()
    try:
        datetime.fromisoformat(build_time)
    except ValueError as exc:
        raise ReleaseError(f"Artifact has an invalid build time: {build_time!r}") from exc

    contents = checksums_path.read_text(encoding="utf-8")
    digest = verify_checksums(dist_dir, installer_name)
    names = [installer_name]
    if installer_name == INSTALLER_NAME:
        names.append(LEGACY_INSTALLER_NAME)
    if contents.splitlines() != [f"{digest} *{name}" for name in names]:
        raise ReleaseError(f"Unexpected entries in {CHECKSUMS_NAME}")
    return {"version": version, "git_commit": git_commit, "sha256": digest}


def check_version_sources(root: Path = ROOT) -> str:
    """Fail when a second hard-coded version reappears in build inputs."""

    version = read_version(root)
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    if 'dynamic = ["version"]' not in pyproject:
        raise ReleaseError("pyproject.toml must declare version as dynamic")
    if re.search(r"^version\s*=\s*[\"']", pyproject, re.MULTILINE):
        raise ReleaseError("pyproject.toml still contains a static version")
    if 'version = {attr = "wsjtx_autopilot.__version__"}' not in pyproject:
        raise ReleaseError("pyproject.toml must derive its version from __init__.py")

    iss = (root / "packaging" / "FT8-AutoPilot.iss").read_text(encoding="utf-8")
    if "AppVersion={#AppVersion}" not in iss:
        raise ReleaseError("Inno Setup script must use the AppVersion define")
    if re.search(r"^AppVersion=\d", iss, re.MULTILINE):
        raise ReleaseError("Inno Setup script still contains a hard-coded version")
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version", help="print the single source version")
    sub.add_parser("check", help="verify that build inputs share one version source")
    artifact = sub.add_parser("check-artifact", help="validate a built bundle and its checksums")
    artifact.add_argument("--dist", type=Path, default=ROOT / "dist")
    artifact.add_argument("--installer", default=INSTALLER_NAME)
    for command in ("checksums", "verify"):
        item = sub.add_parser(command, help=f"{command} the release installer")
        item.add_argument("--dist", type=Path, default=ROOT / "dist")
        item.add_argument("--installer", default=INSTALLER_NAME)
    args = parser.parse_args(argv)

    try:
        if args.command == "version":
            print(read_version())
        elif args.command == "check":
            print(check_version_sources())
        elif args.command == "check-artifact":
            details = check_artifact(args.dist, args.installer)
            print(
                f"version={details['version']} commit={details['git_commit']} sha256={details['sha256']}"
            )
        elif args.command == "checksums":
            print(write_checksums(args.dist, args.installer))
        else:
            print(verify_checksums(args.dist, args.installer))
    except (OSError, ReleaseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
