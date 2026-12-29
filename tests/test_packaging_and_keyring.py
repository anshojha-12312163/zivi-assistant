"""Tests for Windows Credential Manager (keyring), %APPDATA%\\Zivi paths, and build hygiene."""

from pathlib import Path
from src import config


class _FakeKeyring:
    def __init__(self) -> None:
        self.store = {}

    def set_password(self, service: str, user: str, value: str) -> None:
        self.store[(service, user)] = value

    def get_password(self, service: str, user: str):
        return self.store.get((service, user))

    def delete_password(self, service: str, user: str) -> None:
        self.store.pop((service, user), None)


def test_user_data_dir_uses_appdata_zivi():
    assert config.USER_DATA_DIR.name == "Zivi"
    assert config.DATA_DIR == config.USER_DATA_DIR / "data"
    assert config.LOGS_DIR == config.USER_DATA_DIR / "logs"


def test_keyring_save_read_delete_gemini_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    kr = _FakeKeyring()

    assert config.has_gemini_api_key(keyring_mod=kr) is False
    config.save_gemini_api_key("AIzaFakeKeyForUnitTest12345", keyring_mod=kr)
    assert config.has_gemini_api_key(keyring_mod=kr) is True
    assert config.get_gemini_api_key(keyring_mod=kr) == "AIzaFakeKeyForUnitTest12345"

    config.delete_gemini_api_key(keyring_mod=kr)
    assert config.has_gemini_api_key(keyring_mod=kr) is False


def test_build_script_never_bundles_secrets():
    script = Path("build_exe.py").read_text(encoding="utf-8")
    assert "--onedir" in script
    add_data_lines = [line for line in script.splitlines() if "add-data" in line or ".env" in line and not line.strip().startswith("Never")]
    joined = "\n".join(add_data_lines)
    assert "contacts.example.json" in script
    assert "contacts.json" not in joined
    assert ".env'" not in joined and '.env"' not in joined
