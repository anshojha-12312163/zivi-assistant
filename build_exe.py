"""Build Zivi in PyInstaller folder mode (dist/Zivi/Zivi.exe).

Never bundles .env, personal contacts.json, resume PDFs, or logs.
"""

from pathlib import Path
import shutil
import subprocess
import sys


def build() -> int:
    root = Path(__file__).resolve().parent
    dist_dir = root / "dist" / "Zivi"
    if dist_dir.exists():
        shutil.rmtree(dist_dir)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "Zivi",
        "--collect-all",
        "customtkinter",
        "--hidden-import",
        "pywinauto",
        "--hidden-import",
        "comtypes",
        "--hidden-import",
        "keyring.backends.Windows",
        "--add-data",
        f"{root / 'data' / 'contacts.example.json'};data",
        "--add-data",
        f"{root / 'data' / 'websites.example.json'};data",
        str(root / "src" / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=str(root))


if __name__ == "__main__":
    raise SystemExit(build())
