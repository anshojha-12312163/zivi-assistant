"""Tests for YouTube voice song search, Git auto-commit approval, notifications, and hands-free mode."""

import subprocess
import pytest

from src.config import load_user_settings, save_user_settings
from src.context import ConversationContext
from src.dev_helper import DevHelperError, commit_and_push_changes, inspect_git_changes
from src.pc_tools import tool_youtube_inpage_search, tool_youtube_play
from src.router import route_command_locally


def test_route_youtube_song_hinglish_and_english():
    d1 = route_command_locally("youtube pe kesariya song chalao")
    assert d1.route == "fast_youtube"
    assert d1.query == "kesariya"

    d2 = route_command_locally("play shape of you on youtube")
    assert d2.route == "fast_youtube"
    assert d2.query == "shape of you"


def test_tool_youtube_play_opens_search_url():
    opened = []
    res = tool_youtube_play("kesariya", open_url_fn=opened.append)
    assert res.ok and res.verified
    assert opened == ["https://www.youtube.com/results?search_query=kesariya"]


def test_git_commit_refuses_without_approval(tmp_path):
    with pytest.raises(DevHelperError, match="requires explicit user approval"):
        commit_and_push_changes("test commit", approved=False, repo_dir=tmp_path)


def test_inspect_git_changes_and_commit_in_temp_repo(tmp_path):
    subprocess.run(["git", "init"], cwd=str(tmp_path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "zivi@example.com"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.name", "Zivi"], cwd=str(tmp_path), check=True)

    sample = tmp_path / "app.py"
    sample.write_text("print('hi')\n", encoding="utf-8")

    summary = inspect_git_changes(repo_dir=tmp_path)
    assert "app.py" in " ".join(summary.changed_files)
    assert "app.py" in summary.suggested_message

    res = commit_and_push_changes(summary.suggested_message, approved=True, push=False, repo_dir=tmp_path)
    assert "Committed locally" in res


def test_systematic_youtube_followup_search_and_play_same_page():
    ctx = ConversationContext(last_app="youtube")
    d_search = route_command_locally("search pawan singh", context=ctx)
    assert d_search.route == "fast_youtube_inpage_search"
    assert d_search.query == "pawan singh"

    d_play = route_command_locally("yeh song play kro", context=ctx)
    assert d_play.route == "fast_youtube_play_result"


def test_user_settings_persist_always_on_voice(tmp_path):
    cfg_path = tmp_path / "settings.json"
    save_user_settings({"hands_free": True, "tts": True}, path=cfg_path)
    loaded = load_user_settings(path=cfg_path)
    assert loaded == {"hands_free": True, "tts": True}
