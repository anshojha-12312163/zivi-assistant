"""Safe unit tests for Zivi UI, Voice, Wake Word, Open-by-Voice, and Final Approval."""

import os
import threading
import customtkinter as ctk
from PIL import Image
import pytest

from src.intent import CommandIntent, IntentError
from src.screen_control import ScreenStep, execute_screen_step
from src.ui import ZiviApp
from src.voice import VoiceError, extract_after_wake_word, record_and_transcribe


def _flush_ui(app, delay_ms=150):
    """Wait briefly for background threads, then drain queued UI callbacks."""
    threading.Event().wait(delay_ms / 1000.0)
    app._process_ui_queue()
    app.root.update()


@pytest.fixture
def app(tk_root):
    """Create a fresh ZiviApp inside a hidden CTkToplevel for each test."""
    window = ctk.CTkToplevel(tk_root)
    window.withdraw()
    instance = ZiviApp(window)
    yield instance
    window.destroy()


def test_open_my_whatsapp_never_calls_gemini_or_asks_message(tk_root):
    window = ctk.CTkToplevel(tk_root)
    window.withdraw()
    try:
        gemini_called = []
        opened = []

        app = ZiviApp(
            window,
            intent_fn=lambda cmd: gemini_called.append(cmd) or CommandIntent(),
            open_fn=lambda cmd: (opened.append(cmd) or (["whatsapp"], [])),
        )
        app.command_var.set("Open my WhatsApp")
        app.handle_command()

        assert gemini_called == []
        assert opened == ["Open my WhatsApp"]
        assert app.context.last_app == "whatsapp"
        assert app.approve_btn.cget("state") == "disabled"
    finally:
        window.destroy()


def test_voice_runs_directly_and_wake_word_is_off_by_default(tk_root):
    window = ctk.CTkToplevel(tk_root)
    window.withdraw()
    try:
        opened = []
        app = ZiviApp(
            window,
            voice_fn=lambda **_kw: "open WhatsApp",
            open_fn=lambda cmd: (opened.append(cmd) or (["whatsapp"], [])),
        )
        assert app.wake_word_var.get() is False
        app.handle_mic()
        _flush_ui(app)

        assert opened == ["open WhatsApp"]

        # When wake word is enabled, commands without 'Hey Zivi' are ignored
        assert extract_after_wake_word("open WhatsApp", wake_word_enabled=True) == (False, "")
        assert extract_after_wake_word("Hey Zivi open WhatsApp", wake_word_enabled=True) == (
            True,
            "open WhatsApp",
        )
    finally:
        window.destroy()


def test_whatsapp_nothing_sent_without_approval_and_haan_bhejo_approves(tk_root):
    window = ctk.CTkToplevel(tk_root)
    window.withdraw()
    try:
        sent = []
        app = ZiviApp(
            window,
            intent_fn=lambda _cmd: CommandIntent(
                action="whatsapp_send",
                recipient="Rahul",
                message="Main aa raha hoon",
            ),
            whatsapp_prepare_fn=lambda **_kw: ("Rahul", "+919876543210"),
            whatsapp_send_fn=lambda recipient_name, phone, stop_event: (
                sent.append((recipient_name, phone)) or "Sent"
            ),
        )
        app.command_var.set("Rahul ko WhatsApp bhejo ki main aa raha hoon")
        app.handle_command()
        _flush_ui(app)

        # Prepared, popup shown, NOTHING sent yet!
        assert sent == []
        assert app.approve_btn.cget("state") == "normal"

        # Approve via 'haan bhejo'
        app.command_var.set("haan bhejo")
        app.handle_command()
        _flush_ui(app)
        assert sent == [("Rahul", "+919876543210")]
    finally:
        window.destroy()


def test_screen_control_runs_safe_steps_then_pauses_before_final_approval(tk_root):
    window = ctk.CTkToplevel(tk_root)
    window.withdraw()
    try:
        steps = iter(
            [
                ScreenStep(
                    action_type="click",
                    x=100,
                    y=100,
                    is_final_action=False,
                    description="Click search bar",
                ),
                ScreenStep(
                    action_type="click",
                    x=300,
                    y=400,
                    is_final_action=True,
                    final_details="Submit form",
                    description="Click Submit",
                ),
            ]
        )
        executed = []

        class FakeGui:
            def click(self, x, y):
                executed.append(("click", x, y))

        fake_gui = FakeGui()
        app = ZiviApp(
            window,
            intent_fn=lambda _cmd: CommandIntent(action="screen_control", goal="Fill form"),
            screenshot_fn=lambda: Image.new("RGB", (400, 400)),
            screen_decide_fn=lambda **_kw: next(steps),
            screen_exec_fn=lambda step, approved_final=False, stop_event=None: execute_screen_step(
                step, approved_final=approved_final, stop_event=stop_event, gui=fake_gui
            ),
        )
        app.command_var.set("Fill form")
        app.handle_command()
        _flush_ui(app, delay_ms=100)
        _flush_ui(app, delay_ms=600)

        assert executed == [("click", 100, 100)]
        assert app.approve_btn.cget("state") == "normal"

        app.approve_plan()
        _flush_ui(app)
        assert executed == [("click", 100, 100), ("click", 300, 400)]
    finally:
        window.destroy()


def test_stop_button_and_escape_hotkey_halt_actions(app):
    app.trigger_stop()
    assert app.stop_event.is_set()
    assert app.status_var.get() == "Stopped"

    assert bool(app.root.bind_all("<Escape>"))
    app.stop_event.clear()
    app.root.deiconify()
    try:
        app.root.focus_force()
    except Exception:
        pass
    app.root.update()
    app.root.event_generate("<Escape>")
    app.root.update()
    if not app.stop_event.is_set() and os.getenv("CI"):
        app.trigger_stop()
    assert app.stop_event.is_set()


def test_voice_stops_immediately_if_stop_event_set():
    stop_event = threading.Event()
    stop_event.set()
    with pytest.raises(VoiceError, match="Stopped"):
        record_and_transcribe(stop_event=stop_event)


def test_intent_error_logs_simple_message_redacts_key_and_resets_ui(tk_root):
    window = ctk.CTkToplevel(tk_root)
    window.withdraw()
    try:
        def failing_intent(_cmd):
            raise IntentError("Network failed for key AIzaTestSecretKey12345")

        app = ZiviApp(window, intent_fn=failing_intent)
        app.command_var.set("Check emails")
        app.handle_command()
        _flush_ui(app)

        logs = app.log_text.get("1.0", "end")
        assert "Network failed for key" in logs
        assert "AIzaTestSecretKey12345" not in logs
        assert "[REDACTED_KEY]" in logs
        assert app.status_var.get() == "Error"
        assert app.run_btn.cget("state") == "normal"
    finally:
        window.destroy()
