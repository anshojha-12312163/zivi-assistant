"""Configuration and safety constants for Zivi Voice Assistant."""

import os
from pathlib import Path
import re
from dotenv import load_dotenv

# Project root directory (c:\Users\ansho\skydive)
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DRAFTS_DIR = DATA_DIR / "drafts"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
LOGS_DIR = BASE_DIR / "logs"
JOBS_CSV_PATH = DATA_DIR / "jobs.csv"

# Load environment variables from .env if it exists
load_dotenv(BASE_DIR / ".env")

# Safety limits & model config
GEMINI_MODEL = "gemini-2.5-flash"
MAX_SCREEN_STEPS = 15
MAX_AGENT_STEPS = 15
DEFAULT_VOICE_SECONDS = 5
VOICE_SAMPLE_RATE = 16000


def get_env(key: str, default: str = "") -> str:
    """Safely read an environment variable."""
    return os.getenv(key, default).strip()


def ensure_local_dirs() -> None:
    """Create local data, drafts, screenshots, and log folders if they do not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)


def sanitize_error(message: str) -> str:
    """Redact API keys or passwords from error messages before logging."""
    cleaned = str(message)
    for key_name in ("GEMINI_API_KEY", "GMAIL_APP_PASSWORD"):
        secret = get_env(key_name)
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"AIza[0-9A-Za-z_-]{10,}", "[REDACTED_KEY]", cleaned)
    return cleaned
