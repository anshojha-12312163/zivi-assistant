"""Configuration, %APPDATA%\\Zivi storage, Windows Credential Manager (keyring), and safety constants."""

import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Dict, Optional
from dotenv import load_dotenv

try:
    import keyring
except Exception:  # pragma: no cover
    keyring = None  # type: ignore[assignment]

# Project / bundle root directory (read-only app resources)
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BASE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

# User-writable data directory: %APPDATA%\Zivi
USER_DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "Zivi"
DATA_DIR = USER_DATA_DIR / "data"
DRAFTS_DIR = DATA_DIR / "drafts"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
LOGS_DIR = USER_DATA_DIR / "logs"
JOBS_CSV_PATH = DATA_DIR / "jobs.csv"
SETTINGS_PATH = DATA_DIR / "settings.json"

# Windows Credential Manager identifiers
KEYRING_SERVICE = "ZiviAssistant"
KEYRING_GEMINI_USER = "GEMINI_API_KEY"

# Load .env ONLY in local dev mode (never bundled in packaged builds)
if not getattr(sys, "frozen", False):
    load_dotenv(BASE_DIR / ".env")

# Safety limits & model config
GEMINI_MODEL = "gemini-2.5-flash"
MAX_SCREEN_STEPS = 15
MAX_AGENT_STEPS = 15
DEFAULT_VOICE_SECONDS = 5
VOICE_SAMPLE_RATE = 16000


def get_gemini_api_key(keyring_mod: Optional[Any] = None) -> str:
    """Return Gemini API key from env (dev/test) or Windows Credential Manager (keyring)."""
    env_val = os.getenv("GEMINI_API_KEY", "").strip()
    if env_val and env_val != "your_gemini_api_key_here":
        return env_val

    # Avoid reading developer's Windows Credential Manager during unit tests unless explicitly injected
    if keyring_mod is None and "PYTEST_CURRENT_TEST" in os.environ:
        return ""

    kr = keyring_mod or keyring
    if kr is not None:
        try:
            stored = kr.get_password(KEYRING_SERVICE, KEYRING_GEMINI_USER)
            if stored and stored.strip():
                return stored.strip()
        except Exception:
            pass
    return ""


def save_gemini_api_key(api_key: str, keyring_mod: Optional[Any] = None) -> None:
    """Save the user's Gemini API key securely in Windows Credential Manager."""
    clean = api_key.strip()
    if not clean or clean == "your_gemini_api_key_here":
        raise ValueError("Please enter a valid Gemini API key.")

    kr = keyring_mod or keyring
    if kr is None:
        raise RuntimeError("Windows Credential Manager (keyring) is unavailable.")
    kr.set_password(KEYRING_SERVICE, KEYRING_GEMINI_USER, clean)


def delete_gemini_api_key(keyring_mod: Optional[Any] = None) -> None:
    """Remove stored Gemini API key from Windows Credential Manager."""
    kr = keyring_mod or keyring
    if kr is None:
        return
    try:
        kr.delete_password(KEYRING_SERVICE, KEYRING_GEMINI_USER)
    except Exception:
        pass


def has_gemini_api_key(keyring_mod: Optional[Any] = None) -> bool:
    """Return True if a valid Gemini API key is configured."""
    return bool(get_gemini_api_key(keyring_mod=keyring_mod))


def get_env(key: str, default: str = "") -> str:
    """Safely read a setting (uses Windows Credential Manager for GEMINI_API_KEY)."""
    if key == "GEMINI_API_KEY":
        val = get_gemini_api_key()
        return val if val else default
    return os.getenv(key, default).strip()


def ensure_local_dirs() -> None:
    """Create %APPDATA%\\Zivi data, drafts, screenshots, and log folders."""
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)


def load_user_settings(path: Path = SETTINGS_PATH) -> Dict[str, Any]:
    """Load persisted UI settings from %APPDATA%\\Zivi\\data\\settings.json."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_user_settings(settings: Dict[str, Any], path: Path = SETTINGS_PATH) -> None:
    """Save UI settings to %APPDATA%\\Zivi\\data\\settings.json."""
    ensure_local_dirs()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def sanitize_error(message: str) -> str:
    """Redact API keys or passwords from error messages before logging."""
    cleaned = str(message)
    for key_name in ("GEMINI_API_KEY", "GMAIL_APP_PASSWORD"):
        secret = get_env(key_name)
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"AIza[0-9A-Za-z_-]{10,}", "[REDACTED_KEY]", cleaned)
    return cleaned
