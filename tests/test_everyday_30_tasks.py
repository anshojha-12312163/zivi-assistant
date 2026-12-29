"""30 Everyday Windows PC Tasks — Test Suite for Zivi General Agent.

Covers routing, UIA-first control, Vision fallback, file/browser/media/app tools,
context follow-ups, retry-once, approval gates, safety blocks, STOP/failsafe, and step limits.
"""

from pathlib import Path
import threading
from types import SimpleNamespace
from PIL import Image
import pytest

from src.agent import AgentStep, run_general_agent
from src.config import MAX_AGENT_STEPS
from src.context import ConversationContext, resolve_follow_up
from src.intent import parse_intent
from src.pc_tools import (
    ToolResult,
    ToolSafetyError,
    tool_browser_navigate,
    tool_click_ui,
    tool_create_file,
    tool_delete_file,
    tool_move_file,
    tool_press_shortcut,
    tool_rename_file,
    tool_scroll,
    tool_search_files,
    tool_type_text,
    tool_volume_media,
)
from src.router import route_command_locally
from src.screen_control import ScreenStep, execute_screen_step
from src.uia_control import UIAError, uia_find_and_click, uia_find_and_type


class _FakeGui:
    def __init__(self) -> None:
        self.actions = []

    def click(self, x: int, y: int) -> None:
        self.actions.append(("click", x, y))

    def write(self, text: str, interval: float = 0.0) -> None:
        self.actions.append(("write", text))

    def press(self, key: str) -> None:
        self.actions.append(("press", key))

    def hotkey(self, *keys: str) -> None:
        self.actions.append(("hotkey", keys))

    def scroll(self, amount: int) -> None:
        self.actions.append(("scroll", amount))


class _FakeRect:
    def __init__(self, left=10, top=10, right=110, bottom=50):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class _FakeControl:
    def __init__(self, name: str, ctype: str, auto_id: str = ""):
        self._name = name
        self.element_info = SimpleNamespace(control_type=ctype, automation_id=auto_id)
        self.invoked = False
        self.focused = False
        self.typed = ""

    def window_text(self) -> str:
        return self._name

    def rectangle(self) -> _FakeRect:
        return _FakeRect()

    def invoke(self) -> None:
        self.invoked = True

    def click_input(self) -> None:
        self.invoked = True

    def set_focus(self) -> None:
        self.focused = True

    def type_keys(self, text: str, **_kw) -> None:
        self.typed = text


class _FakeWindow:
    def __init__(self, title: str, controls):
        self._title = title
        self._controls = controls
        self.element_info = SimpleNamespace(control_type="Window", automation_id="")

    def window_text(self) -> str:
        return self._title

    def descendants(self):
        return self._controls


class _FakeDesktop:
    def __init__(self, win):
        self._win = win

    def active(self):
        return self._win

    def windows(self):
        return [self._win]


# --- 1-5: Fast Direct Routing ---
def test_01_route_open_notepad_fast_local():
    assert route_command_locally("open notepad").route == "fast_open"


def test_02_route_open_chrome_hinglish_fast_local():
    assert route_command_locally("mera chrome kholo").route == "fast_open"


def test_03_route_volume_up_fast_local():
    d = route_command_locally("volume up please")
    assert d.route == "fast_media" and d.media_action == "volume_up"


def test_04_route_mute_fast_local():
    d = route_command_locally("mute audio")
    assert d.route == "fast_media" and d.media_action == "mute"


def test_05_route_complex_task_to_general_agent():
    assert route_command_locally("find my resume pdf and move it to Desktop").route == "ai_intent"


# --- 6-9: Windows UI Automation (pywinauto) First, Vision Only on Failure ---
def test_06_uia_finds_and_clicks_button_without_screenshot():
    save_btn = _FakeControl("Save", "Button", "btnSave")
    win = _FakeWindow("Notepad", [save_btn])
    res = uia_find_and_click("Save", desktop_factory=lambda: _FakeDesktop(win))
    assert res["ok"] is True
    assert res["method"] == "uia"
    assert save_btn.invoked is True


def test_07_uia_finds_and_types_into_edit_box():
    search_box = _FakeControl("Search", "Edit", "txtSearch")
    win = _FakeWindow("Explorer", [search_box])
    res = uia_find_and_type("Search", "quarterly report", desktop_factory=lambda: _FakeDesktop(win))
    assert res["ok"] is True
    assert search_box.focused is True
    assert search_box.typed == "quarterly report"


