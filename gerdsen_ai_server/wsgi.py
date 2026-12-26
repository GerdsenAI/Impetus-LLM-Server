"""
WSGI entry point for Gunicorn
"""

import os
import sys
from pathlib import Path

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from src.main import app, socketio

# Export the application already created by src.main (avoid a second factory
# call, which would start a second set of handlers in the Gunicorn master).
application = app

if __name__ == "__main__":
    from src.routes.websocket import start_background_tasks

    start_background_tasks()
    host = os.environ.get('IMPETUS_HOST', '127.0.0.1')
    port = int(os.environ.get('IMPETUS_PORT', '8080'))
    socketio.run(app, host=host, port=port, debug=False)
