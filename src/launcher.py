"""Item 4: Open by Voice (100% local, no Gemini, no approval, no screenshots).

Safety:
- Never runs spoken text as a shell command (no shell=True, no arbitrary exec).
- Only opens allowlisted apps, folders, known sites, or user-saved websites.json.
- "Open my WhatsApp" only opens WhatsApp and never asks for a message.
"""

from difflib import get_close_matches
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Callable, Dict, List, Optional, Tuple
import webbrowser

from src.config import BASE_DIR, DATA_DIR

WEBSITES_PATH = DATA_DIR / "websites.json"

# Known websites: social media, job sites, daily tools
KNOWN_SITES: Dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "naukri": "https://www.naukri.com",
    "indeed": "https://in.indeed.com",
    "internshala": "https://internshala.com",
    "glassdoor": "https://www.glassdoor.co.in",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "chatgpt": "https://chatgpt.com",
}

# Known Windows apps (opened safely without shell=True)
KNOWN_APPS: Dict[str, str] = {
    "whatsapp": "whatsapp:",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "explorer": "explorer",
    "file explorer": "explorer",
    "paint": "mspaint",
    "vscode": "code",
    "vs code": "code",
    "code": "code",
    "spotify": "spotify:",
    "settings": "ms-settings:",
}

# Known user folders
KNOWN_FOLDERS: Dict[str, Path] = {
    "downloads": Path.home() / "Downloads",
    "download": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "desktop": Path.home() / "Desktop",
    "pictures": Path.home() / "Pictures",
    "project": BASE_DIR,
    "zivi": BASE_DIR,
    "skydive": BASE_DIR,
}

# Filler words to strip when parsing "open ..." commands
_FILLER_WORDS = {
    "please",
    "zara",
    "jara",
    "bhai",
    "yaar",
    "ji",
    "my",
    "meri",
    "mera",
    "mere",
    "the",
    "a",
    "an",
    "app",
    "website",
    "site",
    "folder",
    "page",
    "karo",
    "kr",
    "kro",
    "kar",
    "do",
    "de",
    "kholo",
    "khol",
    "kholna",
    "open",
    "launch",
    "start",
    "chala",
    "chalao",
    "खोलो",
    "खोल",
    "मेरा",
    "मेरी",
    "ਜ਼ਰਾ",
    "ਖੋਲ੍ਹੋ",
    "ਖੋਲ੍ਹ",
}

_OPEN_VERBS = re.compile(
    r"\b(open|launch|start|kholo|khol|chalao|खोलो|खोल|ਖੋਲ੍ਹੋ|ਖੋਲ੍ਹ)\b",
    re.IGNORECASE,
)

# If the command is actually asking to send/message someone, don't treat it as a pure open
_MESSAGE_VERBS = re.compile(
    r"\b(send|message|msg|bhejo|bhej|likho|bol|call|reply|email|mail)\b",
    re.IGNORECASE,
)


class LaunchError(Exception):
    """Raised when a requested open target cannot be found."""


def load_saved_websites(path: Path = WEBSITES_PATH) -> Dict[str, str]:
    """Load user-saved websites from data/websites.json."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k).strip().lower(): str(v).strip() for k, v in data.items()}
    except Exception:
        pass
    return {}


def is_open_command(command: str) -> bool:
    """Return True if the command is purely an open/launch request (not send/message)."""
    clean = command.strip()
    if not clean:
        return False
    if _MESSAGE_VERBS.search(clean):
        return False
    return bool(_OPEN_VERBS.search(clean))


def extract_open_targets(command: str) -> List[str]:
    """Split 'open my WhatsApp and Chrome please' into ['whatsapp', 'chrome']."""
    # Split on 'and', 'aur', 'te', commas
    parts = re.split(r"\b(?:and|aur|te|और|ते)\b|,", command, flags=re.IGNORECASE)
    targets: List[str] = []
    for part in parts:
        words = [w.strip(".,!?\"'") for w in part.split()]
        kept = [w.lower() for w in words if w.lower() not in _FILLER_WORDS and w.strip(".,!?\"'")]
        if kept:
            targets.append(" ".join(kept))
    return targets


def _default_open_url(url: str) -> None:
    webbrowser.open(url)


_COMMON_WIN_PATHS: Dict[str, List[Path]] = {
    "chrome": [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ],
    "code": [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
    ],
}


def _default_open_app(target: str) -> None:
    if target.endswith(":"):
        os.startfile(target)  # Windows URI protocol (e.g. whatsapp:, spotify:)
        return
    exe = shutil.which(target)
    if exe:
        subprocess.Popen([exe], shell=False)
        return
    for candidate in _COMMON_WIN_PATHS.get(target, []):
        if candidate.exists():
            subprocess.Popen([str(candidate)], shell=False)
            return
    try:
        os.startfile(target)
    except OSError as exc:
        raise LaunchError(f"Could not open '{target}'. Please check if it is installed.") from exc


def _default_open_folder(folder: Path) -> None:
    os.startfile(str(folder))


def open_targets_locally(
    command: str,
    websites_path: Path = WEBSITES_PATH,
    open_url_fn: Callable[[str], None] = _default_open_url,
    open_app_fn: Callable[[str], None] = _default_open_app,
    open_folder_fn: Callable[[Path], None] = _default_open_folder,
) -> Tuple[List[str], List[str]]:
    """Open requested apps/folders/sites locally without Gemini or approval.

    Returns (opened_labels, not_found_labels).
    """
    targets = extract_open_targets(command)
    saved_sites = load_saved_websites(websites_path)

    opened: List[str] = []
    not_found: List[str] = []

    for raw_target in targets:
        target = raw_target
        all_keys = (
            set(KNOWN_APPS.keys())
            | set(KNOWN_FOLDERS.keys())
            | set(saved_sites.keys())
            | set(KNOWN_SITES.keys())
        )
        if target not in all_keys:
            close = get_close_matches(target, sorted(all_keys), n=1, cutoff=0.78)
            if close:
                target = close[0]

        if target in KNOWN_APPS:
            open_app_fn(KNOWN_APPS[target])
            opened.append(target)
        elif target in KNOWN_FOLDERS:
            folder = KNOWN_FOLDERS[target]
            if folder.exists():
                open_folder_fn(folder)
                opened.append(target)
            else:
                not_found.append(target)
        elif target in saved_sites:
            open_url_fn(saved_sites[target])
            opened.append(target)
        elif target in KNOWN_SITES:
            open_url_fn(KNOWN_SITES[target])
            opened.append(target)
        else:
            not_found.append(target)

    return opened, not_found
