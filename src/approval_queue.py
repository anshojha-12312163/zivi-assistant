"""Feature 7: Approval Queue for scheduled checks and deferred approvals."""

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, Field

from src.config import DATA_DIR, ensure_local_dirs
from src.email_helper import EmailItem, classify_and_draft_email, fetch_recent_emails

QUEUE_PATH = DATA_DIR / "queue.json"
QueueStatus = Literal["pending", "approved", "rejected"]


class QueueItem(BaseModel):
    """One pending action saved for later user approval."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    created_at: str = Field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    action_type: str
    summary: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    status: QueueStatus = "pending"


def load_queue(path: Path = QUEUE_PATH) -> List[QueueItem]:
    """Load all queue items from data/queue.json."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [QueueItem.model_validate(item) for item in raw]
    except Exception:
        return []


def save_queue(items: List[QueueItem], path: Path = QUEUE_PATH) -> None:
    """Persist queue items to data/queue.json."""
    ensure_local_dirs()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = [item.model_dump() for item in items]
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def add_pending_action(
    action_type: str,
    summary: str,
    payload: Optional[Dict[str, Any]] = None,
    path: Path = QUEUE_PATH,
) -> QueueItem:
    """Add a new pending action to the approval queue."""
    items = load_queue(path)
    new_item = QueueItem(
        action_type=action_type,
        summary=summary,
        payload=payload or {},
    )
    items.append(new_item)
    save_queue(items, path)
    return new_item


def list_pending(path: Path = QUEUE_PATH) -> List[QueueItem]:
    """Return only items still waiting for user decision."""
    return [item for item in load_queue(path) if item.status == "pending"]


def resolve_action(
    item_id: str,
    decision: Literal["approved", "rejected"],
    path: Path = QUEUE_PATH,
) -> Optional[QueueItem]:
    """Mark a queued item as approved or rejected."""
    items = load_queue(path)
    updated: Optional[QueueItem] = None
    for item in items:
        if item.id == item_id:
            item.status = decision
            updated = item
            break
    if updated is not None:
        save_queue(items, path)
    return updated


def run_scheduled_email_check(
    limit: int = 3,
    queue_path: Path = QUEUE_PATH,
    fetch_fn: Callable[[int], List[EmailItem]] = fetch_recent_emails,
    classify_fn: Callable[[EmailItem], EmailItem] = classify_and_draft_email,
) -> List[QueueItem]:
    """Fetch recent emails and save job/important drafts into the approval queue."""
    emails = fetch_fn(limit)
    added: List[QueueItem] = []
    for item in emails:
        analyzed = classify_fn(item)
        if analyzed.category in ("job", "important"):
            summary = f"[{analyzed.category.upper()}] {analyzed.subject} (from {analyzed.sender})"
            q_item = add_pending_action(
                action_type="email_draft" if analyzed.category == "important" else "job_alert",
                summary=summary,
                payload={
                    "sender": analyzed.sender,
                    "subject": analyzed.subject,
                    "body_preview": analyzed.body_preview,
                    "draft_reply": analyzed.draft_reply,
                },
                path=queue_path,
            )
            added.append(q_item)
    return added
