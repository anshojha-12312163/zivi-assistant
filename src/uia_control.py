"""Windows UI Automation (pywinauto) helpers — preferred over screenshots.

Zivi uses pywinauto (UIA backend) first to inspect active windows, find buttons
and text boxes, click, type, switch, and close apps. Only when UIA fails or
cannot locate an element does Zivi fall back to Gemini Vision screenshots.
"""

from typing import Any, Callable, Dict, List, Optional
import re

try:
    from pywinauto import Desktop
except Exception:  # pragma: no cover - fallback if pywinauto import fails in minimal env
    Desktop = None  # type: ignore[assignment]

_SENSITIVE_FIELD_RE = re.compile(r"\b(password|passcode|otp|pin|cvv|secret)\b", re.IGNORECASE)


class UIAError(Exception):
    """Raised when Windows UI Automation fails or cannot find a target."""


def _default_desktop() -> Any:
    if Desktop is None:
        raise UIAError("pywinauto is not available.")
    return Desktop(backend="uia")


def _safe_text(ctrl: Any) -> str:
    try:
        return str(ctrl.window_text() or "").strip()
    except Exception:
        return ""


def _safe_control_type(ctrl: Any) -> str:
    try:
        return str(ctrl.element_info.control_type or "").strip()
    except Exception:
        return ""


def _safe_auto_id(ctrl: Any) -> str:
    try:
        return str(ctrl.element_info.automation_id or "").strip()
    except Exception:
        return ""


def _safe_center(ctrl: Any) -> Optional[Dict[str, int]]:
    try:
        rect = ctrl.rectangle()
        return {
            "x": int((rect.left + rect.right) / 2),
            "y": int((rect.top + rect.bottom) / 2),
        }
    except Exception:
        return None


def _find_window(
    desktop: Any, window_title: Optional[str] = None
) -> Any:
    """Return matching window wrapper or the active/top window."""
    if window_title:
        needle = window_title.strip().lower()
        for win in desktop.windows():
            title = _safe_text(win).lower()
            if needle in title and title:
                return win
        raise UIAError(f"Window '{window_title}' not found via UIA.")

    try:
        active = desktop.active()
        if active is not None:
            return active
    except Exception:
        pass

    wins = desktop.windows()
    for win in wins:
        if _safe_text(win):
            return win
    raise UIAError("No active window found via UIA.")


def get_active_window_info(
    desktop_factory: Callable[[], Any] = _default_desktop,
) -> Dict[str, Any]:
    """Return title and basic metadata for the current active window."""
    try:
        desktop = desktop_factory()
        win = _find_window(desktop, None)
        return {
            "title": _safe_text(win),
            "control_type": _safe_control_type(win),
        }
    except UIAError:
        raise
    except Exception as exc:
        raise UIAError(f"Could not inspect active window: {exc}") from exc


def list_ui_elements(
    window_title: Optional[str] = None,
    max_elements: int = 40,
    desktop_factory: Callable[[], Any] = _default_desktop,
) -> List[Dict[str, Any]]:
    """List interactive UIA elements (buttons, edits, menu items, links) in a window."""
    desktop = desktop_factory()
    win = _find_window(desktop, window_title)
    results: List[Dict[str, Any]] = []
    interesting_types = {
        "Button",
        "Edit",
        "Document",
        "MenuItem",
        "TabItem",
        "Hyperlink",
        "ComboBox",
        "CheckBox",
        "ListItem",
    }

    try:
        descendants = win.descendants()
    except Exception as exc:
        raise UIAError(f"Failed to enumerate UIA elements: {exc}") from exc

    for ctrl in descendants:
        ctype = _safe_control_type(ctrl)
        name = _safe_text(ctrl)
        auto_id = _safe_auto_id(ctrl)
        if ctype not in interesting_types and not name:
            continue
        if not name and not auto_id:
            continue
        entry: Dict[str, Any] = {
            "name": name,
            "control_type": ctype,
            "automation_id": auto_id,
        }
        center = _safe_center(ctrl)
        if center:
            entry["center"] = center
        results.append(entry)
        if len(results) >= max_elements:
            break

    return results


