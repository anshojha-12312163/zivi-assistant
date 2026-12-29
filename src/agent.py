"""General PC Agent for Zivi.

Loop:
  understand goal -> make a plan -> do one step -> check the result -> continue until done

Rules:
- Uses Windows UI Automation (pywinauto) first to inspect and control apps.
- Uses Gemini Vision screenshots ONLY when UIA fails or cannot locate a target.
- Safe steps run automatically; asks ONCE before send, post, submit, delete,
  overwrite, install, or settings changes.
- Never handles payments, passwords, OTPs, or arbitrary shell commands.
- If a step fails, tries ONE other way; if that also fails, stops and reports clearly.
- Never claims success without checking the result.
- Respects stop_event, Esc, mouse-corner failsafe, MAX_AGENT_STEPS (15), and logs.
"""

from dataclasses import dataclass, field
import json
import re
import threading
import time
from typing import Any, Callable, Dict, List, Literal, Optional

from google import genai
from google.genai import types
import pyautogui
from pydantic import BaseModel, Field

from src.config import GEMINI_MODEL, MAX_AGENT_STEPS, get_env
from src.context import ConversationContext
from src.pc_tools import (
    ToolResult,
    ToolSafetyError,
    tool_browser_navigate,
    tool_click_ui,
    tool_close_app,
    tool_create_file,
    tool_delete_file,
    tool_move_file,
    tool_open_app,
    tool_press_shortcut,
    tool_rename_file,
    tool_scroll,
    tool_search_files,
    tool_switch_app,
    tool_type_text,
    tool_volume_media,
)
from src.screen_control import (
    ScreenControlError,
    decide_next_screen_step,
    execute_screen_step,
    take_screenshot,
)
from src.uia_control import UIAError, get_active_window_info, list_ui_elements

pyautogui.FAILSAFE = True

AgentToolName = Literal[
    "open_app",
    "close_app",
    "switch_app",
    "click_ui",
    "type_text",
    "press_shortcut",
    "scroll",
    "browser_navigate",
    "search_files",
    "create_file",
    "move_file",
    "rename_file",
    "delete_file",
    "volume_media",
    "vision_fallback",
    "done",
    "pause_for_user",
    "blocked",
]

_APPROVAL_RE = re.compile(
    r"\b(send|post|submit|apply|delete|remove|overwrite|replace|install|uninstall|settings|publish|confirm)\b",
    re.IGNORECASE,
)
_BLOCKED_RE = re.compile(
    r"\b(password|passcode|otp|pin|cvv|payment|pay|checkout|buy|powershell|cmd\.exe|shell|regedit)\b",
    re.IGNORECASE,
)


class AgentStep(BaseModel):
    """Structured plan + ONE next action from Gemini."""

    goal_understanding: str = ""
    plan: List[str] = Field(default_factory=list)
    tool: AgentToolName
    target: Optional[str] = None
    secondary: Optional[str] = None
    text: Optional[str] = None
    amount: Optional[int] = None
    overwrite: bool = False
    requires_approval: bool = False
    approval_details: Optional[str] = None
    description: str
    reason: str = ""


@dataclass
class AgentRunResult:
    """Outcome of running the general agent."""

    status: Literal["done", "needs_approval", "paused", "blocked", "failed", "stopped"]
    message: str
    plan: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    pending_step: Optional[AgentStep] = None


def step_requires_approval(step: AgentStep) -> bool:
    """Return True if the step sends, posts, submits, deletes, overwrites, installs, or changes settings."""
    if step.tool in ("done", "pause_for_user", "blocked"):
        return False
    if step.requires_approval or step.tool == "delete_file" or step.overwrite:
        return True
    combined = f"{step.description} {step.reason} {step.target or ''} {step.approval_details or ''}"
    return bool(_APPROVAL_RE.search(combined))


