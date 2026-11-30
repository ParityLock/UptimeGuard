"""Build standalone UptimeGuard.exe using PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from uptimeguard.icons import render_tray_icon


def main() -> int:
    root = Path(__file__).resolve().parent
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    ico_path = assets / "uptimeguard.ico"

    # Generate crisp multi-size .ico from our supersampled halo icon
    base_img = render_tray_icon("OK", style="halo", offset_y=0)
    base_img.save(ico_path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32)])

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name", "UptimeGuard",
        "--icon", str(ico_path),
        "--exclude-module", "numpy",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "cv2",
        "--exclude-module", "torch",
        "--exclude-module", "pytest",
        "--hidden-import", "pystray._win32",
        "--hidden-import", "win32timezone",
        "--hidden-import", "win32evtlog",
        "--hidden-import", "win32com.client",
        "--hidden-import", "pythoncom",
        str(root / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=root)
    if res.returncode == 0:
        exe = root / "dist" / "UptimeGuard.exe"
        size_mb = exe.stat().st_size / (1024 * 1024)
        print(f"\nBuild successful: {exe} ({size_mb:.1f} MB)")
    return res.returncode


if __name__ == "__main__":
    raise SystemExit(main())
