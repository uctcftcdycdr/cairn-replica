from __future__ import annotations

import json
import os
import pathlib
import sys
import urllib.parse
import urllib.request
from typing import Any

from cairn.dispatcher.config import WorkerConfig
from cairn.dispatcher.workers.base import DriverResult, WorkerDriver
from cairn.dispatcher.workers.health import HealthResult

HELPER = pathlib.Path(__file__).resolve().parent / "ollama_worker.py"
DEFAULT_HOST = "http://127.0.0.1:11434"


class OllamaDriver(WorkerDriver):
    """Runs Cairn tasks against a local Ollama server via a direct API helper.

    Unlike the kilo driver, this bypasses any agentic CLI harness: the helper calls
    Ollama's /v1/chat/completions directly with a minimal fixed toolset
    (websearch/webfetch) and emits a single JSON object, so weak/local models cannot
    drift into tool loops or write files.
    """

    type_name = "ollama"

    def local_binary(self) -> str | None:
        return None  # no host CLI binary; talks HTTP to the Ollama server

    def _model(self, worker: WorkerConfig) -> str:
        return worker.env.get("OLLAMA_MODEL") or worker.env.get("KILO_MODEL") or "qwen2.5:7b"

    def _host(self, worker: WorkerConfig) -> str:
        host = worker.env.get("OLLAMA_HOST") or DEFAULT_HOST
        return host if host.startswith(("http://", "https://")) else "http://" + host

    def _argv(self, worker: WorkerConfig, prompt: str, session: str | None) -> list[str]:
        # Single-shot per task (no cross-task session); the helper handles the web loop.
        return [sys.executable, str(HELPER), self._model(worker), self._host(worker), prompt]

    def check_health(self, worker: WorkerConfig, *, timeout: float) -> HealthResult:
        host = self._host(worker).rstrip("/")
        model = self._model(worker)

        def _get(path: str) -> tuple[int, str]:
            try:
                with urllib.request.urlopen(host + path, timeout=timeout) as resp:
                    return resp.status, resp.read().decode("utf-8", errors="replace")
            except Exception as exc:  # noqa: BLE001
                return 0, str(exc)

        status, body = _get("/api/version")
        if status != 200:
            return HealthResult(ok=False, status=status, detail=f"ollama server unreachable: {body[:200]}")
        # Verify the model is available (best-effort; /v1/models is OpenAI-compatible).
        status2, body2 = _get("/v1/models")
        if status2 == 200:
            try:
                names = [m.get("id", "") for m in json.loads(body2).get("data", [])]
                short = model.split("/")[-1]
                if not any(n == model or n == short or n.startswith(short) for n in names):
                    return HealthResult(
                        ok=False,
                        status=200,
                        detail=f"model {model!r} not found (have: {', '.join(names[:6])})",
                    )
            except Exception:  # noqa: BLE001
                pass  # unparseable model list: treat as healthy
        return HealthResult(ok=True, status=200, detail=f"ollama {model}")

    def describe_health(self, worker: WorkerConfig) -> str:
        return f"ollama {self._model(worker)} @ {self._host(worker)}"

    def build_execute(self, worker: WorkerConfig, prompt: str, session: str | None) -> DriverResult:
        return DriverResult(argv=self._argv(worker, prompt, session), session=None)

    def build_conclude(self, worker: WorkerConfig, prompt: str, session: str) -> list[str]:
        return self._argv(worker, prompt, session)

    def extract_session(self, session: str | None, stdout: str, stderr: str) -> str | None:
        return None

    def extract_response_text(self, stdout: str, stderr: str) -> str:
        # The helper prints the JSON result on stdout and logs on stderr.
        text = (stdout or "").strip()
        if not text:
            return stderr or ""
        # If the helper ever emits extra lines, keep the last JSON object-looking chunk.
        return text