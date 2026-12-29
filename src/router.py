"""Command Router: fast direct actions first, otherwise General Agent."""

from dataclasses import dataclass
import re
from typing import Any, Callable, Dict, Optional

from src.launcher import is_open_command
from src.pc_tools import ToolResult, tool_volume_media

_VOLUME_MEDIA_PATTERNS: Dict[str, re.Pattern[str]] = {
    "volume_up": re.compile(r"\b(volume\s*up|increase\s*volume|louder|awaz\s*badhao|awaaz\s*tez)\b", re.IGNORECASE),
    "volume_down": re.compile(r"\b(volume\s*down|decrease\s*volume|quieter|lower\s*volume|awaz\s*kam)\b", re.IGNORECASE),
    "mute": re.compile(r"\b(mute|unmute|silent|chup)\b", re.IGNORECASE),
    "play_pause": re.compile(r"\b(play\s*pause|pause\s*(?:music|video|song|media)|resume\s*(?:music|video|song|media))\b", re.IGNORECASE),
    "next_track": re.compile(r"\b(next\s*(?:song|track|music)|agla\s*gaana)\b", re.IGNORECASE),
    "prev_track": re.compile(r"\b(previous\s*(?:song|track|music)|prev\s*track|pichla\s*gaana)\b", re.IGNORECASE),
}


@dataclass
class RouteDecision:
    """Result of local fast-path routing before falling back to Gemini/General Agent."""

    route: str  # "fast_open" | "fast_media" | "ai_intent"
    media_action: Optional[str] = None


def route_command_locally(command: str) -> RouteDecision:
    """Check if a command can be handled by a fast direct local action."""
    clean = command.strip()
    for action, pattern in _VOLUME_MEDIA_PATTERNS.items():
        if pattern.search(clean):
            return RouteDecision(route="fast_media", media_action=action)

    if is_open_command(clean):
        return RouteDecision(route="fast_open")

    return RouteDecision(route="ai_intent")


def run_fast_media(
    action: str,
    media_fn: Callable[[str], ToolResult] = tool_volume_media,
) -> ToolResult:
    """Execute a fast local volume/media command."""
    return media_fn(action)
