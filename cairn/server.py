"""Small JSON HTTP API for the blackboard."""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlsplit

from .core import Blackboard, NotFoundError, ValidationError

MAX_BODY_BYTES = 1_048_576
PROJECT_ROUTE = re.compile(r"^/projects/([^/]+)/(board|facts|intents|hints|complete)$")


class BlackboardHandler(BaseHTTPRequestHandler):
    board: Blackboard

    def do_GET(self) -> None:
        route = urlsplit(self.path).path
        if route == "/health":
            self._send(200, {"status": "ok"})
            return
        match = PROJECT_ROUTE.fullmatch(route)
        if match and match.group(2) == "board":
            try:
                self._send(200, self.board.get_board(unquote(match.group(1))))
            except NotFoundError as exc:
                self._error(404, str(exc))
            return
        self._error(404, "route not found")

    def do_POST(self) -> None:
        route = urlsplit(self.path).path
        try:
            if route == "/projects":
                payload = self._read_json()
                project = self.board.create_project(
                    payload.get("title"), payload.get("origin"), payload.get("goal")
                )
                self._send(201, project)
                return

            match = PROJECT_ROUTE.fullmatch(route)
            if not match:
                self._error(404, "route not found")
                return
            project_id, action = unquote(match.group(1)), match.group(2)
            if action == "board":
                self._error(405, "method not allowed")
                return
            if action == "complete":
                self._send(200, self.board.complete_project(project_id))
                return
            payload = self._read_json()
            entry = self.board.add_entry(
                project_id,
                action[:-1] if action.endswith("s") else action,
                payload.get("content"),
                payload.get("source"),
                payload.get("metadata"),
            )
            self._send(201, entry)
        except NotFoundError as exc:
            self._error(404, str(exc))
        except ValidationError as exc:
            self._error(400, str(exc))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._error(400, "request body must be valid JSON")
        except ValueError as exc:
            self._error(400, str(exc))

    def _read_json(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length", "")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ValidationError("Content-Length must be an integer") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValidationError("request body exceeds the 1 MiB limit")
        raw = self.rfile.read(length)
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValidationError("request body must be a JSON object")
        return payload

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _error(self, status: int, message: str) -> None:
        self._send(status, {"error": message})

    def log_message(self, format: str, *args: Any) -> None:
        print(f"{self.address_string()} - {format % args}")


def serve(board: Blackboard, host: str = "127.0.0.1", port: int = 8000) -> None:
    handler = type("BoundBlackboardHandler", (BlackboardHandler,), {"board": board})
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Blackboard API listening on http://{host}:{port}")
    try:
        server.serve_forever()
    finally:
        server.server_close()
