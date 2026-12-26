from __future__ import annotations

import json
from typing import Any

from cairn.dispatcher.config import WorkerConfig
from cairn.dispatcher.workers.base import DriverResult, WorkerDriver
from cairn.dispatcher.workers.health import HealthResult


class KiloDriver(WorkerDriver):
    """Runs Cairn tasks by invoking the Kilo CLI (``kilo``).

    Uses ``kilo run`` in JSON event-stream mode (``--format json``). Kilo emits newline-delimited
    JSON events (``step_start`` carries the ``sessionID``, ``text`` carries the assistant response);
    the driver turns that stream into the single result JSON Cairn expects.
    """

    type_name = "kilo"

    def local_binary(self) -> str | None:
        return "kilo"

    def check_health(self, worker: WorkerConfig, *, timeout: float) -> HealthResult:
        # No LLM endpoint to ping: verify the CLI is installed and responds.
        import shutil
        import subprocess

        if shutil.which("kilo") is None:
            return HealthResult(ok=False, status=None, detail="kilo not found on PATH")
        try:
            proc = subprocess.run(["kilo", "--version"], capture_output=True, text=True, timeout=timeout)
        except subprocess.SubprocessError as exc:
            return HealthResult(ok=False, status=None, detail=str(exc)[:200])
        ok = proc.returncode == 0
        return HealthResult(
            ok=ok,
            status=0 if ok else proc.returncode,
            detail="" if ok else (proc.stderr or proc.stdout)[:200],
        )

    def describe_health(self, worker: WorkerConfig) -> str:
        model = worker.env.get("KILO_MODEL")
        return f"kilo --version (model={model or 'default'})"

    def _argv(self, worker: WorkerConfig, prompt: str, session: str | None) -> list[str]:
        argv = ["kilo", "run", "--format", "json"]
        model = worker.env.get("KILO_MODEL")
        if model:
            argv.extend(["-m", model])
        variant = worker.env.get("KILO_VARIANT")
        if variant:
            argv.extend(["--variant", variant])
        if session:
            argv.extend(["-s", session])
        argv.append(prompt)
        return argv

    def build_execute(self, worker: WorkerConfig, prompt: str, session: str | None) -> DriverResult:
        return DriverResult(argv=self._argv(worker, prompt, session), session=session)

    def build_conclude(self, worker: WorkerConfig, prompt: str, session: str) -> list[str]:
        return self._argv(worker, prompt, session)

    def extract_session(self, session: str | None, stdout: str, stderr: str) -> str | None:
        if session:
            return session
        for line in stdout.splitlines():
            session_id = self._session_id_from_line(line)
            if session_id:
                return session_id
        return None

    def extract_response_text(self, stdout: str, stderr: str) -> str:
        texts: list[str] = []
        for line in stdout.splitlines():
            event = self._parse_event(line)
            if event is None:
                continue
            if event.get("type") == "text":
                text = self._text_content(event)
                if text:
                    texts.append(text)
        if texts:
            return "\n".join(texts)
        # Fall back to the raw stdout so the JSON parser surfaces a clear error.
        return stdout or stderr

    @staticmethod
    def _parse_event(line: str) -> dict[str, Any] | None:
        line = line.strip()
        if not line:
            return None
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _session_id_from_line(line: str) -> str | None:
        event = KiloDriver._parse_event(line)
        if event is None:
            return None
        session_id = event.get("sessionID")
        if isinstance(session_id, str) and session_id:
            return session_id
        return None

    @staticmethod
    def _text_content(event: dict[str, Any]) -> str:
        part = event.get("part")
        if not isinstance(part, dict):
            return ""
        text = part.get("text")
        return text if isinstance(text, str) else ""
