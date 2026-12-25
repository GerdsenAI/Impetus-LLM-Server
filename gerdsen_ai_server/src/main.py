#!/usr/bin/env python3
"""
Impetus LLM Server - Main Server File
Threading-compatible app factory for Python 3.13 and production WSGI.
"""

import atexit
import os
import signal
import sys
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify
from flask_cors import CORS

# Exposed globals filled by create_app()
app = None
socketio = None
SOCKETIO_AVAILABLE = False


def cleanup_resources():
    """Clean up resources on shutdown"""
    try:
        global socketio
        if socketio is not None:
            print("🧹 Cleaning up SocketIO resources...")
            socketio.stop()

        # Clean up any MLX resources
        try:
            import mlx.core as mx
            if hasattr(mx, 'metal') and hasattr(mx.metal, 'clear_cache'):
                mx.metal.clear_cache()
                print("🧹 Cleared MLX Metal cache...")
        except Exception:
            pass

        print("✅ Resource cleanup completed")
    except Exception as e:
        print(f"⚠️ Error during cleanup: {e}")


def signal_handler(signum, frame):
    """Handle shutdown signals"""
    print(f"\n🛑 Received signal {signum}, shutting down gracefully...")
    cleanup_resources()
    sys.exit(0)


def create_app():
    """Application factory that registers blueprints and initializes app state.

    Returns:
        tuple[Flask, Any]: (app, socketio_instance or None)
    """
    from importlib import import_module

    # Make sure the repository root is on sys.path when running as a script
    try:
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
    except Exception:
        pass

    from gerdsen_ai_server.src.auth.api_key import ensure_api_key
    from gerdsen_ai_server.src.config.settings import settings

    flask_app = Flask(__name__)
    ensure_api_key()
    cors_origins = settings.server.cors_origins
    CORS(flask_app, origins=cors_origins, supports_credentials=False)

    # Initialize SocketIO in threading mode for Python 3.13 compatibility
    sio = None
    global SOCKETIO_AVAILABLE
    try:
        from flask_socketio import SocketIO
        sio = SocketIO(flask_app, cors_allowed_origins=cors_origins, async_mode="threading")
        SOCKETIO_AVAILABLE = True
        print("📡 SocketIO initialized with threading mode and restricted CORS")
    except Exception:
        SOCKETIO_AVAILABLE = False
        print("⚠️  SocketIO not available, running Flask-only mode")

    # Initialise hybrid compute dispatcher (ANE + GPU)
    try:
        from gerdsen_ai_server.src.model_loaders.compute_dispatcher import compute_dispatcher
        compute_caps = compute_dispatcher.get_capabilities()
        print(f"🧮 Compute dispatcher: device={compute_caps['active_device']}, "
              f"ANE={'yes' if compute_caps['ane_available'] else 'no'}, "
              f"MLX={'yes' if compute_caps['mlx_installed'] else 'no'}")
    except Exception as e:
        compute_caps = {}
        print(f"i Compute dispatcher not initialised: {e}")

    # App state shared across blueprints
    flask_app.config["app_state"] = {
        "start_time": datetime.now(),
        "status": "running",
        "loaded_models": {},
        "embedding_models": {},
        "metrics": {},
        "socketio": sio,
        "compute_capabilities": compute_caps,
        "vector_store_collections": {},
        "active_sessions": {},
        "hardware_info": {},
    }

    # Lightweight index and docs
    @flask_app.route("/")
    def index():
        start_time = flask_app.config["app_state"]["start_time"]
        uptime = (datetime.now() - start_time).total_seconds()
        return jsonify({
            "name": "Impetus LLM Server",
            "version": "1.0.2",
            "status": "running",
            "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "socketio_available": SOCKETIO_AVAILABLE,
            "uptime_seconds": uptime,
        })

    @flask_app.route("/docs")
    @flask_app.route("/api/docs")
    def api_docs():
        return (
            """
            <!DOCTYPE html>
            <html>
            <head>
                <title>Impetus LLM Server API</title>
                <style>
                    body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; margin: 40px; }
                    .container { max-width: 800px; margin: 0 auto; }
                    .endpoint { background: #f5f5f5; padding: 15px; margin: 10px 0; border-radius: 5px; }
                    .method { color: #007bff; font-weight: bold; margin-right: 10px; }
                    .status { background: #d4edda; padding: 10px; border-radius: 5px; margin: 20px 0; }
                </style>
            </head>
            <body>
                <div class="container">
                    <h1>🧠 Impetus LLM Server API</h1>
                    <p>High-performance local LLM server optimized for Apple Silicon</p>
                    <div class="status">
                        See <code>/api/health</code>, <code>/api/status</code>, <code>/api/metrics</code>, and OpenAI-compatible <code>/v1/*</code>
                    </div>
                </div>
            </body>
            </html>
            """
        )

    # Register blueprints. Protected APIs must be present or startup fails closed.
    def _register(module_path: str, attr: str, prefix: str, *, required: bool) -> None:
        try:
            mod = import_module(module_path)
            bp = getattr(mod, attr)
            flask_app.register_blueprint(bp, url_prefix=prefix)
            print(f"✅ Registered {module_path} at {prefix}")
        except Exception as e:
            if required:
                raise RuntimeError(f"Failed to register required blueprint {module_path}: {e}") from e
            print(f"i Skipped registering {module_path}: {e}")

    _register("gerdsen_ai_server.src.routes.health", "bp", "/api", required=True)
    _register("gerdsen_ai_server.src.routes.models", "bp", "/api/models", required=True)
    _register("gerdsen_ai_server.src.routes.hardware", "bp", "/api/hardware", required=True)
    _register("gerdsen_ai_server.src.routes.openai_api", "bp", "/v1", required=True)
    _register("gerdsen_ai_server.src.routes.documents", "bp", "/api/documents", required=True)

    if sio is not None:
        from gerdsen_ai_server.src.routes.websocket import register_handlers

        register_handlers(sio, flask_app.config["app_state"], start_background=False)

    return flask_app, sio