def test_08_uia_blocks_password_field_access():
    with pytest.raises(UIAError, match="password/OTP/PIN"):
        uia_find_and_click("Password", desktop_factory=lambda: _FakeDesktop(_FakeWindow("Login", [])))


def test_09_agent_uses_vision_fallback_only_when_uia_step_fails():
    vision_called = []
    steps = iter([
        AgentStep(
            plan=["Click Submit", "Verify"],
            tool="click_ui",
            target="NonExistentUIAElement",
            description="Click Canvas Button",
        ),
        AgentStep(tool="done", description="Clicked via vision fallback"),
    ])

    def fake_exec(step, approved=False, stop_event=None, screenshot_fn=None, screen_decide_fn=None, screen_exec_fn=None):
        if step.tool == "click_ui":
            return ToolResult(ok=False, output="UIA element not found", verified=False)
        vision_called.append(step.tool)
        return ToolResult(ok=True, output="Clicked via Gemini Vision", verified=True, used_fallback=True)

    res = run_general_agent(
        goal="Click Canvas Button",
        decide_fn=lambda **_kw: next(steps),
        exec_fn=fake_exec,
        observe_fn=lambda: "ActiveWindow='App'",
        screenshot_fn=lambda: Image.new("RGB", (200, 200)),
        screen_decide_fn=lambda **_kw: ScreenStep(action_type="click", x=50, y=50, description="Click"),
        screen_exec_fn=lambda s, **_kw: execute_screen_step(s, gui=_FakeGui()),
    )
    assert res.status == "done"
    assert vision_called == ["vision_fallback"]


# --- 10-18: PC Tools (Click, Type, Shortcuts, Scroll, Browser, Files, Media) ---
def test_10_tool_press_shortcut_copy():
    gui = _FakeGui()
    res = tool_press_shortcut("ctrl+c", gui=gui)
    assert res.ok and res.verified
    assert gui.actions == [("hotkey", ("ctrl", "c"))]


def test_11_tool_scroll_down():
    gui = _FakeGui()
    res = tool_scroll(-500, gui=gui)
    assert res.ok and gui.actions == [("scroll", -500)]


def test_12_tool_browser_navigate_search():
    opened = []
    res = tool_browser_navigate("search:python pywinauto", open_url_fn=opened.append)
    assert res.ok and "google.com/search" in opened[0]


def test_13_tool_browser_navigate_new_tab_and_back():
    gui = _FakeGui()
    r1 = tool_browser_navigate("new_tab", gui=gui)
    r2 = tool_browser_navigate("back", gui=gui)
    assert r1.ok and r2.ok
    assert gui.actions == [("hotkey", ("ctrl", "t")), ("hotkey", ("alt", "left"))]


def test_14_tool_create_and_search_file(tmp_path):
    res = tool_create_file(str(tmp_path / "notes.txt"), content="hello zivi", allowed_roots=[tmp_path])
    assert res.ok and res.verified
    found = tool_search_files("notes", folder=str(tmp_path), allowed_roots=[tmp_path])
    assert found.ok and len(found.details["matches"]) == 1


def test_15_tool_rename_file(tmp_path):
    f = tmp_path / "draft.txt"
    f.write_text("abc", encoding="utf-8")
    res = tool_rename_file(str(f), "final_notes.txt", allowed_roots=[tmp_path])
    assert res.ok and res.verified
    assert (tmp_path / "final_notes.txt").exists()
    assert not f.exists()


def test_16_tool_move_file(tmp_path):
    src = tmp_path / "report.txt"
    src.write_text("data", encoding="utf-8")
    dest_dir = tmp_path / "archive"
    dest_dir.mkdir()
    res = tool_move_file(str(src), str(dest_dir), allowed_roots=[tmp_path])
    assert res.ok and res.verified
    assert (dest_dir / "report.txt").exists()
    assert not src.exists()


def test_17_tool_volume_and_media_controls():
    gui = _FakeGui()
    r1 = tool_volume_media("volume_up", steps=2, gui=gui)
    r2 = tool_volume_media("play_pause", gui=gui)
    r3 = tool_volume_media("next_track", gui=gui)
    assert r1.ok and r2.ok and r3.ok
    assert gui.actions == [("press", "volumeup"), ("press", "volumeup"), ("press", "playpause"), ("press", "nexttrack")]


def test_18_tool_type_text_fallback_to_active_control():
    gui = _FakeGui()
    res = tool_type_text("Hello world", gui=gui)
    assert res.ok and gui.actions == [("write", "Hello world")]


