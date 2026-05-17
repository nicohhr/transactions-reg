from __future__ import annotations

from typing import Any

from finance_tracker.config import Settings
from finance_tracker.state import JsonlQueue
from finance_tracker.webhook_receiver import handle_pubsub_push


WEB_EXTRA_MESSAGE = 'Flask is not installed. Install this package with extras "[web]".'


def create_app(settings: Settings | None = None, queue: JsonlQueue | None = None) -> Any:
    try:
        from flask import Flask, jsonify, request
    except ImportError as exc:
        raise RuntimeError(WEB_EXTRA_MESSAGE) from exc

    settings = settings or Settings.from_env()
    queue = queue or JsonlQueue(settings.queue_path)
    app = Flask(__name__)

    @app.post("/pubsub/push")
    def pubsub_push() -> Any:
        payload = request.get_json(silent=True) or {}
        try:
            result = handle_pubsub_push(payload, request.headers.get("X-Webhook-Secret"), settings, queue)
        except PermissionError:
            return jsonify({"error": "forbidden"}), 403
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(result), 200

    return app
