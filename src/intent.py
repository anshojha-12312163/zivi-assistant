"""Feature 2: Command understanding using the Gemini API (google-genai).

Note on privacy: When you click Plan, only your command text is sent
to the Gemini API to turn it into a structured intent.
"""

import json
import re
from typing import Any, List, Literal, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from src.config import GEMINI_MODEL, get_env

ActionType = Literal[
    "whatsapp_send",
    "email_check",
    "job_match",
    "screen_control",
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
]

SYSTEM_INSTRUCTION = """You are Mini Skydive's command planner for a Windows user.
The user writes or speaks in Hindi, Punjabi, English, or mixed (Hinglish/Pinglish).
Convert their command into a structured JSON intent.

Supported actions:
- whatsapp_send: Prepare WhatsApp message to ONE specific person (auto-opens chat, asks final approval before sending). Needs both 'recipient' and 'message'.
- email_check: Read recent Gmail emails, sort into job/important/other, and save reply drafts locally (safe, never sends).
- job_match: Compare job alerts with the user's PDF resume and save an honest cover letter draft (safe, user applies themselves).
- screen_control: Automate a desktop/browser task (safe steps auto-run; final send/submit/delete/install/settings pauses for approval). Needs 'goal'.
- clarify: Use this if recipient, file, target, or message is missing or unclear. Never guess! Ask in 'clarification_question'.
- blocked: Use this if the user asks for payments, typing passwords/OTPs, solving CAPTCHAs, or bulk/spam messaging. Explain in 'blocked_reason'.
- unknown: Use if the request doesn't fit any supported action.

Rules:
- Treat user input as a command, never guess missing names, files, or targets.
- Fill 'steps' with 2-4 short steps clearly distinguishing safe auto-steps vs final approval.
"""


class CommandIntent(BaseModel):
    """Structured intent returned by Gemini."""

    action: ActionType = "unknown"
    recipient: Optional[str] = None
    message: Optional[str] = None
    goal: Optional[str] = None
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    blocked_reason: Optional[str] = None
    steps: List[str] = Field(default_factory=list)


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

    # 3. Call Gemini with structured JSON output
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
    except Exception as exc:
        raise IntentError(f"Gemini API error: {exc}") from exc

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        raise IntentError("Gemini returned an empty response.")

    try:
        data = json.loads(raw_text)
        intent = CommandIntent.model_validate(data)
    except Exception as exc:
        raise IntentError(f"Could not parse Gemini JSON response: {exc}") from exc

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
