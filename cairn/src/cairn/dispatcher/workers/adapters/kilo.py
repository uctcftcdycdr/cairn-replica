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
        # Verify the CLI is installed and responds, and (for ollama/ models) that the
        # model backend is reachable so the picker can fail over when the backend is down.
        import shutil
        import subprocess
        import urllib.request

        if shutil.which("kilo") is None:
            return HealthResult(ok=False, status=None, detail="kilo not found on PATH")
        try:
            proc = subprocess.run(["kilo", "--version"], capture_output=True, text=True, timeout=timeout)
        except subprocess.SubprocessError as exc:
            return HealthResult(ok=False, status=None, detail=str(exc)[:200])
        if proc.returncode != 0:
            return HealthResult(ok=False, status=proc.returncode, detail=(proc.stderr or proc.stdout)[:200])

        model = worker.env.get("KILO_MODEL") or ""
        if model.startswith("ollama/"):
            short = model.split("/", 1)[1]
            host = worker.env.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
            if not host.startswith(("http://", "https://")):
                host = "http://" + host
            try:
                with urllib.request.urlopen(host.rstrip("/") + "/v1/models", timeout=timeout) as resp:
                    import json as _json

                    names = [m.get("id", "") for m in _json.load(resp).get("data", [])]
                if not any(n == short or n.startswith(short) for n in names):
                    return HealthResult(ok=False, status=200, detail=f"ollama model {short!r} not found")
            except Exception as exc:  # noqa: BLE001
                return HealthResult(ok=False, status=None, detail=f"ollama backend unreachable: {exc}"[:200])
        return HealthResult(ok=True, status=0, detail=f"kilo ok (model={model or 'default'})")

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
        if worker.env.get("KILO_CONSTRAIN") == "1":
            # Option 4: weak local models drift into tool loops. Forbid tool calls and
            # force a single final JSON object so the task always terminates with a result.
            prompt = prompt + (
                "\n\n# CRITICAL OUTPUT CONSTRAINT\n"
                "Do not call any tools or functions. Do not read, write, or execute anything. "
                "Do not create todo lists or save files. Your ENTIRE response must be exactly one "
                "raw JSON object matching the schema above, with no prose before or after it. "
                "Stop as soon as you have that JSON object."
            )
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
