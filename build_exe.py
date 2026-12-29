"""Build a standalone Windows executable (dist/Zivi.exe) using PyInstaller."""

from pathlib import Path
import subprocess
import sys


def build() -> int:
    root = Path(__file__).resolve().parent
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "Zivi",
        "--collect-all",
        "customtkinter",
        "--hidden-import",
        "pywinauto",
        "--hidden-import",
        "comtypes",
        str(root / "src" / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=str(root))


if __name__ == "__main__":
    raise SystemExit(build())
