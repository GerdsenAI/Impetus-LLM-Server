"""
WebSocket handlers for real-time updates
"""

import threading
import time

import psutil
from flask import request
from flask_socketio import ConnectionRefusedError as SocketIOConnectionRefused
from flask_socketio import emit, join_room, leave_room
from loguru import logger

from ..auth import api_key as api_key_auth
from ..utils.error_recovery import ErrorType, error_recovery_service
from ..utils.hardware_detector import detect_hardware, get_thermal_state
from ..utils.metal_monitor import metal_monitor

_runtime: dict = {"socketio": None, "app_state": None, "started": False}


def start_background_tasks() -> None:
    """Start periodic Socket.IO publishers once in this process.

    Call after Gunicorn fork (``post_worker_init``) or from the Flask
    development server. Handler registration in the preloaded master
    must not start these threads — they do not survive fork.
    """
    if _runtime["started"]:
        return
    socketio = _runtime["socketio"]
    app_state = _runtime["app_state"]
    if socketio is None or app_state is None:
        return
    _runtime["started"] = True

    def metrics_broadcaster():
        while True:
            try:
                metrics = gather_metrics(app_state)
                socketio.emit("metrics_update", metrics, room="metrics")
                time.sleep(2)
            except Exception as e:
                logger.error(f"Error broadcasting metrics: {e}")
                time.sleep(5)

    def hardware_monitor():
        last_thermal_state = None
        while True:
            try:
                hardware_status = gather_hardware_status(app_state)
                thermal_state = hardware_status.get("thermal", {}).get("thermal_state")
                socketio.emit("hardware_status", hardware_status, room="hardware")
                if thermal_state != last_thermal_state and thermal_state in ["serious", "critical"]:
                    socketio.emit("thermal_warning", {
                        "state": thermal_state,
                        "message": f"System thermal state: {thermal_state}",
                    })
                    if thermal_state == "critical":
                        error_recovery_service.handle_error(
                            ErrorType.THERMAL_THROTTLE,
                            Exception(f"Critical thermal state: {thermal_state}"),
                            {"thermal_state": thermal_state},
                        )
                last_thermal_state = thermal_state
                time.sleep(5)
            except Exception as e:
                logger.error(f"Error monitoring hardware: {e}")
                time.sleep(10)

    threading.Thread(target=metrics_broadcaster, daemon=True).start()
    threading.Thread(target=hardware_monitor, daemon=True).start()
    logger.info("Socket.IO background tasks started")


