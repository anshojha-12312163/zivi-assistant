"""Follow-up command memory ('usme', 'isko', recent files, URLs, and turns)."""

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Tuple


@dataclass
class ConversationContext:
    """Remembers recent app, contact, file, URL, and turn history for natural follow-ups."""

    last_app: Optional[str] = None
    last_contact: Optional[str] = None
    last_file: Optional[str] = None
    last_url: Optional[str] = None
    last_goal: Optional[str] = None
    last_language: str = "en"
    history: List[Dict[str, str]] = field(default_factory=list)

    def record_turn(self, command: str, outcome: str) -> None:
        """Record a command and its outcome (kept bounded to last 8 turns)."""
        self.history.append({"command": command, "outcome": outcome})
        if len(self.history) > 8:
            self.history = self.history[-8:]

    def summary(self) -> str:
        """Return a concise text summary of current context for the general agent."""
        parts: List[str] = []
        if self.last_app:
            parts.append(f"last_app={self.last_app}")
        if self.last_contact:
            parts.append(f"last_contact={self.last_contact}")
        if self.last_file:
            parts.append(f"last_file={self.last_file}")
        if self.last_url:
            parts.append(f"last_url={self.last_url}")
        if self.last_goal:
            parts.append(f"last_goal={self.last_goal}")
        if self.history:
            recent = "; ".join(f"{h['command']} -> {h['outcome']}" for h in self.history[-3:])
            parts.append(f"recent_turns=[{recent}]")
        return ", ".join(parts) if parts else "none"


_APP_PRONOUNS = re.compile(
    r"\b(usme|us mein|usmein|isme|is mein|ismein|उसमें|इसमें|ਓਸ ਵਿੱਚ)\b",
    re.IGNORECASE,
)
_CONTACT_PRONOUNS = re.compile(
    r"\b(isko|use|unhe|usko|unko|इसको|उसे|उसको|ਇਸਨੂੰ|ਉਸਨੂੰ)\b",
    re.IGNORECASE,
)
_FILE_PRONOUNS = re.compile(
    r"\b(us file|is file|that file|the file|usko rename|usko move)\b",
    re.IGNORECASE,
)


def resolve_follow_up(
    command: str, ctx: ConversationContext
) -> Tuple[str, Optional[str]]:
    """Replace 'usme'/'isko'/file references with remembered context.

    Returns (resolved_command, clarification_question_if_unclear).
    Never guesses when memory is empty!
    """
    resolved = command.strip()

    if _APP_PRONOUNS.search(resolved):
        if not ctx.last_app:
            return resolved, "Kis app mein? (Which app? Please name it — I won't guess.)"
        resolved = _APP_PRONOUNS.sub(ctx.last_app, resolved)

    if _CONTACT_PRONOUNS.search(resolved):
        if not ctx.last_contact:
            return resolved, "Kisko? (Which contact? Please say the exact name — I won't guess.)"
        resolved = _CONTACT_PRONOUNS.sub(ctx.last_contact, resolved)

    if _FILE_PRONOUNS.search(resolved) and ctx.last_file:
        resolved = re.sub(
            r"\b(us file|is file|that file|the file)\b",
            ctx.last_file,
            resolved,
            flags=re.IGNORECASE,
        )

    return resolved, None