# Initialize globals for importers (e.g., gunicorn wsgi:application)
app, socketio = create_app()

# Register cleanup handlers
atexit.register(cleanup_resources)
signal.signal(signal.SIGTERM, signal_handler)
signal.signal(signal.SIGINT, signal_handler)


def main():
    """Main entry point for the application"""
    print("🚀 Starting Impetus LLM Server...")
    print("📡 Server will be available at: http://localhost:8080")
    print("📚 API Documentation: http://localhost:8080/docs")
    print(f"🐍 Python Version: {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    print("🧵 Using threading mode (Python 3.13 compatible)")
    print(f"📡 SocketIO Available: {SOCKETIO_AVAILABLE}")

    # Check if we should use production server
    use_production = os.getenv('IMPETUS_ENVIRONMENT') == 'production'

    if use_production:
        print("🏭 Starting in production mode with gunicorn...")
        try:
            import subprocess
            host = os.getenv("IMPETUS_HOST", "127.0.0.1")
            port = os.getenv("IMPETUS_PORT", "8080")
            cmd = [
                "gunicorn",
                "--config", "gunicorn_config.py",
                "--bind", f"{host}:{port}",
                "--workers", "4",
                "--worker-class", "eventlet",
                "--worker-connections", "1000",
                "gerdsen_ai_server.src.main:app"
            ]
            subprocess.run(cmd)
        except KeyboardInterrupt:
            print("🛑 Server stopped by user")
        except Exception as e:
            print(f"❌ Production server failed to start: {e}")
            raise
    else:
        print("🔧 Starting in development mode with Flask dev server...")
        try:
            host = os.getenv("IMPETUS_HOST", "127.0.0.1")
            port = int(os.getenv("IMPETUS_PORT", "8080"))
            print(f"📡 Binding to {host}:{port} (override with IMPETUS_HOST / IMPETUS_PORT)")
            if SOCKETIO_AVAILABLE:
                from gerdsen_ai_server.src.routes.websocket import start_background_tasks

                start_background_tasks()
            app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
        except KeyboardInterrupt:
            print("🛑 Server stopped by user")
        except Exception as e:
            print(f"❌ Development server failed to start: {e}")
            raise


if __name__ == "__main__":
    main()
