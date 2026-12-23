"""Run a real Inno upgrade with isolated shortcuts, per-user registration and dummy station data."""
import argparse
import hashlib
import os
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(compiler: str, previous: Path, current: Path, work: Path) -> None:
    import winreg

    identity = str(uuid.uuid4()).upper()
    base = work.resolve() / f"migration-{identity}"
    base.mkdir(parents=True)
    env = dict(os.environ, TEMP=str(base), TMP=str(base), APPDATA=str(base / "Roaming"),
               LOCALAPPDATA=str(base / "Local"), QT_QPA_PLATFORM="offscreen")
    for folder in ("Roaming", "Local", "desktop", "programs"):
        (base / folder).mkdir()
    old = "WSJTX-AutoPilot"
    new = "FT8-AutoPilot"
    app = base / old
    key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{identity}}}_is1"
    files = [base / "Roaming" / old / "settings.json", base / "Roaming" / old / "interface.ini",
             base / "Local" / old / "autopilot.sqlite3", base / "Local" / old / "logbook-queue.sqlite3",
             base / "Local" / "FT8-AutoPilot" / "logs" / "station.log",
             base / "Roaming" / old / "qsl-notes.sqlite3",
             base / "Local" / old / "station-history.sqlite3",
             base / "Local" / "WSJT-X" / "wsjtx_log.adi",
             base / "Local" / "WSJT-X - AP1" / "WSJT-X - AP1.ini"]
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"local_callsign":"TEST","launch_wsjtx_with_autopilot":false}' if path.suffix == ".json"
                        else "isolated migration fixture", encoding="utf-8")

    def snapshot():
        return [hashlib.sha256(p.read_bytes()).digest() for p in files]

    def quiet(exe, *args):
        result = subprocess.run([str(exe), *args], env=env, cwd=base, timeout=240,
                       creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(result.returncode, result.stdout[-700:])

    initial = snapshot()
    original = subprocess.check_output(["git", "show", "5644da7:packaging/WSJTX-AutoPilot.iss"], cwd=ROOT).decode()
    latest = subprocess.check_output(["git", "show", "ed95f0f:packaging/FT8-AutoPilot.iss"], cwd=ROOT).decode()
    silent = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCLOSEAPPLICATIONS"]
    try:
        for index, (script, source, name) in enumerate([(original, previous, old), (latest, current, new)]):
            assert (source / f"{name}.exe").is_file()
            # Simulate the real installer's paths without touching public shortcuts, HKLM or launching a radio.
            script = script.replace("F8C1E36B-D6B9-40A2-A9D0-76B0C2AB89B8", identity)
            script = script.replace("[Setup]", "[Setup]\nPrivilegesRequired=lowest\n")
            script = script.replace("{autopf}", str(base)).replace("{autodesktop}", str(base / "desktop"))
            script = script.replace("{autoprograms}", str(base / "programs"))
            script = script.replace(r"..\LICENSE", str(ROOT / "LICENSE")).replace("lzma2/ultra64", "none")
            script = script.replace("SolidCompression=yes", "SolidCompression=no")
            script = "\n".join(line for line in script.splitlines() if not line.startswith("Filename: ")) + "\n"
            assert "[Run]\nFilename:" not in script and identity in script
            iss = base / f"trial{index}.iss"
            iss.write_text(script, encoding="utf-8-sig")
            quiet(compiler, "/Q", f"/O{base}", f"/DAppSourceDir={source.resolve()}",
                  f"/DAppVersion=1.0.{18 + index}", str(iss))
            quiet(base / f"{name}-Setup.exe", *silent, "/TASKS=desktopicon", f"/LOG={base / str(index)}.log")
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as reg:
                assert Path(winreg.QueryValueEx(reg, "InstallLocation")[0]) == app
            assert (app / f"{name}.exe").is_file() and (app / "_internal/wsjtx-ap1/bin/wsjtx.exe").is_file()
            assert all((base / d / (name.replace("-", " ") + ".lnk")).is_file() for d in ("desktop", "programs"))
            assert initial == snapshot()
            print(name, "installed and checked", flush=True)
        assert not (app / f"{old}.exe").exists()
        assert not any((base / d / "WSJTX AutoPilot.lnk").exists() for d in ("desktop", "programs"))
    finally:
        uninstaller = app / "unins000.exe"
        if uninstaller.is_file() and uninstaller.resolve().is_relative_to(base):
            quiet(uninstaller, *silent)
    assert initial == snapshot()
    print("Upgrade and uninstall preserved all fixtures", base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iscc", required=True)
    parser.add_argument("--previous", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--work", type=Path, default=ROOT / "build")
    opts = parser.parse_args()
    run(opts.iscc, opts.previous, opts.current, opts.work)