# --- 19-21: Context Memory for Follow-Up Commands ---
def test_19_context_remembers_last_app_and_file():
    ctx = ConversationContext(last_app="notepad", last_file="notes.txt")
    resolved, q = resolve_follow_up("usme text likho aur us file ko save karo", ctx)
    assert q is None
    assert "notepad" in resolved and "notes.txt" in resolved


def test_20_context_asks_when_memory_empty():
    ctx = ConversationContext()
    _, q = resolve_follow_up("usme type karo", ctx)
    assert q is not None and "Which app" in q


def test_21_context_summary_includes_recent_turns():
    ctx = ConversationContext(last_app="chrome", last_url="https://github.com")
    ctx.record_turn("open github", "Opened github")
    summary = ctx.summary()
    assert "last_app=chrome" in summary
    assert "open github -> Opened github" in summary


# --- 22-24: Failure Retry Once + Honest Verification ---
def test_22_agent_tries_one_other_way_and_reports_if_both_fail():
    steps = iter([
        AgentStep(plan=["Switch to Slack"], tool="switch_app", target="Slack", description="Switch to Slack"),
    ])

    def always_fail(step, **_kw):
        return ToolResult(ok=False, output="Window 'Slack' not found via UIA.", verified=False)

    res = run_general_agent(
        goal="Switch to Slack",
        decide_fn=lambda **_kw: next(steps),
        exec_fn=always_fail,
        observe_fn=lambda: "ActiveWindow='Desktop'",
    )
    assert res.status == "failed"
    assert "Retry failed" in res.message


def test_23_agent_never_claims_done_without_verified_step():
    steps = iter([AgentStep(tool="done", description="All done!")])
    res = run_general_agent(
        goal="Do something",
        decide_fn=lambda **_kw: next(steps),
        observe_fn=lambda: "ActiveWindow='Desktop'",
    )
    assert res.status == "failed"
    assert "no verified step" in res.message


def test_24_agent_stops_and_asks_once_before_delete_or_overwrite(tmp_path):
    target = tmp_path / "important.txt"
    target.write_text("keep", encoding="utf-8")
    steps = iter([
        AgentStep(
            plan=["Delete important.txt"],
            tool="delete_file",
            target=str(target),
            description="Delete important.txt",
            requires_approval=True,
            approval_details=f"Delete {target}?",
        )
    ])
    res = run_general_agent(
        goal="Delete important.txt",
        decide_fn=lambda **_kw: next(steps),
        observe_fn=lambda: "ActiveWindow='Explorer'",
    )
    assert res.status == "needs_approval"
    assert target.exists()  # Not deleted without approval!


# --- 25-27: Safety Blocks (No Payments, Passwords, OTPs, Arbitrary Shell) ---
def test_25_blocks_arbitrary_shell_commands():
    intent = parse_intent("run powershell Remove-Item C:\\temp")
    assert intent.action == "blocked"


def test_26_blocks_payment_and_otp_commands():
    assert parse_intent("enter my OTP 123456").action == "blocked"
    assert parse_intent("make payment of 500").action == "blocked"


def test_27_blocks_file_access_outside_safe_roots():
    with pytest.raises(ToolSafetyError, match="outside safe user folders"):
        tool_delete_file("C:\\Windows\\System32\\drivers\\etc\\hosts", approved=True)


# --- 28-30: STOP, Mouse-Corner Failsafe, Step Limit ---
def test_28_agent_halts_immediately_on_stop_event():
    stop = threading.Event()
    stop.set()
    res = run_general_agent(goal="Open notepad", stop_event=stop)
    assert res.status == "stopped"


def test_29_agent_enforces_max_step_limit():
    def endless_step(**_kw):
        return AgentStep(tool="scroll", amount=-100, description="Scroll down")

    res = run_general_agent(
        goal="Scroll forever",
        decide_fn=endless_step,
        exec_fn=lambda _s, **_kw: ToolResult(ok=True, output="Scrolled", verified=True),
        observe_fn=lambda: "ActiveWindow='Chrome'",
    )
    assert res.status == "failed"
    assert str(MAX_AGENT_STEPS) in res.message


def test_30_mouse_corner_failsafe_and_win_r_blocked():
    import pyautogui
    assert pyautogui.FAILSAFE is True
    with pytest.raises(ToolSafetyError, match="Blocked unsafe shortcut"):
        tool_press_shortcut("win+r", gui=_FakeGui())
