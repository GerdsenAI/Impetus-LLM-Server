"""Regression tests for Settings handling unreadable or default .env files."""

import importlib
import os
from pathlib import Path
from unittest.mock import patch


def _fresh_settings_class(monkeypatch, cwd):
    monkeypatch.chdir(cwd)
    import src.config.settings as settings_mod

    importlib.reload(settings_mod)
    return settings_mod, settings_mod.Settings


def test_unreadable_default_dotenv_is_skipped(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("IMPETUS_API_KEY=from-dotenv\n", encoding="utf-8")
    settings_mod, _ = _fresh_settings_class(monkeypatch, tmp_path)

    real_access = os.access

    def fake_access(path, mode, *args, **kwargs):
        if Path(path).name == ".env":
            return False
        return real_access(path, mode, *args, **kwargs)

    with patch.object(settings_mod.os, "access", side_effect=fake_access):
        monkeypatch.setenv("IMPETUS_API_KEY", "from-process-env")
        s = settings_mod.Settings()

    assert s.server.api_key == "from-process-env"


def test_readable_default_dotenv_still_loaded(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text('log_level = "DEBUG"\n', encoding="utf-8")
    settings_mod, _ = _fresh_settings_class(monkeypatch, tmp_path)

    s = settings_mod.Settings()
    assert s.log_level == "DEBUG"


def test_explicit_env_file_argument_still_honored(monkeypatch, tmp_path):
    custom = tmp_path / "custom.env"
    custom.write_text('log_level = "WARNING"\n', encoding="utf-8")
    settings_mod, _ = _fresh_settings_class(monkeypatch, tmp_path)

    s = settings_mod.Settings(_env_file=str(custom))
    assert s.log_level == "WARNING"