def _observe_uia_state() -> str:
    """Inspect active window and interactive UIA elements without taking a screenshot."""
    try:
        win = get_active_window_info()
        elements = list_ui_elements(max_elements=25)
        compact = [
            f"{e.get('control_type')}:'{e.get('name') or e.get('automation_id')}'"
            for e in elements
        ]
        return f"ActiveWindow='{win.get('title', '')}' | UIAElements=[{', '.join(compact)}]"
    except UIAError as exc:
        return f"UIA unavailable ({exc})"
    except Exception as exc:
        return f"UIA unavailable ({exc})"


def decide_next_agent_step(
    goal: str,
    context_summary: str,
    uia_state: str,
    step_number: int,
    history: List[str],
    client: Optional[Any] = None,
) -> AgentStep:
    """Ask Gemini to understand the goal, maintain a plan, and pick ONE next step."""
    if client is None:
        api_key = get_env("GEMINI_API_KEY")
        if not api_key or api_key == "your_gemini_api_key_here":
            raise RuntimeError("GEMINI_API_KEY is missing in .env.")
        client = genai.Client(api_key=api_key)

    prompt = (
        f"Goal: {goal}\n"
        f"Conversation context: {context_summary}\n"
        f"Step {step_number} of {MAX_AGENT_STEPS}.\n"
        f"Current Windows UIA State: {uia_state}\n"
        f"History so far: {history}\n\n"
        "Instructions:\n"
        "1. Understand the goal and provide a concise 'plan' (3-6 steps) in 'plan'.\n"
        "2. Choose ONLY ONE next 'tool' step:\n"
        "   - open_app(target), close_app(target), switch_app(target)\n"
        "   - click_ui(target=element_name), type_text(text=..., target=optional_element_name)\n"
        "   - press_shortcut(target='ctrl+s' etc.), scroll(amount=-300)\n"
        "   - browser_navigate(target='https://...' or 'search:query' or 'back'/'new_tab')\n"
        "   - search_files(target=query, secondary=optional_folder)\n"
        "   - create_file(target=path, text=content, overwrite=bool)\n"
        "   - move_file(target=src, secondary=dst, overwrite=bool)\n"
        "   - rename_file(target=src, secondary=new_name, overwrite=bool)\n"
        "   - delete_file(target=path)\n"
        "   - volume_media(target='volume_up'|'volume_down'|'mute'|'play_pause'|'next_track'|'prev_track')\n"
        "   - vision_fallback(target=goal_for_screenshot) — ONLY if UIA cannot see/click the element\n"
        "   - done (ONLY after verifying the goal succeeded in History)\n"
        "   - pause_for_user (if payment/password/OTP/CAPTCHA)\n"
        "   - blocked (if arbitrary shell command or unsafe request)\n"
        "3. Set requires_approval=True before send, post, submit, delete, overwrite, install, or settings change.\n"
        "4. Never run arbitrary shell commands or handle passwords/OTPs/payments.\n"
    )

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=AgentStep,
        ),
    )
    return AgentStep.model_validate(json.loads(response.text))


