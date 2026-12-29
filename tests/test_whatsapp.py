"""Safe unit tests for Feature 3 (2-phase WhatsApp Desktop helper)."""

import json
import threading
from types import SimpleNamespace
import pytest

from src.whatsapp import (
    WhatsAppError,
    build_whatsapp_uri,
    confirm_send_whatsapp,
    find_contact_number,
    is_whatsapp_window_active,
    prepare_whatsapp_chat,
)


def test_find_contact_number_case_insensitive():
    contacts = {"Rahul": "+919876543210", "Mom": "+919811112222"}
    assert find_contact_number("rahul", contacts) == "+919876543210"


def test_find_contact_missing_raises_without_guessing():
    with pytest.raises(WhatsAppError, match="will not guess"):
        find_contact_number("Rahu", {"Rahul": "+919876543210"})


def test_is_whatsapp_window_active():
    assert is_whatsapp_window_active(lambda: SimpleNamespace(title="WhatsApp")) is True
    assert is_whatsapp_window_active(lambda: SimpleNamespace(title="Google Chrome")) is False
    assert is_whatsapp_window_active(lambda: None) is False


def test_prepare_whatsapp_opens_chat_without_pressing_enter(tmp_path):
    contacts_file = tmp_path / "contacts.json"
    contacts_file.write_text(json.dumps({"Rahul": "+919876543210"}), encoding="utf-8")

    opened = []
    recipient, phone = prepare_whatsapp_chat(
        recipient_name="Rahul",
        message="Hello",
        contacts_path=contacts_file,
        open_uri_fn=lambda uri: opened.append(uri) or True,
        wait_seconds=0.0,
    )

    assert recipient == "Rahul"
    assert phone == "+919876543210"
    assert len(opened) == 1


def test_confirm_send_refuses_enter_if_window_not_active():
    pressed = []
    with pytest.raises(WhatsAppError, match="NOT active"):
        confirm_send_whatsapp(
            recipient_name="Rahul",
            phone="+919876543210",
            active_window_fn=lambda: SimpleNamespace(title="Notepad"),
            press_enter_fn=lambda key: pressed.append(key),
        )
    assert pressed == []


def test_confirm_send_succeeds_when_active():
    pressed = []
    result = confirm_send_whatsapp(
        recipient_name="Rahul",
        phone="+919876543210",
        active_window_fn=lambda: SimpleNamespace(title="WhatsApp"),
        press_enter_fn=lambda key: pressed.append(key),
    )
    assert "Sent WhatsApp message" in result
    assert pressed == ["enter"]


def test_prepare_whatsapp_stops_on_stop_event(tmp_path):
    contacts_file = tmp_path / "contacts.json"
    contacts_file.write_text(json.dumps({"Rahul": "+919876543210"}), encoding="utf-8")
    stop_event = threading.Event()
    stop_event.set()

    with pytest.raises(WhatsAppError, match="Stopped"):
        prepare_whatsapp_chat(
            recipient_name="Rahul",
            message="Hi",
            stop_event=stop_event,
            contacts_path=contacts_file,
        )


def test_build_whatsapp_uri_encodes_spaces():
    uri = build_whatsapp_uri("+91 98765-43210", "Hello world")
    assert uri == "whatsapp://send?phone=%2B919876543210&text=Hello%20world"
