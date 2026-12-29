"""Safe unit tests for UI, Voice, Esc hotkey, and Final-Approval-Only flow."""

import threading
import tkinter as tk
from PIL import Image
import pytest

from src.intent import CommandIntent, IntentError
from src.screen_control import ScreenStep, execute_screen_step
from src.ui import MiniSkydiveApp
from src.voice import VoiceError, record_and_transcribe


def _flush_ui(app, delay_ms=150):
    """Wait briefly for background threads, then drain queued UI callbacks."""
    threading.Event().wait(delay_ms / 1000.0)
    app._process_ui_queue()
    app.root.update()


@pytest.fixture
def app(tk_root):
    """Create a fresh MiniSkydiveApp inside a hidden Toplevel for each test."""
    window = tk.Toplevel(tk_root)
    window.withdraw()
    instance = MiniSkydiveApp(window)
    yield instance
    window.destroy()


def test_voice_starts_immediately_without_plan_button(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        called = []

        def fake_intent(cmd):
            called.append(cmd)
            return CommandIntent(action="clarify", needs_clarification=True, clarification_question="Which contact?")

        app = MiniSkydiveApp(
            window,
            voice_fn=lambda **_kw: "Send WhatsApp",
            intent_fn=fake_intent,
        )
        assert not hasattr(app, "plan_btn")
        app.handle_mic()
        _flush_ui(app)

        assert called == ["Send WhatsApp"]
        assert "Which contact?" in app.plan_text.get("1.0", "end")
    finally:
        window.destroy()


def test_whatsapp_nothing_sent_without_approval(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        prepared = []
        sent = []

        app = MiniSkydiveApp(
            window,
            intent_fn=lambda _cmd: CommandIntent(
                action="whatsapp_send",
                recipient="Rahul",
                message="Main aa raha hoon",
            ),
            whatsapp_prepare_fn=lambda recipient_name, message, stop_event: (
                prepared.append((recipient_name, message)) or ("Rahul", "+919876543210")
            ),
            whatsapp_send_fn=lambda recipient_name, phone, stop_event: (
                sent.append((recipient_name, phone)) or f"Sent to {recipient_name}"
            ),
        )

        app.command_var.set("Rahul ko WhatsApp bhejo ki main aa raha hoon")
        app.handle_command()
        _flush_ui(app)

        # Safe prepare ran automatically, but NOTHING was sent!
        assert prepared == [("Rahul", "Main aa raha hoon")]
        assert sent == []
        assert str(app.approve_btn["state"]) == "normal"
        preview = app.plan_text.get("1.0", "end")
        assert "Rahul (+919876543210)" in preview
        assert "Main aa raha hoon" in preview

        # Cancelling leaves sent empty
        app.cancel_plan()
        assert sent == []
        assert str(app.approve_btn["state"]) == "disabled"
    finally:
        window.destroy()


def test_whatsapp_sends_only_after_approve(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        sent = []
        app = MiniSkydiveApp(
            window,
            intent_fn=lambda _cmd: CommandIntent(
                action="whatsapp_send",
                recipient="Rahul",
                message="Hello",
            ),
            whatsapp_prepare_fn=lambda **_kw: ("Rahul", "+919876543210"),
            whatsapp_send_fn=lambda recipient_name, phone, stop_event: (
                sent.append((recipient_name, phone)) or "Sent"
            ),
        )
        app.command_var.set("Message Rahul Hello")
        app.handle_command()
        _flush_ui(app)
        assert sent == []

        app.approve_plan()
        _flush_ui(app)
        assert sent == [("Rahul", "+919876543210")]
    finally:
        window.destroy()


def test_screen_control_runs_safe_steps_then_pauses_before_final_approval(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        steps = iter(
            [
                ScreenStep(
                    action_type="click",
                    x=100,
                    y=100,
                    is_final_action=False,
                    verification_note="Browser is open",
                    description="Click search bar",
                ),
                ScreenStep(
                    action_type="click",
                    x=300,
                    y=400,
                    is_final_action=True,
                    final_details="Submit application form for Python Dev",
                    verification_note="Form is filled",
                    description="Click Submit Application",
                ),
            ]
        )
        executed = []

        class FakeGui:
            def click(self, x, y):
                executed.append(("click", x, y))

        fake_gui = FakeGui()
        app = MiniSkydiveApp(
            window,
            intent_fn=lambda _cmd: CommandIntent(action="screen_control", goal="Apply for job"),
            screenshot_fn=lambda: Image.new("RGB", (400, 400)),
            screen_decide_fn=lambda **_kw: next(steps),
            screen_exec_fn=lambda step, approved_final=False, stop_event=None: execute_screen_step(
                step, approved_final=approved_final, stop_event=stop_event, gui=fake_gui
            ),
        )

        app.command_var.set("Fill job form")
        app.handle_command()
        _flush_ui(app, delay_ms=100)  # Intent thread -> starts safe screen thread
        _flush_ui(app, delay_ms=600)  # Safe screen thread -> pauses at final step

        # Safe step (100, 100) ran automatically; final step (300, 400) did NOT run!
        assert executed == [("click", 100, 100)]
        assert str(app.approve_btn["state"]) == "normal"
        assert "Submit application form" in app.plan_text.get("1.0", "end")

        # Now approve the final step
        app.approve_plan()
        _flush_ui(app)
        assert executed == [("click", 100, 100), ("click", 300, 400)]
    finally:
        window.destroy()


def test_stop_button_and_escape_hotkey_halt_actions(app):
    assert not app.stop_event.is_set()
    app.trigger_stop()
    assert app.stop_event.is_set()
    assert "STOPPED" in app.status_var.get()

    # Verify Escape hotkey is bound globally and triggers stop
    assert bool(app.root.bind_all("<Escape>"))
    app.stop_event.clear()
    app.root.deiconify()
    app.root.focus_force()
    app.root.update()
    app.root.event_generate("<Escape>")
    app.root.update()
    assert app.stop_event.is_set()


def test_voice_stops_immediately_if_stop_event_set():
    stop_event = threading.Event()
    stop_event.set()
    with pytest.raises(VoiceError, match="Stopped"):
        record_and_transcribe(stop_event=stop_event)


def test_intent_error_logs_real_message_redacts_key_and_resets_ui(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        def failing_intent(_cmd):
            raise IntentError("Network failed for key AIzaTestSecretKey12345")

        app = MiniSkydiveApp(window, intent_fn=failing_intent)
        app.command_var.set("Check emails")
        app.handle_command()
        _flush_ui(app)

        log_contents = app.log_text.get("1.0", "end")
        assert "Network failed for key" in log_contents
        assert "AIzaTestSecretKey12345" not in log_contents
        assert "[REDACTED_KEY]" in log_contents
        assert app.status_var.get() == "Status: Error"
        assert str(app.run_btn["state"]) == "normal"
        assert str(app.approve_btn["state"]) == "disabled"
    finally:
        window.destroy()


def test_voice_error_logs_real_message_and_resets_mic_button(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    try:
        def failing_voice(**_kwargs):
            raise VoiceError("Mic disconnected")

        app = MiniSkydiveApp(window, voice_fn=failing_voice)
        app.handle_mic()
        _flush_ui(app)

        assert "Mic disconnected" in app.log_text.get("1.0", "end")
        assert app.is_busy is False
        assert str(app.mic_btn["state"]) == "normal"
        assert app.status_var.get() == "Status: Error"
    finally:
        window.destroy()


def test_approve_execution_error_logs_message_and_resets_ui(app):
    def failing_approve(_steps, _stop_event):
        raise RuntimeError("Boom during execution")

    app.on_approve = failing_approve
    app.set_final_approval(["Final test"], "whatsapp_send", {})
    app.approve_plan()
    _flush_ui(app)

    assert "Execution error: Boom during execution" in app.log_text.get("1.0", "end")
    assert app.status_var.get() == "Status: Error"
    assert str(app.approve_btn["state"]) == "disabled"
    assert str(app.cancel_btn["state"]) == "disabled"
    assert str(app.run_btn["state"]) == "normal"
