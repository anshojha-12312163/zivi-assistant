"""Safe unit tests for Feature 6 (Screen Control) and Feature 7 (Approval Queue)."""

import json
import threading
from types import SimpleNamespace
from PIL import Image
import pytest

from src.approval_queue import (
    add_pending_action,
    list_pending,
    resolve_action,
    run_scheduled_email_check,
)
from src.config import MAX_SCREEN_STEPS
from src.email_helper import EmailItem
from src.screen_control import (
    ScreenControlError,
    ScreenStep,
    decide_next_screen_step,
    execute_screen_step,
)


class FakeVisionClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.models = self

    def generate_content(self, model, contents, config):
        return SimpleNamespace(text=json.dumps(self.payload))


class FakePyAutoGUI:
    def __init__(self) -> None:
        self.actions = []

    def click(self, x, y):
        self.actions.append(("click", x, y))

    def write(self, text, interval=0.0):
        self.actions.append(("write", text))

    def press(self, key):
        self.actions.append(("press", key))

    def scroll(self, amount):
        self.actions.append(("scroll", amount))


def test_screen_control_enforces_max_15_steps():
    img = Image.new("RGB", (100, 100))
    with pytest.raises(ScreenControlError, match="15"):
        decide_next_screen_step("Test goal", img, MAX_SCREEN_STEPS + 1, [])


def test_screen_control_decides_one_step_and_executes_with_mock():
    img = Image.new("RGB", (800, 600))
    client = FakeVisionClient(
        {
            "action_type": "click",
            "x": 200,
            "y": 150,
            "description": "Click Search bar",
            "reason": "Focus search input",
        }
    )

    step = decide_next_screen_step("Open search", img, 1, [], client=client)
    assert step.action_type == "click"

    fake_gui = FakePyAutoGUI()
    res = execute_screen_step(step, gui=fake_gui)
    assert "Clicked at (200, 150)" in res
    assert fake_gui.actions == [("click", 200, 150)]


def test_screen_control_blocks_password_typing_and_stop_event():
    fake_gui = FakePyAutoGUI()
    step = ScreenStep(action_type="type", text="my password is 123", description="Type secret")
    with pytest.raises(ScreenControlError, match="Refused"):
        execute_screen_step(step, gui=fake_gui)

    stop_event = threading.Event()
    stop_event.set()
    with pytest.raises(ScreenControlError, match="Stopped"):
        execute_screen_step(
            ScreenStep(action_type="click", x=10, y=10, description="Click"),
            stop_event=stop_event,
            gui=fake_gui,
        )


def test_screen_control_refuses_final_or_uncertain_step_without_approval():
    fake_gui = FakePyAutoGUI()
    send_step = ScreenStep(
        action_type="click",
        x=500,
        y=500,
        is_final_action=False,  # Even if model forgot to flag it, keyword guard catches 'Send'!
        description="Click Send button",
    )
    with pytest.raises(ScreenControlError, match="explicit user approval"):
        execute_screen_step(send_step, approved_final=False, gui=fake_gui)
    assert fake_gui.actions == []

    # After explicit approval, it executes
    res = execute_screen_step(send_step, approved_final=True, gui=fake_gui)
    assert "Clicked" in res
    assert fake_gui.actions == [("click", 500, 500)]


def test_screen_control_pauses_for_user_and_unexpected():
    fake_gui = FakePyAutoGUI()
    with pytest.raises(ScreenControlError, match="Paused for user"):
        execute_screen_step(
            ScreenStep(action_type="pause_for_user", description="CAPTCHA appeared"),
            gui=fake_gui,
        )
    with pytest.raises(ScreenControlError, match="unexpected"):
        execute_screen_step(
            ScreenStep(action_type="unexpected", description="Wrong window opened"),
            gui=fake_gui,
        )


def test_approval_queue_add_and_resolve(tmp_path):
    q_path = tmp_path / "queue.json"
    item = add_pending_action("email_draft", "Reply to HR", {"subject": "Interview"}, path=q_path)
    assert len(list_pending(path=q_path)) == 1

    resolve_action(item.id, "approved", path=q_path)
    assert len(list_pending(path=q_path)) == 0


def test_scheduled_email_check_adds_only_job_and_important(tmp_path):
    q_path = tmp_path / "queue.json"
    fake_emails = [
        EmailItem(uid="1", sender="hr@co.com", subject="Python Job", body_preview="Apply now"),
        EmailItem(uid="2", sender="promo@shop.com", subject="50% Off", body_preview="Sale"),
    ]

    def fake_classify(e: EmailItem) -> EmailItem:
        if "Job" in e.subject:
            e.category = "job"
            e.draft_reply = "Interested"
        else:
            e.category = "other"
        return e

    added = run_scheduled_email_check(
        limit=2,
        queue_path=q_path,
        fetch_fn=lambda _n: fake_emails,
        classify_fn=fake_classify,
    )
    assert len(added) == 1
    assert "Python Job" in added[0].summary
