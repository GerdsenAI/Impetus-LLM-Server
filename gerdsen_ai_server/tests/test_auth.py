"""API-key authentication: startup generation, fail-closed requests, health exception."""

import errno
import json
import os
from unittest.mock import patch

import pytest
from flask import Flask
from src.auth import api_key as api_key_module
from src.auth.api_key import ensure_api_key, require_api_key
from src.config.settings import settings
from src.routes.documents import bp as documents_bp
from src.routes.hardware import bp as hardware_bp
from src.routes.health import bp as health_bp
from src.routes.models import bp as models_bp
from src.routes.openai_api import bp as openai_bp


@pytest.mark.no_auth_bypass
class TestVerifyApiKey:
    """verify_api_key must fail closed and must not mint keys on request."""

    @pytest.fixture
    def app(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(openai_bp, url_prefix="/v1")
        app.config["app_state"] = {
            "loaded_models": {},
            "metrics": {},
            "model_inference_counts": {},
        }
        return app

    @pytest.fixture
    def client(self, app):
        return app.test_client()

    def test_missing_key_rejects_unauthenticated_request(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", None)
        with patch("src.auth.api_key.settings", settings):
            response = client.get("/v1/models")
        assert response.status_code == 401
        assert "error" in json.loads(response.data)

    def test_configured_key_rejects_missing_header(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", "secret-key")
        response = client.get("/v1/models")
        assert response.status_code == 401

    def test_configured_key_rejects_wrong_bearer(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", "secret-key")
        response = client.get(
            "/v1/models",
            headers={"Authorization": "Bearer wrong-key"},
        )
        assert response.status_code == 401

    def test_non_ascii_bearer_returns_401(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", "secret-key")
        response = client.get(
            "/v1/models",
            headers={"Authorization": "Bearer naïve-café-key"},
        )
        assert response.status_code == 401
        assert "error" in json.loads(response.data)

    def test_configured_key_accepts_valid_bearer(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", "secret-key")
        monkeypatch.setattr(settings.model, "default_model", "default-model")
        response = client.get(
            "/v1/models",
            headers={"Authorization": "Bearer secret-key"},
        )
        assert response.status_code == 200

    def test_bearer_scheme_is_case_insensitive(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", "secret-key")
        monkeypatch.setattr(settings.model, "default_model", "default-model")
        response = client.get(
            "/v1/models",
            headers={"Authorization": "bearer secret-key"},
        )
        assert response.status_code == 200

    def test_request_does_not_generate_key(self, client, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", None)
        client.get("/v1/models")
        assert not settings.server.api_key


@pytest.mark.no_auth_bypass
class TestManagementBlueprintsRequireAuth:
    """Models, documents, and hardware routes require a Bearer token."""

    @pytest.fixture
    def app(self):
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.config["app_state"] = {
            "loaded_models": {},
            "hardware_info": {"chip_type": "M1"},
            "metrics": {},
        }
        app.register_blueprint(models_bp, url_prefix="/api/models")
        app.register_blueprint(documents_bp, url_prefix="/api/documents")
        app.register_blueprint(hardware_bp, url_prefix="/api/hardware")
        app.register_blueprint(health_bp, url_prefix="/api")
        return app

    @pytest.fixture
    def client(self, app, monkeypatch):
        monkeypatch.setattr(settings.server, "api_key", "mgmt-secret")
        return app.test_client()

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("POST", "/api/models/load"),
            ("POST", "/api/models/unload"),
            ("POST", "/api/models/download"),
            ("POST", "/api/models/cache/clear"),
            ("POST", "/api/documents/ingest"),
            ("DELETE", "/api/documents/collections/demo"),
            ("POST", "/api/hardware/performance-mode"),
        ],
    )
    def test_mutating_routes_reject_missing_key(self, client, method, path):
        response = client.open(path, method=method, json={})
        assert response.status_code == 401

    def test_health_probes_remain_unauthenticated(self, client):
        assert client.get("/api/health/live").status_code == 200
        assert client.get("/api/health/ready").status_code == 200

    def test_health_status_and_metrics_require_key(self, client):
        assert client.get("/api/health/status").status_code == 401
        assert client.get("/api/metrics").status_code == 401
        assert client.get("/api/metrics/json").status_code == 401

    def test_health_status_accepts_valid_key(self, client):
        response = client.get(
            "/api/health/status",
            headers={"Authorization": "Bearer mgmt-secret"},
        )
        assert response.status_code == 200

    def test_valid_key_reaches_handler(self, client):
        response = client.post(
            "/api/models/load",
            json={},
            headers={"Authorization": "Bearer mgmt-secret"},
        )
        # Auth passed; missing model_id is a 400 from the handler.
        assert response.status_code == 400


@pytest.mark.no_auth_bypass
class TestEnsureApiKey:
    def test_uses_environment_variable(self, monkeypatch):
        monkeypatch.setenv("IMPETUS_API_KEY", "from-env-key")
        monkeypatch.setattr(settings.server, "api_key", None)
        assert ensure_api_key() == "from-env-key"
        assert settings.server.api_key == "from-env-key"

    def test_persists_generated_key(self, monkeypatch, tmp_path):
        key_file = tmp_path / "api_key"
        monkeypatch.delenv("IMPETUS_API_KEY", raising=False)
        monkeypatch.setenv("IMPETUS_API_KEY_FILE", str(key_file))
        monkeypatch.setattr(settings.server, "api_key", None)
        monkeypatch.setattr(api_key_module, "_in_pytest", lambda: False)

        previous_umask = os.umask(0)
        try:
            generated = ensure_api_key()
        finally:
            os.umask(previous_umask)
        assert generated.startswith("impetus-")
        assert key_file.read_text(encoding="utf-8").strip() == generated
        assert oct(key_file.stat().st_mode & 0o777) == "0o600"
        assert oct(key_file.parent.stat().st_mode & 0o777) == "0o700"

    def test_refuses_symlink_key_file(self, monkeypatch, tmp_path):
        real = tmp_path / "real_key"
        real.write_text("symlink-target-key\n", encoding="utf-8")
        key_file = tmp_path / "api_key"
        key_file.symlink_to(real)
        monkeypatch.delenv("IMPETUS_API_KEY", raising=False)
        monkeypatch.setenv("IMPETUS_API_KEY_FILE", str(key_file))
        monkeypatch.setattr(settings.server, "api_key", None)
        monkeypatch.setattr(api_key_module, "_in_pytest", lambda: False)

        with pytest.raises(RuntimeError, match="symlink"):
            ensure_api_key()
        assert key_file.is_symlink()
        assert real.read_text(encoding="utf-8").strip() == "symlink-target-key"
        assert settings.server.api_key is None

    def test_does_not_print_key(self, monkeypatch, tmp_path, capsys):
        key_file = tmp_path / "api_key"
        monkeypatch.delenv("IMPETUS_API_KEY", raising=False)
        monkeypatch.setenv("IMPETUS_API_KEY_FILE", str(key_file))
        monkeypatch.setattr(settings.server, "api_key", None)
        monkeypatch.setattr(api_key_module, "_in_pytest", lambda: False)

        generated = ensure_api_key()
        captured = capsys.readouterr()
        assert generated not in captured.out
        assert generated not in captured.err

    def test_loads_restricted_key_without_chmod(self, monkeypatch, tmp_path):
        key_file = tmp_path / "api_key"
        key_file.write_text("mounted-key\n", encoding="utf-8")
        os.chmod(key_file, 0o600)
        monkeypatch.delenv("IMPETUS_API_KEY", raising=False)
        monkeypatch.setenv("IMPETUS_API_KEY_FILE", str(key_file))
        monkeypatch.setattr(settings.server, "api_key", None)
        monkeypatch.setattr(api_key_module, "_in_pytest", lambda: False)

        def boom(*_args, **_kwargs):
            raise OSError(errno.EROFS, "Read-only file system")

        monkeypatch.setattr(os, "fchmod", boom)
        assert ensure_api_key() == "mounted-key"

    def test_loads_key_when_fchmod_fails_on_looser_mode(self, monkeypatch, tmp_path):
        key_file = tmp_path / "api_key"
        key_file.write_text("mounted-key\n", encoding="utf-8")
        os.chmod(key_file, 0o644)
        monkeypatch.delenv("IMPETUS_API_KEY", raising=False)
        monkeypatch.setenv("IMPETUS_API_KEY_FILE", str(key_file))
        monkeypatch.setattr(settings.server, "api_key", None)
        monkeypatch.setattr(api_key_module, "_in_pytest", lambda: False)

        def boom(*_args, **_kwargs):
            raise OSError(errno.EROFS, "Read-only file system")

        monkeypatch.setattr(os, "fchmod", boom)
        assert ensure_api_key() == "mounted-key"

    def test_raises_when_persist_fails(self, monkeypatch, tmp_path):
        key_file = tmp_path / "api_key"
        monkeypatch.delenv("IMPETUS_API_KEY", raising=False)
        monkeypatch.setenv("IMPETUS_API_KEY_FILE", str(key_file))
        monkeypatch.setattr(settings.server, "api_key", None)
        monkeypatch.setattr(api_key_module, "_in_pytest", lambda: False)

        def boom(*_args, **_kwargs):
            raise OSError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(api_key_module, "_write_key_file", boom)
        with pytest.raises(RuntimeError, match="Could not persist"):
            ensure_api_key()
        assert settings.server.api_key is None


@pytest.mark.no_auth_bypass
def test_require_api_key_allows_options(monkeypatch):
    app = Flask(__name__)
    monkeypatch.setattr(settings.server, "api_key", "secret-key")

    @app.route("/v1/models", methods=["GET", "OPTIONS"])
    def models():
        return {"ok": True}

    @app.before_request
    def _auth():
        return require_api_key()

    client = app.test_client()
    response = client.options("/v1/models")
    assert response.status_code == 200
