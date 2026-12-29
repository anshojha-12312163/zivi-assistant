"""Safe unit tests for Item 4 (Open by Voice) and Item 5 (Follow-up Context)."""

import json
from src.context import ConversationContext, resolve_follow_up
from src.launcher import extract_open_targets, is_open_command, open_targets_locally


def test_open_my_whatsapp_only_opens_whatsapp_without_asking_message():
    assert is_open_command("Open my WhatsApp") is True
    assert is_open_command("zara WhatsApp kholo please") is True
    assert is_open_command("Rahul ko WhatsApp bhejo") is False

    opened_apps = []
    opened, not_found = open_targets_locally(
        "Open my WhatsApp",
        open_app_fn=lambda target: opened_apps.append(target),
    )
    assert opened == ["whatsapp"]
    assert not_found == []
    assert opened_apps == ["whatsapp:"]


def test_open_multiple_targets_with_filler_words():
    targets = extract_open_targets("please open my WhatsApp and Chrome")
    assert targets == ["whatsapp", "chrome"]

    opened_apps = []
    opened, _ = open_targets_locally(
        "open WhatsApp and Chrome",
        open_app_fn=lambda target: opened_apps.append(target),
    )
    assert opened == ["whatsapp", "chrome"]
    assert opened_apps == ["whatsapp:", "chrome"]


def test_open_saved_website_and_job_site(tmp_path):
    websites_file = tmp_path / "websites.json"
    websites_file.write_text(json.dumps({"portfolio": "https://my-site.example"}), encoding="utf-8")

    urls = []
    opened, _ = open_targets_locally(
        "open portfolio and LinkedIn",
        websites_path=websites_file,
        open_url_fn=lambda url: urls.append(url),
    )
    assert opened == ["portfolio", "linkedin"]
    assert urls == ["https://my-site.example", "https://www.linkedin.com"]


def test_unknown_spoken_text_never_executes_as_shell_command():
    opened_apps = []
    opened, not_found = open_targets_locally(
        "open rm -rf / && calc",
        open_app_fn=lambda target: opened_apps.append(target),
    )
    assert opened == []
    assert len(not_found) == 1
    assert opened_apps == []


def test_open_typo_matches_close_site():
    urls = []
    opened, not_found = open_targets_locally(
        "OPEN YOIUTUBE",
        open_url_fn=lambda url: urls.append(url),
    )
    assert opened == ["youtube"]
    assert not_found == []
    assert urls == ["https://www.youtube.com"]


def test_follow_up_context_resolves_usme_and_isko():
    ctx = ConversationContext(last_app="whatsapp", last_contact="Rahul")
    resolved, err = resolve_follow_up("usme isko hello bhejo", ctx)
    assert err is None
    assert "whatsapp" in resolved.lower()
    assert "rahul" in resolved.lower()


def test_follow_up_context_asks_when_unclear_never_guesses():
    ctx = ConversationContext()
    _, err_app = resolve_follow_up("usme message bhejo", ctx)
    assert err_app is not None and "Kis app" in err_app

    _, err_contact = resolve_follow_up("isko hello bhejo", ctx)
    assert err_contact is not None and "Kisko" in err_contact
