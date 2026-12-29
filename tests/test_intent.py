"""Safe unit tests for Feature 2 (Gemini Intent Understanding)."""

import json
from types import SimpleNamespace
import tkinter as tk
import pytest

from src.intent import CommandIntent, IntentError, parse_intent
from src.ui import MiniSkydiveApp


class FakeModels:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.last_contents = None

    def generate_content(self, model, contents, config):
        self.last_contents = contents
        return SimpleNamespace(text=json.dumps(self.payload))


class FakeClient:
    def __init__(self, payload: dict) -> None:
        self.models = FakeModels(payload)


def test_parse_intent_hinglish_whatsapp():
    fake_client = FakeClient(
        {
            "action": "whatsapp_send",
            "recipient": "Rahul",
            "message": "Main 10 minute mein aa raha hoon",
            "needs_clarification": False,
            "steps": ["Find Rahul in contacts.json", "Show message and wait for Approve"],
        }
    )

    intent = parse_intent("Rahul ko WhatsApp bhejo ki main 10 minute mein aa raha hoon", client=fake_client)
    assert intent.action == "whatsapp_send"
    assert intent.recipient == "Rahul"
    assert "10 minute" in intent.message
    assert intent.needs_clarification is False


def test_parse_intent_missing_whatsapp_message_triggers_clarify():
    fake_client = FakeClient(
        {
            "action": "whatsapp_send",
            "recipient": "Rahul",
            "message": None,
            "needs_clarification": False,
            "steps": ["Send WhatsApp"],
        }
    )

    intent = parse_intent("Rahul ko WhatsApp bhejo", client=fake_client)
    assert intent.action == "clarify"
    assert intent.needs_clarification is True
    assert intent.clarification_question


def test_parse_intent_blocks_payment_and_otp_locally():
    # Even without a client, local safety guard must block high-risk commands
    for risky_cmd in [
        "Pay 500 rupees on Amazon",
        "Type my OTP 123456",
        "Send bulk spam message to all contacts",
    ]:
        intent = parse_intent(risky_cmd, client=None)
        assert intent.action == "blocked"
        assert "safety" in intent.blocked_reason.lower()


def test_parse_intent_missing_api_key_raises_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(IntentError, match="GEMINI_API_KEY"):
        parse_intent("Check my recent emails")


def test_ui_applies_clarification_without_enabling_approve(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        app = MiniSkydiveApp(window)
        app._handle_parsed_intent(
            CommandIntent(
                action="clarify",
                needs_clarification=True,
                clarification_question="Kisko message bhejna hai?",
            )
        )
        assert str(app.approve_btn["state"]) == "disabled"
        assert "Needs Clarification" in app.status_var.get()
        assert "Kisko message bhejna hai?" in app.plan_text.get("1.0", "end")
    finally:
        window.destroy()
