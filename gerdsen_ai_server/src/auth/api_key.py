"""API-key authentication for management and OpenAI-compatible routes."""

from __future__ import annotations

import errno
import hmac
import os
import secrets
import stat
import sys
from pathlib import Path

from flask import jsonify, request
from loguru import logger

from ..config.settings import settings

DEFAULT_KEY_FILE = Path.home() / ".impetus" / "api_key"
_SHARED_TMP_DIRS = frozenset({"/tmp", "/var/tmp", "/private/tmp"})


def _in_pytest() -> bool:
    return "pytest" in sys.modules or os.environ.get("IMPETUS_ENV") == "testing"


def _key_file_path() -> Path:
    override = os.environ.get("IMPETUS_API_KEY_FILE", "").strip()
    return Path(override) if override else DEFAULT_KEY_FILE


def _lock_down_directory(path: Path) -> None:
    """Create ``path`` at mode 0700 and tighten an existing directory."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    resolved = path.resolve()
    if str(resolved).rstrip("/") in _SHARED_TMP_DIRS:
        return
    os.chmod(resolved, 0o700)


def _open_nofollow(path: Path, flags: int, mode: int = 0o600) -> int:
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    return os.open(path, flags, mode)


def _maybe_fchmod(fd: int, mode: int) -> None:
    """Tighten fd mode when possible; skip if already correct or the FS is read-only."""
    current = stat.S_IMODE(os.fstat(fd).st_mode)
    if current == mode:
        return
    try:
        os.fchmod(fd, mode)
    except OSError as exc:
        if exc.errno in {errno.EROFS, errno.EPERM, errno.EACCES}:
            logger.warning("Could not set mode {:o} on API key file (current {:o}): {}", mode, current, exc)
            return
        raise


def _read_key_file(key_file: Path) -> str:
    fd = _open_nofollow(key_file, os.O_RDONLY)
    transferred = False
    try:
        _maybe_fchmod(fd, 0o600)
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            transferred = True
            return handle.read().strip()
    finally:
        if not transferred:
            os.close(fd)


def _write_key_file(key_file: Path, value: str) -> None:
    _lock_down_directory(key_file.parent)
    fd = _open_nofollow(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    transferred = False
    try:
        _maybe_fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            transferred = True
            handle.write(value + "\n")
    finally:
        if not transferred:
            os.close(fd)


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
    if persist and key_file.is_symlink():
        raise RuntimeError(f"API key file {key_file} is a symlink; refusing to use it")
    if persist and key_file.exists():
        try:
            stored = _read_key_file(key_file)
        except OSError as exc:
            raise RuntimeError(f"Could not read API key file {key_file}: {exc}") from exc
        if stored:
            settings.server.api_key = stored
            logger.info("Loaded API key from {}", key_file)
            return stored

    generated = f"impetus-{secrets.token_urlsafe(32)}"
    settings.server.api_key = generated

    if persist:
        try:
            _write_key_file(key_file, generated)
        except OSError as exc:
            settings.server.api_key = None
            raise RuntimeError(
                f"Could not persist API key to {key_file}: {exc}. "
                "Set IMPETUS_API_KEY or make the key file writable."
            ) from exc
        logger.info(
            "Generated API key and saved it to {} (the key value is not printed). "
            "Set IMPETUS_API_KEY to override.",
            key_file,
        )
    else:
        logger.info("Generated ephemeral API key for the test environment (not persisted)")

    return generated


def _extract_bearer_token(authorization: str) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token


def verify_bearer_token(token: str | None) -> bool:
    """Return True when ``token`` matches the configured API key."""
    expected = (settings.server.api_key or "").strip()
    if not expected or not token:
        if not expected:
            logger.error("API key is not configured; rejecting request")
        return False
    return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


def verify_api_key() -> bool:
    """Return True when the request presents a valid Bearer token.

    Does not generate keys. Missing configuration or missing/invalid
    credentials fail closed. The ``Bearer`` scheme is case-insensitive.
    """
    token = _extract_bearer_token(request.headers.get("Authorization", ""))
    return verify_bearer_token(token)


def verify_socket_auth(auth: object | None) -> bool:
    """Authenticate a Socket.IO handshake via ``auth.token`` or Bearer header."""
    token = None
    if isinstance(auth, dict):
        raw = auth.get("token") or auth.get("api_key")
        if raw:
            token = str(raw)
    if not token:
        token = _extract_bearer_token(request.headers.get("Authorization", ""))
    return verify_bearer_token(token)


def require_api_key():
    """Flask ``before_request`` hook. Allows CORS preflight without a key."""
    if request.method == "OPTIONS":
        return None
    if not verify_api_key():
        return jsonify({"error": "Invalid API key"}), 401
    return None
