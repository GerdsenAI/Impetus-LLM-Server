"""API-key authentication for management and OpenAI-compatible routes."""

from __future__ import annotations

import hmac
import os
import secrets
import sys
from pathlib import Path

from flask import jsonify, request
from loguru import logger

from ..config.settings import settings

DEFAULT_KEY_FILE = Path.home() / ".impetus" / "api_key"


def _in_pytest() -> bool:
    return "pytest" in sys.modules or os.environ.get("IMPETUS_ENV") == "testing"


def _key_file_path() -> Path:
    override = os.environ.get("IMPETUS_API_KEY_FILE", "").strip()
    return Path(override) if override else DEFAULT_KEY_FILE


def ensure_api_key() -> str:
    """Ensure an API key exists before serving requests.

    Resolution order:
    1. ``IMPETUS_API_KEY`` environment variable
    2. Already-loaded ``settings.server.api_key``
    3. Persisted file (``IMPETUS_API_KEY_FILE`` or ``~/.impetus/api_key``)
    4. Generate a new key and persist it (skipped during pytest)

    The generated key is never printed to stdout.
    """
    env_key = os.environ.get("IMPETUS_API_KEY", "").strip()
    if env_key:
        settings.server.api_key = env_key
        return env_key

    existing = (settings.server.api_key or "").strip()
    if existing:
        return existing

    key_file = _key_file_path()
    persist = not _in_pytest()
    if persist and key_file.exists():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            settings.server.api_key = stored
            logger.info("Loaded API key from {}", key_file)
            return stored

    generated = f"impetus-{secrets.token_urlsafe(32)}"
    settings.server.api_key = generated

    if persist:
        key_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(generated + "\n")
        logger.info(
            "Generated API key and saved it to {} (the key value is not printed). "
            "Set IMPETUS_API_KEY to override.",
            key_file,
        )
    else:
        logger.info("Generated ephemeral API key for the test environment (not persisted)")

    return generated


def verify_api_key() -> bool:
    """Return True when the request presents a valid Bearer token.

    Does not generate keys. Missing configuration or missing/invalid
    credentials fail closed.
    """
    expected = (settings.server.api_key or "").strip()
    if not expected:
        logger.error("API key is not configured; rejecting request")
        return False

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return False

    token = auth_header[7:]
    return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


def require_api_key():
    """Flask ``before_request`` hook. Allows CORS preflight without a key."""
    if request.method == "OPTIONS":
        return None
    if not verify_api_key():
        return jsonify({"error": "Invalid API key"}), 401
    return None