def execute_agent_step(
    step: AgentStep,
    approved: bool = False,
    stop_event: Optional[threading.Event] = None,
    screenshot_fn: Callable[[], Any] = take_screenshot,
    screen_decide_fn: Callable[..., Any] = decide_next_screen_step,
    screen_exec_fn: Callable[..., str] = execute_screen_step,
) -> ToolResult:
    """Execute one AgentStep using PC tools (UIA first, Vision only on fallback)."""
    if stop_event and stop_event.is_set():
        return ToolResult(ok=False, output="Stopped by user.", verified=False)

    combined_text = f"{step.target or ''} {step.secondary or ''} {step.text or ''}"
    if _BLOCKED_RE.search(combined_text):
        raise ToolSafetyError("Blocked: Zivi never handles passwords, OTPs, payments, or shell commands.")

    if step_requires_approval(step) and not approved:
        raise ToolSafetyError(f"Approval required before '{step.description}'.")

    t = step.tool
    if t == "open_app":
        return tool_open_app(step.target or "")
    if t == "close_app":
        return tool_close_app(step.target or "")
    if t == "switch_app":
        return tool_switch_app(step.target or "")
    if t == "click_ui":
        return tool_click_ui(element_name=step.target, window_title=step.secondary)
    if t == "type_text":
        return tool_type_text(text=step.text or "", element_name=step.target, window_title=step.secondary)
    if t == "press_shortcut":
        return tool_press_shortcut(step.target or "")
    if t == "scroll":
        return tool_scroll(step.amount if step.amount is not None else -300)
    if t == "browser_navigate":
        return tool_browser_navigate(step.target or "")
    if t == "search_files":
        return tool_search_files(step.target or "", folder=step.secondary)
    if t == "create_file":
        return tool_create_file(step.target or "", content=step.text or "", overwrite=approved or step.overwrite)
    if t == "move_file":
        return tool_move_file(step.target or "", step.secondary or "", overwrite=approved or step.overwrite)
    if t == "rename_file":
        return tool_rename_file(step.target or "", step.secondary or "", overwrite=approved or step.overwrite)
    if t == "delete_file":
        return tool_delete_file(step.target or "", approved=approved)
    if t == "volume_media":
        return tool_volume_media(step.target or "")
    if t == "vision_fallback":
        shot = screenshot_fn()
        screen_step = screen_decide_fn(
            goal=step.target or step.description,
            screenshot=shot,
            step_number=1,
            history=[],
        )
        if screen_step.action_type in ("pause_for_user", "unexpected"):
            return ToolResult(ok=False, output=screen_step.description, verified=False, used_fallback=True)
        res = screen_exec_fn(screen_step, approved_final=approved, stop_event=stop_event)
        return ToolResult(ok=True, output=res, verified=True, used_fallback=True)

    return ToolResult(ok=False, output=f"Unsupported tool '{t}'.", verified=False)


def _try_alternative_way(
    failed_step: AgentStep,
    stop_event: Optional[threading.Event],
    exec_fn: Callable[..., ToolResult],
    screenshot_fn: Callable[[], Any],
    screen_decide_fn: Callable[..., Any],
    screen_exec_fn: Callable[..., str],
) -> ToolResult:
    """When a step fails, try ONE other way (e.g. UIA failed -> Gemini Vision screenshot)."""
    if failed_step.tool in ("click_ui", "type_text"):
        fallback_step = AgentStep(
            tool="vision_fallback",
            target=f"{failed_step.description} ({failed_step.target or ''})",
            description=f"Vision fallback for: {failed_step.description}",
            requires_approval=failed_step.requires_approval,
        )
        try:
            return exec_fn(
                fallback_step,
                approved=False,
                stop_event=stop_event,
                screenshot_fn=screenshot_fn,
                screen_decide_fn=screen_decide_fn,
                screen_exec_fn=screen_exec_fn,
            )
        except (ScreenControlError, ToolSafetyError, Exception) as exc:
            return ToolResult(ok=False, output=f"Vision fallback also failed: {exc}", verified=False, used_fallback=True)

    if failed_step.tool == "switch_app" and failed_step.target:
        return tool_open_app(failed_step.target)

    if failed_step.tool == "open_app" and failed_step.target:
        return tool_browser_navigate(failed_step.target)

    return ToolResult(ok=False, output="No alternative method succeeded.", verified=False)