def register_handlers(socketio, app_state, *, start_background: bool | None = None):
    """Register WebSocket event handlers.

    Background publishers are off by default so ``create_app()`` can run
    in a Gunicorn master with ``preload_app=True``. Pass
    ``start_background=True`` or call :func:`start_background_tasks`
    after fork / in the Flask development path.
    """
    if start_background is None:
        start_background = False

    app_state['socketio'] = socketio
    _runtime["socketio"] = socketio
    _runtime["app_state"] = app_state
    error_recovery_service.set_app_state(app_state)

    def _session_authenticated() -> bool:
        return request.sid in app_state.get("active_sessions", {})

    def _payload_dict(data) -> dict | None:
        if isinstance(data, dict):
            return data
        emit('error', {'message': 'invalid payload'})
        return None

    @socketio.on('connect')
    def handle_connect(auth=None):
        """Handle client connection. Requires a valid API key."""
        if not api_key_auth.verify_socket_auth(auth):
            logger.warning("Rejected unauthenticated Socket.IO connection")
            raise SocketIOConnectionRefused("unauthorized")

        client_id = request.sid
        logger.info(f"Client connected: {client_id}")

        # Add to active sessions
        app_state['active_sessions'][client_id] = {
            'connected_at': time.time(),
            'rooms': set()
        }

        hardware_info = app_state.get('hardware_info')
        if not hardware_info:
            hardware_info = detect_hardware()
            app_state['hardware_info'] = hardware_info
        emit('hardware_info', hardware_info)

        # Send loaded models
        loaded_models = list(app_state.get('loaded_models', {}).keys())
        emit('models_update', {'loaded_models': loaded_models})


    @socketio.on('disconnect')
    def handle_disconnect():
        """Handle client disconnection"""
        client_id = request.sid
        logger.info(f"Client disconnected: {client_id}")

        # Remove from active sessions
        app_state['active_sessions'].pop(client_id, None)


    @socketio.on('subscribe')
    def handle_subscribe(data):
        """Subscribe to specific update channels"""
        if not _session_authenticated():
            emit('error', {'message': 'unauthorized'})
            return
        payload = _payload_dict(data)
        if payload is None:
            return
        client_id = request.sid
        room = payload.get('room')

        if room in ['metrics', 'hardware', 'models', 'logs']:
            join_room(room)
            if client_id in app_state['active_sessions']:
                app_state['active_sessions'][client_id]['rooms'].add(room)
            logger.info(f"Client {client_id} subscribed to {room}")
            emit('subscribed', {'room': room})
        else:
            emit('error', {'message': f'Invalid room: {room}'})


    @socketio.on('unsubscribe')
    def handle_unsubscribe(data):
        """Unsubscribe from update channels"""
        if not _session_authenticated():
            emit('error', {'message': 'unauthorized'})
            return
        payload = _payload_dict(data)
        if payload is None:
            return
        client_id = request.sid
        room = payload.get('room')

        leave_room(room)
        if client_id in app_state['active_sessions']:
            app_state['active_sessions'][client_id]['rooms'].discard(room)
        logger.info(f"Client {client_id} unsubscribed from {room}")
        emit('unsubscribed', {'room': room})


    @socketio.on('get_metrics')
    def handle_get_metrics():
        """Get current metrics on demand"""
        if not _session_authenticated():
            emit('error', {'message': 'unauthorized'})
            return
        metrics = gather_metrics(app_state)
        emit('metrics_update', metrics)


    @socketio.on('get_hardware_status')
    def handle_get_hardware_status():
        """Get current hardware status"""
        if not _session_authenticated():
            emit('error', {'message': 'unauthorized'})
            return
        hardware_status = gather_hardware_status(app_state)
        emit('hardware_status', hardware_status)


    @socketio.on('subscribe_download')
    def handle_subscribe_download(data):
        """Subscribe to download progress updates"""
        if not _session_authenticated():
            emit('error', {'message': 'unauthorized'})
            return
        payload = _payload_dict(data)
        if payload is None:
            return
        task_id = payload.get('task_id')
        if not task_id:
            emit('error', {'message': 'task_id required'})
            return

        # Join download-specific room
        room = f'download_{task_id}'
        join_room(room)
        logger.info(f"Client {request.sid} subscribed to download {task_id}")

        # Send current status
        from ..services.download_manager import download_manager
        task = download_manager.get_task_status(task_id)
        if task:
            emit('download_progress', {
                'task_id': task.task_id,
                'model_id': task.model_id,
                'status': task.status.value,
                'progress': task.progress,
                'downloaded_gb': task.downloaded_bytes / (1024 ** 3) if task.downloaded_bytes else 0,
                'total_gb': task.total_bytes / (1024 ** 3) if task.total_bytes else 0,
                'speed_mbps': task.speed_mbps,
                'eta_seconds': task.eta_seconds
            })


    @socketio.on('unsubscribe_download')
    def handle_unsubscribe_download(data):
        """Unsubscribe from download progress updates"""
        if not _session_authenticated():
            emit('error', {'message': 'unauthorized'})
            return
        payload = _payload_dict(data)
        if payload is None:
            return
        task_id = payload.get('task_id')
        if task_id:
            room = f'download_{task_id}'
            leave_room(room)
            logger.info(f"Client {request.sid} unsubscribed from download {task_id}")


    if start_background:
        start_background_tasks()
        logger.info("WebSocket handlers registered and background tasks started")
    else:
        logger.info("WebSocket handlers registered")


def gather_metrics(app_state):
    """Gather current system and application metrics"""
    cpu_percent = psutil.cpu_percent(interval=0.1)
    memory = psutil.virtual_memory()

    # Get process metrics
    process = psutil.Process()
    process_memory = process.memory_info().rss / (1024 ** 3)  # GB

    # Get GPU metrics if available
    gpu_data = None
    if metal_monitor._is_macos():
        try:
            metal_metrics = metal_monitor.get_current_metrics()
            gpu_data = {
                'utilization_percent': metal_metrics.gpu_utilization,
                'memory_used_gb': metal_metrics.memory_used_gb,
                'memory_bandwidth_percent': metal_metrics.memory_bandwidth_utilization
            }
        except Exception:
            pass

    metrics = {
        'timestamp': time.time(),
        'system': {
            'cpu_percent': cpu_percent,
            'memory_percent': memory.percent,
            'memory_available_gb': memory.available / (1024 ** 3)
        },
        'gpu': gpu_data,
        'process': {
            'memory_gb': process_memory,
            'threads': process.num_threads()
        },
        'application': app_state.get('metrics', {}),
        'models': {
            'loaded_count': len(app_state.get('loaded_models', {})),
            'loaded_models': list(app_state.get('loaded_models', {}).keys())
        }
    }

    return metrics


def gather_hardware_status(app_state):
    """Gather current hardware status"""
    thermal = get_thermal_state()
    cpu_freq = psutil.cpu_freq()

    # Get per-core CPU usage
    cpu_per_core = psutil.cpu_percent(interval=0.1, percpu=True)

    status = {
        'timestamp': time.time(),
        'thermal': thermal,
        'cpu': {
            'frequency_mhz': cpu_freq.current if cpu_freq else 0,
            'usage_per_core': cpu_per_core,
            'average_usage': sum(cpu_per_core) / len(cpu_per_core)
        },
        'performance_mode': app_state.get('hardware_info', {}).get('performance_mode', 'balanced')
    }

    return status
