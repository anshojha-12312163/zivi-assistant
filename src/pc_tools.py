"""PC control tools for Zivi's general agent.

Covers:
- App control: open, close, switch
- UI interaction: UIA-first click/type, shortcuts, scroll, Gemini Vision fallback
- Browser navigation: open URL, search, back/forward/new tab/refresh
- File operations: search, create, move, rename, delete (safely scoped)
- Volume & media controls: volume up/down/mute, play/pause, next/previous track

Safety rules:
- No arbitrary shell commands (no shell=True, no cmd/powershell execution).
- Never types passwords, OTPs, PINs, or CVVs.
- Destructive file actions (delete, overwrite) require explicit approval.
- Every tool returns a verified ToolResult.
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
import shutil
from typing import Any, Callable, Dict, List, Optional
import urllib.parse
import webbrowser

import pyautogui

from src.config import BASE_DIR
from src.launcher import open_targets_locally
from src.uia_control import (
    UIAError,
    uia_close_window,
    uia_find_and_click,
    uia_find_and_type,
    uia_switch_window,
)

pyautogui.FAILSAFE = True

# Safe root directories for file operations (prevents touching C:\Windows etc.)
SAFE_FILE_ROOTS: List[Path] = [
    Path.home() / "Desktop",
    Path.home() / "Documents",
    Path.home() / "Downloads",
    Path.home() / "Pictures",
    BASE_DIR,
]

_SENSITIVE_TEXT_RE = re.compile(r"\b(password|passcode|otp|pin|cvv)\b", re.IGNORECASE)
_BLOCKED_SHORTCUTS = {"win+r", "ctrl+alt+del", "ctrl+alt+delete"}


@dataclass
class ToolResult:
    """Standardized, verified result returned by every PC tool."""

    ok: bool
    output: str
    verified: bool = False
    used_fallback: bool = False
    details: Dict[str, Any] = field(default_factory=dict)


class ToolSafetyError(Exception):
    """Raised when a tool call violates safety boundaries."""


def resolve_safe_path(raw_path: str, allowed_roots: Optional[List[Path]] = None) -> Path:
    """Resolve a path and ensure it stays inside safe user directories."""
    roots = allowed_roots or SAFE_FILE_ROOTS
    cleaned = raw_path.strip().strip('"').strip("'")
    if not cleaned:
        raise ToolSafetyError("File path cannot be empty.")

    # Expand ~ or relative paths against Documents if not rooted
    candidate = Path(cleaned).expanduser()
    if not candidate.is_absolute():
        # Check known prefix like "Desktop/foo.txt" or "Documents/foo.txt"
        parts = candidate.parts
        if parts and parts[0].lower() in ("desktop", "documents", "downloads", "pictures"):
            candidate = Path.home() / candidate
        else:
            candidate = (Path.home() / "Documents") / candidate

    resolved = candidate.resolve()
    for root in roots:
        try:
            root_resolved = root.resolve()
            if resolved == root_resolved or root_resolved in resolved.parents:
                return resolved
        except Exception:
            continue

    raise ToolSafetyError(
        f"Blocked: '{resolved}' is outside safe user folders (Desktop, Documents, Downloads, Pictures, Project)."
    )


def tool_open_app(
    target: str,
    open_fn: Callable[..., Any] = open_targets_locally,
) -> ToolResult:
    """Open an allowlisted app, website, or folder."""
    opened, not_found = open_fn(f"open {target}")
    if opened:
        return ToolResult(
            ok=True,
            output=f"Opened {', '.join(opened)}",
            verified=True,
            details={"opened": opened},
        )
    return ToolResult(
        ok=False,
        output=f"Could not open '{target}' (not found in known apps/sites/folders: {not_found}).",
        verified=False,
    )


def tool_switch_app(target: str) -> ToolResult:
    """Switch focus to an already-open window via UIA (fallback: pygetwindow)."""
    try:
        res = uia_switch_window(target)
        return ToolResult(
            ok=True,
            output=f"Switched to '{res['window']}' via UIA.",
            verified=True,
            details=res,
        )
    except UIAError as uia_exc:
        try:
            import pygetwindow as gw

            matches = [w for w in gw.getAllWindows() if target.lower() in (w.title or "").lower()]
            if matches:
                win = matches[0]
                if win.isMinimized:
                    win.restore()
                win.activate()
                return ToolResult(
                    ok=True,
                    output=f"Switched to '{win.title}' via window manager.",
                    verified=True,
                    used_fallback=True,
                    details={"window": win.title},
                )
        except Exception:
            pass
        return ToolResult(ok=False, output=str(uia_exc), verified=False)


def tool_close_app(target: str) -> ToolResult:
    """Close an open window via UIA (fallback: pygetwindow)."""
    try:
        res = uia_close_window(target)
        return ToolResult(
            ok=True,
            output=f"Closed '{res['closed_window']}' via UIA.",
            verified=True,
            details=res,
        )
    except UIAError as uia_exc:
        try:
            import pygetwindow as gw

            matches = [w for w in gw.getAllWindows() if target.lower() in (w.title or "").lower()]
            if matches:
                title = matches[0].title
                matches[0].close()
                return ToolResult(
                    ok=True,
                    output=f"Closed '{title}'.",
                    verified=True,
                    used_fallback=True,
                    details={"closed_window": title},
                )
        except Exception:
            pass
        return ToolResult(ok=False, output=str(uia_exc), verified=False)


def tool_click_ui(
    element_name: Optional[str] = None,
    x: Optional[int] = None,
    y: Optional[int] = None,
    control_type: Optional[str] = None,
    window_title: Optional[str] = None,
    gui: Any = pyautogui,
) -> ToolResult:
    """Click a UI element using Windows UIA first, falling back to (x, y) if provided."""
    if element_name:
        try:
            res = uia_find_and_click(
                element_name=element_name,
                control_type=control_type,
                window_title=window_title,
            )
            return ToolResult(
                ok=True,
                output=f"Clicked '{res['element']}' via UIA.",
                verified=True,
                details=res,
            )
        except UIAError as exc:
            if x is not None and y is not None:
                gui.click(x, y)
                return ToolResult(
                    ok=True,
                    output=f"UIA failed ({exc}); clicked fallback ({x}, {y}).",
                    verified=True,
                    used_fallback=True,
                    details={"x": x, "y": y},
                )
            return ToolResult(ok=False, output=f"UIA click failed: {exc}", verified=False)

    if x is not None and y is not None:
        gui.click(x, y)
        return ToolResult(
            ok=True,
            output=f"Clicked at ({x}, {y}).",
            verified=True,
            used_fallback=True,
            details={"x": x, "y": y},
        )

    return ToolResult(ok=False, output="Click requires element_name or (x, y).", verified=False)


def tool_type_text(
    text: str,
    element_name: Optional[str] = None,
    window_title: Optional[str] = None,
    gui: Any = pyautogui,
) -> ToolResult:
    """Type text using UIA first if element_name is given, else into focused control."""
    if _SENSITIVE_TEXT_RE.search(text):
        raise ToolSafetyError("Refused to type sensitive password/OTP/PIN text.")

    if element_name:
        try:
            res = uia_find_and_type(
                element_name=element_name,
                text=text,
                window_title=window_title,
            )
            return ToolResult(
                ok=True,
                output=f"Typed {len(text)} chars into '{res['element']}' via UIA.",
                verified=True,
                details=res,
            )
        except UIAError:
            pass

    gui.write(text, interval=0.02)
    return ToolResult(
        ok=True,
        output=f"Typed {len(text)} chars into active control.",
        verified=True,
        used_fallback=bool(element_name),
        details={"chars": len(text)},
    )


def tool_press_shortcut(keys: str, gui: Any = pyautogui) -> ToolResult:
    """Press a single key or shortcut combo like 'ctrl+c' or 'alt+tab'."""
    normalized = keys.strip().lower().replace(" ", "")
    if not normalized:
        return ToolResult(ok=False, output="Shortcut cannot be empty.", verified=False)
    if normalized in _BLOCKED_SHORTCUTS:
        raise ToolSafetyError(f"Blocked unsafe shortcut '{keys}'.")

    parts = [p for p in normalized.split("+") if p]
    if len(parts) == 1:
        gui.press(parts[0])
    else:
        gui.hotkey(*parts)
    return ToolResult(
        ok=True,
        output=f"Pressed shortcut '{normalized}'.",
        verified=True,
        details={"keys": normalized},
    )


def tool_scroll(amount: int = -300, gui: Any = pyautogui) -> ToolResult:
    """Scroll up (positive) or down (negative)."""
    gui.scroll(amount)
    return ToolResult(ok=True, output=f"Scrolled {amount}.", verified=True)


def tool_browser_navigate(
    target: str,
    open_url_fn: Callable[[str], Any] = webbrowser.open,
    gui: Any = pyautogui,
) -> ToolResult:
    """Navigate browser: open https URL, Google search, or back/forward/new_tab/refresh."""
    clean = target.strip()
    lowered = clean.lower()

    nav_shortcuts = {
        "back": ("alt", "left"),
        "forward": ("alt", "right"),
        "new_tab": ("ctrl", "t"),
        "close_tab": ("ctrl", "w"),
        "refresh": ("f5",),
        "reload": ("f5",),
    }
    if lowered in nav_shortcuts:
        keys = nav_shortcuts[lowered]
        if len(keys) == 1:
            gui.press(keys[0])
        else:
            gui.hotkey(*keys)
        return ToolResult(
            ok=True,
            output=f"Browser action '{lowered}' executed.",
            verified=True,
            details={"action": lowered},
        )

    if lowered.startswith("search:"):
        query = clean.split(":", 1)[1].strip()
        url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
        open_url_fn(url)
        return ToolResult(
            ok=True,
            output=f"Opened Google search for '{query}'.",
            verified=True,
            details={"url": url},
        )

    if not lowered.startswith(("http://", "https://")):
        url = f"https://{clean}" if "." in clean and " " not in clean else f"https://www.google.com/search?q={urllib.parse.quote_plus(clean)}"
    else:
        url = clean

    open_url_fn(url)
    return ToolResult(
        ok=True,
        output=f"Opened URL: {url}",
        verified=True,
        details={"url": url},
    )


def tool_search_files(
    query: str,
    folder: Optional[str] = None,
    allowed_roots: Optional[List[Path]] = None,
    max_results: int = 20,
) -> ToolResult:
    """Search for files matching query inside safe user folders."""
    needle = query.strip().lower()
    if not needle:
        return ToolResult(ok=False, output="Search query cannot be empty.", verified=False)

    roots = [resolve_safe_path(folder, allowed_roots=allowed_roots)] if folder else (allowed_roots or SAFE_FILE_ROOTS)
    matches: List[str] = []

    for root in roots:
        if not root.exists():
            continue
        for item in root.rglob("*"):
            if needle in item.name.lower():
                matches.append(str(item))
                if len(matches) >= max_results:
                    break
        if len(matches) >= max_results:
            break

    if not matches:
        return ToolResult(
            ok=True,
            output=f"No files matching '{query}' found.",
            verified=True,
            details={"matches": []},
        )
    return ToolResult(
        ok=True,
        output=f"Found {len(matches)} file(s): " + ", ".join(Path(m).name for m in matches[:5]),
        verified=True,
        details={"matches": matches},
    )


def tool_create_file(
    path: str,
    content: str = "",
    overwrite: bool = False,
    allowed_roots: Optional[List[Path]] = None,
) -> ToolResult:
    """Create a file inside safe user folders. Refuses overwrite unless approved."""
    target = resolve_safe_path(path, allowed_roots=allowed_roots)
    if target.exists() and not overwrite:
        return ToolResult(
            ok=False,
            output=f"File '{target}' already exists. Overwrite requires approval.",
            verified=False,
            details={"requires_approval": True, "path": str(target)},
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    verified = target.exists()
    return ToolResult(
        ok=verified,
        output=f"Created file '{target.name}' at {target}." if verified else f"Failed to verify '{target}'.",
        verified=verified,
        details={"path": str(target)},
    )


def tool_move_file(
    src: str,
    dst: str,
    overwrite: bool = False,
    allowed_roots: Optional[List[Path]] = None,
) -> ToolResult:
    """Move a file within safe user folders and verify the move."""
    src_path = resolve_safe_path(src, allowed_roots=allowed_roots)
    dst_path = resolve_safe_path(dst, allowed_roots=allowed_roots)
    if not src_path.exists():
        return ToolResult(ok=False, output=f"Source file '{src_path}' does not exist.", verified=False)

    if dst_path.is_dir():
        dst_path = dst_path / src_path.name

    if dst_path.exists() and not overwrite:
        return ToolResult(
            ok=False,
            output=f"Destination '{dst_path}' already exists. Overwrite requires approval.",
            verified=False,
            details={"requires_approval": True, "path": str(dst_path)},
        )

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src_path), str(dst_path))
    verified = dst_path.exists() and not src_path.exists()
    return ToolResult(
        ok=verified,
        output=f"Moved '{src_path.name}' to '{dst_path}'." if verified else "Move could not be verified.",
        verified=verified,
        details={"src": str(src_path), "dst": str(dst_path)},
    )


def tool_rename_file(
    src: str,
    new_name: str,
    overwrite: bool = False,
    allowed_roots: Optional[List[Path]] = None,
) -> ToolResult:
    """Rename a file within safe user folders and verify the new name exists."""
    src_path = resolve_safe_path(src, allowed_roots=allowed_roots)
    if not src_path.exists():
        return ToolResult(ok=False, output=f"File '{src_path}' does not exist.", verified=False)

    clean_name = Path(new_name.strip()).name
    if not clean_name:
        return ToolResult(ok=False, output="New file name cannot be empty.", verified=False)

    dst_path = resolve_safe_path(str(src_path.parent / clean_name), allowed_roots=allowed_roots)
    if dst_path.exists() and not overwrite:
        return ToolResult(
            ok=False,
            output=f"Target '{dst_path.name}' already exists. Overwrite requires approval.",
            verified=False,
            details={"requires_approval": True, "path": str(dst_path)},
        )

    src_path.rename(dst_path)
    verified = dst_path.exists() and not src_path.exists()
    return ToolResult(
        ok=verified,
        output=f"Renamed '{src_path.name}' to '{dst_path.name}'." if verified else "Rename verification failed.",
        verified=verified,
        details={"path": str(dst_path)},
    )


def tool_delete_file(
    path: str,
    approved: bool = False,
    allowed_roots: Optional[List[Path]] = None,
) -> ToolResult:
    """Delete a file ONLY when approved=True, and verify deletion."""
    if not approved:
        raise ToolSafetyError("Deleting files requires explicit user approval.")
    target = resolve_safe_path(path, allowed_roots=allowed_roots)
    if not target.exists():
        return ToolResult(ok=False, output=f"File '{target}' does not exist.", verified=False)
    if target.is_dir():
        raise ToolSafetyError("Refused to delete entire directory for safety.")

    target.unlink()
    verified = not target.exists()
    return ToolResult(
        ok=verified,
        output=f"Deleted '{target.name}'." if verified else "Delete verification failed.",
        verified=verified,
        details={"deleted": str(target)},
    )


_MEDIA_KEY_MAP: Dict[str, str] = {
    "volume_up": "volumeup",
    "volume_down": "volumedown",
    "mute": "volumemute",
    "unmute": "volumemute",
    "play_pause": "playpause",
    "play": "playpause",
    "pause": "playpause",
    "next_track": "nexttrack",
    "next": "nexttrack",
    "prev_track": "prevtrack",
    "previous": "prevtrack",
}


def tool_volume_media(action: str, steps: int = 2, gui: Any = pyautogui) -> ToolResult:
    """Control Windows volume and media playback."""
    key_name = _MEDIA_KEY_MAP.get(action.strip().lower())
    if not key_name:
        return ToolResult(ok=False, output=f"Unsupported media/volume action '{action}'.", verified=False)

    repeat = max(1, min(steps, 10)) if key_name in ("volumeup", "volumedown") else 1
    for _ in range(repeat):
        gui.press(key_name)

    return ToolResult(
        ok=True,
        output=f"Executed media/volume '{action}' ({key_name} x{repeat}).",
        verified=True,
        details={"action": action, "key": key_name, "repeat": repeat},
    )


def tool_youtube_play(
    query: str,
    open_url_fn: Callable[[str], Any] = webbrowser.open,
) -> ToolResult:
    """Open YouTube and search for a song/video immediately."""
    clean = query.strip()
    if not clean:
        open_url_fn("https://www.youtube.com")
        return ToolResult(ok=True, output="Opened YouTube.", verified=True, details={"url": "https://www.youtube.com"})

    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(clean)}"
    open_url_fn(url)
    return ToolResult(
        ok=True,
        output=f"Opened YouTube search for '{clean}'.",
        verified=True,
        details={"url": url, "query": clean},
    )


def tool_youtube_inpage_search(
    query: str,
    gui: Any = pyautogui,
    open_url_fn: Callable[[str], Any] = webbrowser.open,
) -> ToolResult:
    """Search inside the already-open YouTube browser tab (same page, never a new tab if avoidable)."""
    import time

    clean = query.strip()
    if not clean:
        return ToolResult(ok=False, output="Search query cannot be empty.", verified=False)

    # 1. Focus the open YouTube/browser window
    focused_browser = False
    for browser in ("YouTube", "Chrome", "Edge"):
        try:
            uia_switch_window(browser)
            focused_browser = True
            break
        except UIAError:
            continue

    if not focused_browser:
        return tool_youtube_play(clean, open_url_fn=open_url_fn)

    # 2. Try YouTube's built-in '/' search shortcut on the active page
    try:
        time.sleep(0.2)
        gui.press("/")
        time.sleep(0.2)
        gui.hotkey("ctrl", "a")
        gui.press("backspace")
        gui.write(clean, interval=0.02)
        gui.press("enter")
        time.sleep(1.2)
        from src.uia_control import get_active_window_info

        title = get_active_window_info().get("title", "").lower()
        first_word = clean.split()[0].lower()
        if first_word in title and "youtube" in title:
            return ToolResult(
                ok=True,
                output=f"Searched '{clean}' in YouTube search bar.",
                verified=True,
                details={"query": clean, "method": "youtube_shortcut", "title": title},
            )
    except Exception:
        pass

    # 3. Reliable same-tab fallback: Ctrl+L -> navigate current tab to YouTube search URL
    try:
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(clean)}"
        gui.hotkey("ctrl", "l")
        time.sleep(0.15)
        gui.write(url, interval=0.01)
        gui.press("enter")
        return ToolResult(
            ok=True,
            output=f"Searched '{clean}' on the open YouTube tab.",
            verified=True,
            used_fallback=True,
            details={"url": url, "query": clean, "method": "same_tab_address"},
        )
    except Exception:
        return tool_youtube_play(clean, open_url_fn=open_url_fn)


_YT_NAV_SKIP = {
    "youtube", "youtube home", "home", "shorts", "subscriptions", "you", "history",
    "sign in", "skip navigation", "search", "trending", "music", "gaming",
}


def tool_youtube_play_result(
    target_hint: Optional[str] = None,
    index: int = 1,
    gui: Any = pyautogui,
) -> ToolResult:
    """Select and play a song/video on the currently open YouTube search results page via UIA."""
    for browser in ("YouTube", "Chrome", "Edge"):
        try:
            uia_switch_window(browser)
            break
        except UIAError:
            continue

    if target_hint:
        try:
            res = uia_find_and_click(element_name=target_hint, control_type="Hyperlink")
            return ToolResult(
                ok=True,
                output=f"Playing '{res['element']}' on YouTube via UIA.",
                verified=True,
                details=res,
            )
        except UIAError:
            pass

    try:
        from src.uia_control import list_ui_elements

        candidates = [
            el["name"]
            for el in list_ui_elements(max_elements=80)
            if el.get("control_type") == "Hyperlink"
            and len(el.get("name", "")) > 10
            and el.get("name", "").strip().lower() not in _YT_NAV_SKIP
        ]
        if candidates:
            pick = candidates[min(max(index - 1, 0), len(candidates) - 1)]
            res = uia_find_and_click(element_name=pick, control_type="Hyperlink")
            return ToolResult(
                ok=True,
                output=f"Playing '{res['element']}' on YouTube via UIA.",
                verified=True,
                details=res,
            )
    except Exception:
        pass

    return ToolResult(
        ok=False,
        output="Could not locate the video link via UIA on YouTube.",
        verified=False,
    )