def _match_control(
    win: Any, element_name: str, control_type: Optional[str] = None
) -> Any:
    needle = element_name.strip().lower()
    if not needle:
        raise UIAError("Element name cannot be empty.")

    descendants = win.descendants()
    exact_match = None
    partial_match = None

    for ctrl in descendants:
        ctype = _safe_control_type(ctrl)
        if control_type and ctype.lower() != control_type.lower():
            continue
        name = _safe_text(ctrl).lower()
        auto_id = _safe_auto_id(ctrl).lower()
        if name == needle or auto_id == needle:
            exact_match = ctrl
            break
        if partial_match is None and (needle in name or (auto_id and needle in auto_id)):
            partial_match = ctrl

    match = exact_match or partial_match
    if match is None:
        raise UIAError(f"UI element '{element_name}' not found via UIA.")
    return match


def uia_find_and_click(
    element_name: str,
    control_type: Optional[str] = None,
    window_title: Optional[str] = None,
    desktop_factory: Callable[[], Any] = _default_desktop,
) -> Dict[str, Any]:
    """Find a UI element via pywinauto UIA and click/invoke it."""
    if _SENSITIVE_FIELD_RE.search(element_name):
        raise UIAError("Refused to interact with sensitive password/OTP/PIN element.")

    desktop = desktop_factory()
    win = _find_window(desktop, window_title)
    ctrl = _match_control(win, element_name, control_type=control_type)

    try:
        if hasattr(ctrl, "invoke") and _safe_control_type(ctrl) == "Button":
            try:
                ctrl.invoke()
            except Exception:
                ctrl.click_input()
        else:
            ctrl.click_input()
    except Exception as exc:
        raise UIAError(f"Found '{element_name}' but click failed: {exc}") from exc

    return {
        "ok": True,
        "method": "uia",
        "element": _safe_text(ctrl) or element_name,
        "control_type": _safe_control_type(ctrl),
        "window": _safe_text(win),
    }


def uia_find_and_type(
    element_name: str,
    text: str,
    window_title: Optional[str] = None,
    desktop_factory: Callable[[], Any] = _default_desktop,
) -> Dict[str, Any]:
    """Find an Edit/Document/input box via UIA and type text into it."""
    if _SENSITIVE_FIELD_RE.search(element_name) or _SENSITIVE_FIELD_RE.search(text):
        raise UIAError("Refused to type into password/OTP/PIN field.")

    desktop = desktop_factory()
    win = _find_window(desktop, window_title)

    ctrl = None
    for ctype in ("Edit", "ComboBox", "Document"):
        try:
            ctrl = _match_control(win, element_name, control_type=ctype)
            break
        except UIAError:
            continue
    if ctrl is None:
        raise UIAError(f"Text input '{element_name}' not found via UIA.")

    try:
        ctrl.set_focus()
        if hasattr(ctrl, "type_keys"):
            ctrl.type_keys(text, with_spaces=True, pause=0.01)
        elif hasattr(ctrl, "set_edit_text"):
            ctrl.set_edit_text(text)
        else:
            raise UIAError(f"Control '{element_name}' does not support text input.")
    except UIAError:
        raise
    except Exception as exc:
        raise UIAError(f"Failed to type into '{element_name}': {exc}") from exc

    return {
        "ok": True,
        "method": "uia",
        "element": _safe_text(ctrl) or element_name,
        "chars": len(text),
        "window": _safe_text(win),
    }


def uia_switch_window(
    app_or_title: str,
    desktop_factory: Callable[[], Any] = _default_desktop,
) -> Dict[str, Any]:
    """Bring an open window matching app_or_title to the foreground."""
    desktop = desktop_factory()
    win = _find_window(desktop, app_or_title)
    try:
        if hasattr(win, "restore"):
            try:
                win.restore()
            except Exception:
                pass
        win.set_focus()
    except Exception as exc:
        raise UIAError(f"Could not switch to '{app_or_title}': {exc}") from exc

    title = _safe_text(win)
    return {"ok": True, "method": "uia", "window": title}


def uia_close_window(
    app_or_title: str,
    desktop_factory: Callable[[], Any] = _default_desktop,
) -> Dict[str, Any]:
    """Close an open window matching app_or_title."""
    desktop = desktop_factory()
    win = _find_window(desktop, app_or_title)
    title = _safe_text(win)
    try:
        win.close()
    except Exception as exc:
        raise UIAError(f"Could not close '{app_or_title}': {exc}") from exc
    return {"ok": True, "method": "uia", "closed_window": title}
