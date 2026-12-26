"""Regression tests for Settings handling unreadable or default .env files.

Do not reload ``src.config.settings``. Other modules import the singleton
by name (``from ..config.settings import settings``). ``importlib.reload``
replaces that module global and leaves those aliases pointing at the old
object, so later auth tests patch a different instance than the one the
routes read.
"""

import os
from pathlib import Path
from unittest.mock import patch

import src.config.settings as settings_mod


def _use_cwd(monkeypatch, cwd):
    monkeypatch.chdir(cwd)
    return settings_mod


def test_unreadable_default_dotenv_is_skipped(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("IMPETUS_API_KEY=from-dotenv\n", encoding="utf-8")
    settings_mod_local = _use_cwd(monkeypatch, tmp_path)
    monkeypatch.delenv("IMPETUS_API_KEY", raising=False)

    real_access = os.access

    def fake_access(path, mode, *args, **kwargs):
        if Path(path).name == ".env":
            return False
        return real_access(path, mode, *args, **kwargs)

    with patch.object(settings_mod_local.os, "access", side_effect=fake_access):
        monkeypatch.setenv("IMPETUS_API_KEY", "from-process-env")
        s = settings_mod_local.Settings()

    assert s.server.api_key == "from-process-env"


def test_readable_default_dotenv_still_loaded(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text('log_level = "DEBUG"\n', encoding="utf-8")
    settings_mod_local = _use_cwd(monkeypatch, tmp_path)

    s = settings_mod_local.Settings()
    assert s.log_level == "DEBUG"


def test_explicit_env_file_argument_still_honored(monkeypatch, tmp_path):
    custom = tmp_path / "custom.env"
    custom.write_text('log_level = "WARNING"\n', encoding="utf-8")
    settings_mod_local = _use_cwd(monkeypatch, tmp_path)

    s = settings_mod_local.Settings(_env_file=str(custom))
    assert s.log_level == "WARNING"