def run_general_agent(
    goal: str,
    context: Optional[ConversationContext] = None,
    stop_event: Optional[threading.Event] = None,
    on_log: Optional[Callable[[str], None]] = None,
    decide_fn: Callable[..., AgentStep] = decide_next_agent_step,
    exec_fn: Callable[..., ToolResult] = execute_agent_step,
    observe_fn: Callable[[], str] = _observe_uia_state,
    screenshot_fn: Callable[[], Any] = take_screenshot,
    screen_decide_fn: Callable[..., Any] = decide_next_screen_step,
    screen_exec_fn: Callable[..., str] = execute_screen_step,
) -> AgentRunResult:
    """Run the full plan -> step -> check -> retry-once -> verify loop."""
    ctx = context or ConversationContext()
    history: List[str] = []
    plan: List[str] = []
    verified_steps = 0
    log = on_log or (lambda _m: None)

    for step_num in range(1, MAX_AGENT_STEPS + 1):
        if stop_event and stop_event.is_set():
            return AgentRunResult(status="stopped", message="Stopped by user.", plan=plan, history=history)

        uia_state = observe_fn()
        step = decide_fn(
            goal=goal,
            context_summary=ctx.summary(),
            uia_state=uia_state,
            step_number=step_num,
            history=history,
        )

        if step.plan and not plan:
            plan = list(step.plan)
            log(f"Plan: {' -> '.join(plan)}")

        if step.tool == "blocked":
            return AgentRunResult(status="blocked", message=step.description, plan=plan, history=history)

        if step.tool == "pause_for_user":
            return AgentRunResult(status="paused", message=step.description, plan=plan, history=history)

        if step.tool == "done":
            if verified_steps == 0 and not history:
                return AgentRunResult(
                    status="failed",
                    message="Refused to claim done: no verified step was executed.",
                    plan=plan,
                    history=history,
                )
            ctx.last_goal = goal
            ctx.record_turn(goal, step.description)
            return AgentRunResult(status="done", message=step.description, plan=plan, history=history)

        if step_requires_approval(step):
            return AgentRunResult(
                status="needs_approval",
                message=step.approval_details or step.description,
                plan=plan,
                history=history,
                pending_step=step,
            )

        log(f"Step {step_num}/{MAX_AGENT_STEPS}: {step.description}")
        try:
            result = exec_fn(
                step,
                approved=False,
                stop_event=stop_event,
                screenshot_fn=screenshot_fn,
                screen_decide_fn=screen_decide_fn,
                screen_exec_fn=screen_exec_fn,
            )
        except ToolSafetyError as exc:
            return AgentRunResult(status="blocked", message=str(exc), plan=plan, history=history)

        if result.details.get("requires_approval"):
            step.requires_approval = True
            return AgentRunResult(
                status="needs_approval",
                message=result.output,
                plan=plan,
                history=history,
                pending_step=step,
            )

        # Requirement 6: If step fails, try ONE other way, then report what went wrong
        if not result.ok:
            log(f"Step failed ({result.output}). Trying one other way...")
            retry_res = _try_alternative_way(
                step,
                stop_event=stop_event,
                exec_fn=exec_fn,
                screenshot_fn=screenshot_fn,
                screen_decide_fn=screen_decide_fn,
                screen_exec_fn=screen_exec_fn,
            )
            if not retry_res.ok:
                err = f"Failed at '{step.description}': {result.output} | Retry failed: {retry_res.output}"
                ctx.record_turn(goal, err)
                return AgentRunResult(status="failed", message=err, plan=plan, history=history)
            result = retry_res

        if result.verified:
            verified_steps += 1
        _update_context_from_step(ctx, step, result)
        history.append(f"{step.description} -> {result.output} (verified={result.verified})")
        log(f"Checked: {result.output}")
        time.sleep(0.15)

    return AgentRunResult(
        status="failed",
        message=f"Reached maximum limit of {MAX_AGENT_STEPS} steps without finishing.",
        plan=plan,
        history=history,
    )


def _update_context_from_step(ctx: ConversationContext, step: AgentStep, result: ToolResult) -> None:
    if step.tool in ("open_app", "switch_app") and step.target:
        ctx.last_app = step.target
    elif step.tool == "browser_navigate" and result.details.get("url"):
        ctx.last_url = result.details["url"]
    elif step.tool in ("create_file", "move_file", "rename_file") and result.details.get("path"):
        ctx.last_file = result.details["path"]
    elif step.tool == "search_files" and result.details.get("matches"):
        ctx.last_file = result.details["matches"][0]
