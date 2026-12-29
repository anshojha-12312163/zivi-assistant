"""Command Router: fast direct actions first, otherwise General Agent."""

from dataclasses import dataclass
import re
from typing import Callable, Dict, Optional

from src.launcher import is_open_command
from src.pc_tools import ToolResult, tool_volume_media, tool_youtube_play

_VOLUME_MEDIA_PATTERNS: Dict[str, re.Pattern[str]] = {
    "volume_up": re.compile(r"\b(volume\s*up|increase\s*volume|louder|awaz\s*badhao|awaaz\s*tez)\b", re.IGNORECASE),
    "volume_down": re.compile(r"\b(volume\s*down|decrease\s*volume|quieter|lower\s*volume|awaz\s*kam)\b", re.IGNORECASE),
    "mute": re.compile(r"\b(mute|unmute|silent|chup)\b", re.IGNORECASE),
    "play_pause": re.compile(r"\b(play\s*pause|pause\s*(?:music|video|song|media)|resume\s*(?:music|video|song|media))\b", re.IGNORECASE),
    "next_track": re.compile(r"\b(next\s*(?:song|track|music)|agla\s*gaana)\b", re.IGNORECASE),
    "prev_track": re.compile(r"\b(previous\s*(?:song|track|music)|prev\s*track|pichla\s*gaana)\b", re.IGNORECASE),
}

_YOUTUBE_RE = re.compile(r"\b(?:youtube|u\s*tube|yt)\b", re.IGNORECASE)
_YT_NOISE_WORDS = {
    "open", "kholo", "khol", "youtube", "u", "tube", "yt", "pe", "par", "on", "mein", "me",
    "play", "chalao", "chala", "baja", "search", "karo", "kr", "kro", "karke", "daal", "dale",
    "song", "gaana", "video", "please", "zara", "and", "aur", "khud", "name", "ka",
}


@dataclass
class RouteDecision:
    """Result of local fast-path routing before falling back to Gemini/General Agent."""

    route: str  # "fast_open" | "fast_media" | "fast_youtube" | "ai_intent"
    media_action: Optional[str] = None
    query: Optional[str] = None


def extract_youtube_query(command: str) -> str:
    """Extract the song/video name from a YouTube voice command."""
    words = [w.strip(".,!?\"'") for w in command.split()]
    kept = [w for w in words if w and w.lower() not in _YT_NOISE_WORDS]
    return " ".join(kept)


def route_command_locally(command: str) -> RouteDecision:
    """Check if a command can be handled by a fast direct local action."""
    clean = command.strip()

    if _YOUTUBE_RE.search(clean):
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
