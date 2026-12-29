"""Command Router: fast direct actions first, otherwise General Agent."""

from dataclasses import dataclass
import re
from typing import Callable, Optional, Dict

from src.context import ConversationContext
from src.launcher import is_open_command
from src.pc_tools import (
    ToolResult,
    tool_volume_media,
    tool_youtube_inpage_search,
    tool_youtube_play,
    tool_youtube_play_result,
)

_VOLUME_MEDIA_PATTERNS: Dict[str, re.Pattern[str]] = {
    "volume_up": re.compile(r"\b(volume\s*up|increase\s*volume|louder|awaz\s*badhao|awaaz\s*tez)\b", re.IGNORECASE),
    "volume_down": re.compile(r"\b(volume\s*down|decrease\s*volume|quieter|lower\s*volume|awaz\s*kam)\b", re.IGNORECASE),
    "mute": re.compile(r"\b(mute|unmute|silent|chup)\b", re.IGNORECASE),
    "play_pause": re.compile(r"\b(play\s*pause|pause\s*(?:music|video|song|media)|resume\s*(?:music|video|song|media))\b", re.IGNORECASE),
    "next_track": re.compile(r"\b(next\s*(?:song|track|music)|agla\s*gaana)\b", re.IGNORECASE),
    "prev_track": re.compile(r"\b(previous\s*(?:song|track|music)|prev\s*track|pichla\s*gaana)\b", re.IGNORECASE),
}

_YOUTUBE_RE = re.compile(r"\b(?:youtube|u\s*tube|utube|uitube|yt|tube)\b", re.IGNORECASE)
_INPAGE_SEARCH_RE = re.compile(r"\b(search|dhundo|khojo|find)\b", re.IGNORECASE)
_INPAGE_PLAY_RE = re.compile(
    r"\b((?:is|yeh|ye|this)\s*(?:gane|gaane|gaana|song|video)\s*(?:ko)?|(?:first|second|third|1st|2nd|3rd|pehla|dusra|teesra)\s*(?:song|gaana|gane|video)|choose\s*(?:kro|karo)|select\s*(?:kro|karo)|play\s*(?:kro|karo|it|this))\b",
    re.IGNORECASE,
)
_YT_NOISE_WORDS = {
    "open", "kholo", "khol", "youtube", "u", "tube", "utube", "uitube", "yt", "pe", "par", "on", "mein", "me",
    "play", "chalao", "chala", "baja", "search", "karo", "kr", "kro", "karke", "daal", "dale",
    "song", "gaana", "gane", "gaane", "video", "please", "zara", "and", "aur", "khud", "name", "ka", "hi",
    "dhundo", "khojo", "find",
}


@dataclass
class RouteDecision:
    """Result of local fast-path routing before falling back to Gemini/General Agent."""

    route: str  # "fast_open" | "fast_media" | "fast_youtube" | "fast_youtube_inpage_search" | "fast_youtube_play_result" | "ai_intent"
    media_action: Optional[str] = None
    query: Optional[str] = None
    index: int = 1


def _extract_result_index(command: str) -> int:
    lowered = command.lower()
    if any(w in lowered for w in ("second", "2nd", "dusra", "doosra")):
        return 2
    if any(w in lowered for w in ("third", "3rd", "teesra", "tisra")):
        return 3
    if any(w in lowered for w in ("fourth", "4th", "chautha")):
        return 4
    return 1


def extract_youtube_query(command: str) -> str:
    """Extract the song/video name from a YouTube voice command."""
    words = [w.strip(".,!?\"'") for w in command.split()]
    kept = [w for w in words if w and w.lower() not in _YT_NOISE_WORDS]
    return " ".join(kept)


def route_command_locally(
    command: str, context: Optional[ConversationContext] = None
) -> RouteDecision:
    """Check if a command can be handled by a fast direct local action."""
    clean = command.strip()
    on_youtube = bool(context and (context.last_app or "").lower() == "youtube")

    # Follow-up on already-open YouTube page: "yeh song play kro" / "search Pawan Singh song on YouTube"
    if on_youtube and _INPAGE_PLAY_RE.search(clean):
        return RouteDecision(route="fast_youtube_play_result", index=_extract_result_index(clean))

    if on_youtube and _INPAGE_SEARCH_RE.search(clean):
        yt_query = extract_youtube_query(clean)
        if yt_query:
            return RouteDecision(route="fast_youtube_inpage_search", query=yt_query)

    if _YOUTUBE_RE.search(clean):
        if _INPAGE_PLAY_RE.search(clean):
            return RouteDecision(route="fast_youtube_play_result", index=_extract_result_index(clean))
        yt_query = extract_youtube_query(clean)
        if yt_query:
            return RouteDecision(route="fast_youtube", query=yt_query)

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


def run_fast_youtube(
    query: str,
    yt_fn: Callable[[str], ToolResult] = tool_youtube_play,
) -> ToolResult:
    """Open YouTube and search for a song/video locally."""
    return yt_fn(query)


def run_fast_youtube_inpage_search(
    query: str,
    search_fn: Callable[[str], ToolResult] = tool_youtube_inpage_search,
) -> ToolResult:
    """Search inside the currently open YouTube page."""
    return search_fn(query)


def run_fast_youtube_play_result(
    index: int = 1,
    play_fn: Callable[..., ToolResult] = tool_youtube_play_result,
) -> ToolResult:
    """Click/play a video result on the open YouTube page."""
    return play_fn(index=index)
