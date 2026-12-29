"""Safe Git / Project Automation Helper (1-approval before commit/push).

Never executes arbitrary shell commands: only fixed, read-only git inspection
and explicit user-approved git add/commit/push via subprocess(..., shell=False).
"""

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import List, Optional

from src.config import BASE_DIR


@dataclass
class GitChangeSummary:
    """Summary of pending workspace changes for user approval."""

    branch: str
    changed_files: List[str]
    diff_stat: str
    suggested_message: str


class DevHelperError(Exception):
    """Raised when git inspection or commit fails."""


def _run_git(args: List[str], cwd: Path) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        shell=False,
    )
    if res.returncode != 0:
        raise DevHelperError((res.stderr or res.stdout or "Git command failed").strip())
    return res.stdout.strip()


def inspect_git_changes(repo_dir: Optional[Path] = None) -> GitChangeSummary:
    """Inspect current git branch, changed files, and diff summary (read-only, safe)."""
    cwd = repo_dir or BASE_DIR
    branch = _run_git(["branch", "--show-current"], cwd) or "main"
    status_out = _run_git(["status", "--short"], cwd)
    changed_files = [line.strip() for line in status_out.splitlines() if line.strip()]
    if not changed_files:
        raise DevHelperError("No uncommitted changes found in this project.")

    diff_stat = _run_git(["diff", "--stat"], cwd) or f"{len(changed_files)} file(s) changed"
    file_names = [line.split()[-1] for line in changed_files[:4]]
    suggested = f"chore: update {', '.join(file_names)}"
    return GitChangeSummary(
        branch=branch,
        changed_files=changed_files,
        diff_stat=diff_stat,
        suggested_message=suggested,
    )


def commit_and_push_changes(
    commit_message: str,
    approved: bool = False,
    push: bool = False,
    repo_dir: Optional[Path] = None,
) -> str:
    """Stage, commit (and optionally push) ONLY when approved=True."""
    if not approved:
        raise DevHelperError("Git commit/push requires explicit user approval.")

    clean_msg = commit_message.strip()
    if not clean_msg:
        raise DevHelperError("Commit message cannot be empty.")

    cwd = repo_dir or BASE_DIR
    _run_git(["add", "-A"], cwd)
    commit_out = _run_git(["commit", "-m", clean_msg], cwd)
    if push:
        branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd)
        _run_git(["push", "origin", branch], cwd)
        return f"Committed and pushed to origin/{branch}: {clean_msg}"
    return f"Committed locally: {clean_msg}\n{commit_out}"
