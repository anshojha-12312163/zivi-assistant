"""Feature 3: Safe WhatsApp Desktop helper (2-phase: safe prepare + final approved send).

Rules:
- Safe phase: lookup recipient phone number from data/contacts.json and open chat draft.
- Final phase (ONLY after user Approve): confirm WhatsApp window is active, then press Enter.
- Never guess missing/unknown contacts.
- Mouse-to-corner failsafe (pyautogui.FAILSAFE = True) and stop_event always respected.
"""

import json
from pathlib import Path
import threading
import time
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import quote
import webbrowser

import pyautogui
import pygetwindow as gw

from src.config import DATA_DIR

pyautogui.FAILSAFE = True

CONTACTS_PATH = DATA_DIR / "contacts.json"


class WhatsAppError(Exception):
    """Raised when contact lookup or WhatsApp window verification fails."""


def load_contacts(path: Path = CONTACTS_PATH) -> Dict[str, str]:
    """Load name -> phone mapping from contacts.json."""
    if not path.exists():
        raise WhatsAppError(
            f"Contacts file not found at {path}. Copy data/contacts.example.json to data/contacts.json."
        )
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise WhatsAppError("contacts.json must be a JSON object of {name: phone}.")
        return {str(k): str(v) for k, v in data.items()}
    except json.JSONDecodeError as exc:
        raise WhatsAppError(f"Invalid JSON in contacts.json: {exc}") from exc


def find_contact_number(name: str, contacts: Dict[str, str]) -> str:
    """Exact case-insensitive lookup (never guesses partial matches)."""
    target = name.strip().lower()
    if not target:
        raise WhatsAppError("Recipient name is empty. Please specify who to message.")
    for contact_name, phone in contacts.items():
        if contact_name.strip().lower() == target:
            return phone.strip()
    raise WhatsAppError(
        f"Contact '{name}' not found in contacts.json. I will not guess — please add or clarify the exact name."
    )


def is_whatsapp_window_active(
    get_active_window: Callable[[], Optional[object]] = gw.getActiveWindow,
) -> bool:
    """Return True only if the currently active window title mentions WhatsApp."""
    win = get_active_window()
    if not win:
        return False
    title = (getattr(win, "title", "") or "").lower()
    return "whatsapp" in title


def build_whatsapp_uri(phone: str, message: str) -> str:
    """Build a whatsapp:// deep link for WhatsApp Desktop."""
    clean_phone = phone.replace(" ", "").replace("-", "")
    return f"whatsapp://send?phone={quote(clean_phone)}&text={quote(message)}"


def prepare_whatsapp_chat(
    recipient_name: str,
    message: str,
    stop_event: Optional[threading.Event] = None,
    contacts_path: Path = CONTACTS_PATH,
    open_uri_fn: Callable[[str], bool] = webbrowser.open,
    wait_seconds: float = 2.5,
) -> Tuple[str, str]:
    """SAFE STEP: Lookup contact and open WhatsApp chat with pre-filled text (does NOT send)."""
    if stop_event and stop_event.is_set():
        raise WhatsAppError("Stopped by user before opening WhatsApp.")

    contacts = load_contacts(contacts_path)
    phone = find_contact_number(recipient_name, contacts)
    uri = build_whatsapp_uri(phone, message)

    open_uri_fn(uri)

    elapsed = 0.0
    while elapsed < wait_seconds:
        if stop_event and stop_event.is_set():
            raise WhatsAppError("Stopped by user while opening WhatsApp.")
        time.sleep(0.25)
        elapsed += 0.25

    return recipient_name, phone


def confirm_send_whatsapp(
    recipient_name: str,
    phone: str,
    stop_event: Optional[threading.Event] = None,
    active_window_fn: Callable[[], Optional[object]] = gw.getActiveWindow,
    press_enter_fn: Callable[[str], None] = pyautogui.press,
) -> str:
    """FINAL APPROVED STEP: Verify WhatsApp window is active, then press Enter."""
    if stop_event and stop_event.is_set():
        raise WhatsAppError("Stopped by user before sending message.")

    if not is_whatsapp_window_active(active_window_fn):
        raise WhatsAppError(
            "WhatsApp window is NOT active! Refusing to press Enter for safety."
        )

    press_enter_fn("enter")
    return f"Sent WhatsApp message to {recipient_name} ({phone})."
