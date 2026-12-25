"""
Test configuration — align module namespaces for mock.patch compatibility.

create_app() registers blueprints via gerdsen_ai_server.src.routes.* paths,
but tests patch src.routes.* paths. This conftest ensures both paths resolve
to the same Python module object in sys.modules.
"""

import contextlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _alias_long_src_modules() -> None:
    for name, mod in list(sys.modules.items()):
        if name.startswith("gerdsen_ai_server.src."):
            short_name = name.replace("gerdsen_ai_server.", "", 1)
            sys.modules[short_name] = mod


def pytest_configure(config):
    """Alias gerdsen_ai_server.src.* modules to src.* in sys.modules."""
    from src.main import create_app  # noqa: F401

    with contextlib.suppress(Exception):
        import gerdsen_ai_server.src.model_loaders.mlx_loader
    with contextlib.suppress(Exception):
        import gerdsen_ai_server.src.model_loaders.mlx_embedding_loader

    with contextlib.suppress(Exception):
        import gerdsen_ai_server.src.auth.api_key  # noqa: F401

    _alias_long_src_modules()


def _auth_modules():
    modules = []
    for name in ("src.auth.api_key", "gerdsen_ai_server.src.auth.api_key"):
        mod = sys.modules.get(name)
        if mod is not None and mod not in modules:
            modules.append(mod)
    return modules


@pytest.fixture(autouse=True)
def bypass_api_auth(request):
    """Bypass API-key checks unless a test opts into real authentication."""
    if request.node.get_closest_marker("no_auth_bypass"):
        yield
        return
    import src.auth.api_key  # noqa: F401

    with contextlib.suppress(Exception):
        import gerdsen_ai_server.src.auth.api_key  # noqa: F401

    _alias_long_src_modules()
    stack = contextlib.ExitStack()
    for mod in _auth_modules():
        stack.enter_context(patch.object(mod, "verify_api_key", return_value=True))
        stack.enter_context(patch.object(mod, "verify_socket_auth", return_value=True))
        stack.enter_context(patch.object(mod, "verify_bearer_token", return_value=True))
    with stack:
        yield
