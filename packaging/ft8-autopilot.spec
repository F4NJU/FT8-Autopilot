# Build from the repository root with: pyinstaller packaging/ft8-autopilot.spec
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

PROJECT_ROOT = Path(SPECPATH).parent
try:
    GIT_COMMIT = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        cwd=PROJECT_ROOT,
        text=True,
        stderr=subprocess.DEVNULL,
    ).strip()
except (OSError, subprocess.CalledProcessError):
    GIT_COMMIT = "unknown"
BUILD_INFO_PATH = Path(tempfile.gettempdir()) / "ft8-autopilot-build-info.json"
version_source = (PROJECT_ROOT / "src" / "wsjtx_autopilot" / "__init__.py").read_text(
    encoding="utf-8"
)
version_match = re.search(r'^__version__\s*=\s*"([^"]+)"', version_source, re.MULTILINE)
if version_match is None:
    raise SystemExit("Unable to determine AutoPilot version from __init__.py")
APP_VERSION = f"v{version_match.group(1)}"
# A branch build must not advertise its ref name (``main``) as the application
# version.  Only an explicit override or a real version tag may do that.
REF_NAME = os.environ.get("GITHUB_REF_NAME", "").strip()
TAG_VERSION = REF_NAME.lstrip("vV") if re.fullmatch(r"[vV]\d+\.\d+\.\d+", REF_NAME) else ""
BUILD_INFO_PATH.write_text(
    json.dumps(
        {
            "app_version": os.environ.get("FT8_AUTOPILOT_VERSION") or TAG_VERSION or APP_VERSION,
            "git_commit": os.environ.get("FT8_AUTOPILOT_GIT_COMMIT")
            or os.environ.get("GITHUB_SHA")
            or GIT_COMMIT,
            "build_time": datetime.now(timezone.utc).isoformat(),
        }
    ),
    encoding="utf-8",
)


def bundled_ap1_data() -> list[tuple[str, str]]:
    """Collect a complete AP1 runtime when the integrated release is built."""

    raw_runtime = os.environ.get("WSJTX_AP1_RUNTIME_DIR", "").strip()
    required = os.environ.get("FT8_REQUIRE_AP1_BUNDLE", "").strip() == "1"
    if not raw_runtime:
        if required:
            raise SystemExit("FT8_REQUIRE_AP1_BUNDLE=1 requires WSJTX_AP1_RUNTIME_DIR")
        return []
    runtime = Path(raw_runtime).expanduser().resolve()
    executable = runtime / "bin" / "wsjtx.exe"
    if not executable.is_file():
        raise SystemExit(f"Invalid AP1 runtime: missing {executable}")
    source_url = os.environ.get("WSJTX_AP1_SOURCE_URL", "").strip()
    if required and not source_url:
        raise SystemExit("FT8_REQUIRE_AP1_BUNDLE=1 requires WSJTX_AP1_SOURCE_URL")
    notice = PROJECT_ROOT / "docs" / "AP1-SOURCE.txt"
    if source_url and f"Corresponding source: {source_url}" not in notice.read_text(encoding="utf-8").splitlines():
        raise SystemExit("AP1 source URL does not match the reviewed docs/AP1-SOURCE.txt")
    if required:
        for name in ("COPYING", "AUTHORS"):
            if not (runtime / "share" / "doc" / "wsjtx" / name).is_file():
                raise SystemExit(f"AP1 distribution lacks {name}")
    files = [
        (str(path), str(Path("wsjtx-ap1") / path.relative_to(runtime).parent))
        for path in runtime.rglob("*")
        if path.is_file()
    ]
    files.append((str(notice), "wsjtx-ap1"))
    return files


DATA_FILES = [
    (str(BUILD_INFO_PATH), "."),
    (str(PROJECT_ROOT / "CHANGELOG.md"), "."),
    (str(PROJECT_ROOT / "CHANGELOG.en.md"), "."),
    (str(PROJECT_ROOT / "LICENSE"), "licenses"),
    (str(PROJECT_ROOT / "docs" / "THIRD_PARTY.md"), "licenses"),
    (str(PROJECT_ROOT / "docs" / "AP1-INVENTORY.json"), "licenses"),
    (str(PROJECT_ROOT / "docs" / "AP1-CQ1.json"), "licenses"),
    (str(PROJECT_ROOT / "docs" / "AP1-CQ1.md"), "licenses"),
    (str(PROJECT_ROOT / "docs" / "licenses" / "*.txt"), "licenses"),
    (
        str(PROJECT_ROOT / "src" / "wsjtx_autopilot" / "gui" / "assets" / "naturalearth-110m-countries.geojson"),
        "wsjtx_autopilot/gui/assets",
    ),
    *bundled_ap1_data(),
]

a = Analysis(
    [str(PROJECT_ROOT / "packaging" / "gui_entry.py")],
    pathex=[str(PROJECT_ROOT / "src")],
    binaries=[],
    datas=DATA_FILES,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# Qt's Windows build imports the unsuffixed ICU API provided by Windows.
# A foreign ICU build found on PATH (for example Poppler's versioned ICU)
# exports different symbols and makes QtWidgets fail with "procedure not found".
a.binaries = [
    binary for binary in a.binaries
    if Path(binary[0]).name.lower() not in {"icuuc.dll", "icudt78.dll"}
]
pyz = PYZ(a.pure)

from PyInstaller.utils.win32 import versioninfo as vi

version_text = version_match.group(1)
file_version = (*map(int, version_text.split(".")), 0)
windows_info = vi.VSVersionInfo(
    vi.FixedFileInfo(filevers=file_version, prodvers=file_version),
    [
        vi.StringFileInfo([vi.StringTable("040904B0", [
            vi.StringStruct("CompanyName", "F4NJU"),
            vi.StringStruct("FileDescription", "FT8 AutoPilot"),
            vi.StringStruct("FileVersion", version_text),
            vi.StringStruct("OriginalFilename", "FT8-AutoPilot.exe"),
            vi.StringStruct("ProductName", "FT8 AutoPilot"),
            vi.StringStruct("ProductVersion", version_text),
        ])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])]),
    ],
)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    version=windows_info,
    name="FT8-AutoPilot",
    icon=str(PROJECT_ROOT / "packaging" / "autopilot.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

collect = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="FT8-AutoPilot",
)

