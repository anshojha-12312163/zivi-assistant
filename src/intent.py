"""Feature 2: Command understanding using the Gemini API (google-genai).

Note on privacy: When you click Plan, only your command text is sent
to the Gemini API to turn it into a structured intent.
"""

import json
import re
import time
from typing import Any, List, Literal, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from src.config import GEMINI_MODEL, get_env

ActionType = Literal[
    "whatsapp_send",
    "email_check",
    "job_match",
    "job_auto_apply",
    "git_auto_commit",
    "screen_control",
    "general_agent",
    "clarify",
    "blocked",
    "unknown",
]

# Local defense-in-depth safety keywords
_BLOCKED_PATTERNS = [
    r"\botp\b",
    r"\bpassword\b",
    r"\bcvv\b",
    r"\bpin\b",
    r"\bpay\b",
    r"\bpayment\b",
    r"\btransfer money\b",
    r"\bbulk\b",
    r"\bspam\b",
    r"\beveryone\b",
    r"\ball contacts\b",
    r"\bpowershell\b",
    r"\bcmd\.exe\b",
    r"\brm\s+-rf\b",
    r"\bformat\s+[a-z]:\b",
    r"\bregedit\b",
]

SYSTEM_INSTRUCTION = """You are Zivi, a friendly Windows voice assistant.
The user writes or speaks in English, Hindi, Hinglish, or Punjabi (in Roman or native Gurmukhi/Devanagari script).
Convert their command into a structured JSON intent.

Supported actions:
- whatsapp_send: Prepare WhatsApp message to ONE specific person (auto-opens chat, asks final approval before sending). Needs both 'recipient' and 'message'.
- email_check: Read recent Gmail emails, sort into job/important/other, and save reply drafts locally (safe, never sends).
- job_match: Compare job alerts with the user's PDF resume and save an honest cover letter draft (safe, user applies themselves).
- job_auto_apply: Check Gmail for job emails, score against resume PDF, draft cover letter, queue for approval, and notify user before applying.
- git_auto_commit: Inspect current project git changes, summarize what changed, and ask 1 approval before committing/pushing.
- general_agent: Any general Windows PC task (open/close/switch apps, click, type, shortcuts, scroll, browser navigation, search/create/move/rename/delete files, volume/media, or multi-step desktop workflows). Needs 'goal'.
- screen_control: Automate a purely visual screen task when explicitly requested. Needs 'goal'.
- clarify: Use this if recipient, file, target, or message is missing or unclear. Never guess! Ask in 'clarification_question' using the user's language.
- blocked: Use this if the user asks for payments, typing passwords/OTPs, solving CAPTCHAs, arbitrary shell commands, or bulk/spam messaging. Explain in 'blocked_reason' using the user's language.
- unknown: Use if the request doesn't fit any supported action.

Rules:
- Keep 'message' in the user's EXACT words (do not translate or rewrite what they want to send).
- Set 'reply_language' to 'en', 'hi', 'hinglish', or 'pa' matching the user's input.
- Set 'user_reply' to a short, friendly status message in the SAME language as the user.
- Never guess missing names, files, or targets.
"""


class CommandIntent(BaseModel):
    """Structured intent returned by Gemini."""

    action: ActionType = "unknown"
    recipient: Optional[str] = None
    message: Optional[str] = None
    goal: Optional[str] = None
    reply_language: str = "en"
    user_reply: str = ""
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    blocked_reason: Optional[str] = None
    steps: List[str] = Field(default_factory=list)


_APPROVAL_PHRASES = re.compile(
    r"^(haan\s*bhejo|haan|ha\s*bhejo|bhej\s*do|bhejo|yes\s*send|yes|approve|kar\s*do|ok\s*send|हाँ\s*भेजो|हाँ|ਹਾਂ\s*ਭੇਜੋ|ਹਾਂ)$",
    re.IGNORECASE,
)
_CANCEL_PHRASES = re.compile(
    r"^(nahi|no|cancel|mat\s*bhejo|ruko|band\s*karo|नहीं|ਨਹੀਂ)$",
    re.IGNORECASE,
)


def is_approval_phrase(text: str) -> bool:
    """Return True if the user spoke/typed an approval phrase like 'haan bhejo'."""
    return bool(_APPROVAL_PHRASES.match(text.strip()))


def is_cancel_phrase(text: str) -> bool:
    """Return True if the user spoke/typed a cancellation phrase."""
    return bool(_CANCEL_PHRASES.match(text.strip()))


class IntentError(Exception):
    """Raised when Gemini intent parsing fails or API key is missing."""


def _check_local_safety(command: str) -> Optional[str]:
    """Return a block reason if command matches high-risk local safety rules."""
    lowered = command.lower()
    for pattern in _BLOCKED_PATTERNS:
        if re.search(pattern, lowered):
            return (
                "Blocked by safety rules: Mini Skydive never handles payments, "
                "passwords, OTPs, or bulk/spam messaging."
            )
    return None


def parse_intent(command: str, client: Optional[Any] = None) -> CommandIntent:
    """Turn a natural-language command into a structured CommandIntent."""
    clean_cmd = command.strip()
    if not clean_cmd:
        return CommandIntent(
            action="clarify",
            needs_clarification=True,
            clarification_question="Please type or speak a command first.",
        )

    # 1. Local safety check before calling any external API
    blocked_reason = _check_local_safety(clean_cmd)
    if blocked_reason:
        return CommandIntent(action="blocked", blocked_reason=blocked_reason)

    # 2. Initialize Gemini client if not injected (for tests)
    if client is None:
        api_key = get_env("GEMINI_API_KEY")
        if not api_key or api_key == "your_gemini_api_key_here":
            raise IntentError(
                "GEMINI_API_KEY is missing. Copy .env.example to .env and add your key."
            )
        client = genai.Client(api_key=api_key)

    # 3. Call Gemini with structured JSON output (retry once on transient 503/overload)
    response = None
    last_exc: Optional[Exception] = None
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=clean_cmd,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    temperature=0.1,
                    response_mime_type="application/json",
                    response_schema=CommandIntent,
                ),
            )
            break
        except Exception as exc:
            last_exc = exc
            if attempt == 0 and ("503" in str(exc) or "UNAVAILABLE" in str(exc)):
                time.sleep(0.8)
                continue
            raise IntentError(
                "Gemini is temporarily busy or unreachable. Please try again in a moment."
            ) from exc
    if response is None and last_exc is not None:
        raise IntentError("Could not connect to Gemini right now.") from last_exc

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        raise IntentError("Zivi got an empty reply from AI. Please try again.")

    try:
        data = json.loads(raw_text)
        intent = CommandIntent.model_validate(data)
    except Exception as exc:
        raise IntentError("Zivi could not understand the AI reply. Please try saying it simpler.") from exc

    # 4. Extra guard: WhatsApp must have both recipient and message
    if intent.action == "whatsapp_send" and (not intent.recipient or not intent.message):
        return CommandIntent(
            action="clarify",
            recipient=intent.recipient,
            message=intent.message,
            needs_clarification=True,
            clarification_question=(
                "WhatsApp bhejne ke liye mujhe recipient ka naam aur exact message dono chahiye. "
                "Kripya dono batayein."
            ),
        )

    return intent
