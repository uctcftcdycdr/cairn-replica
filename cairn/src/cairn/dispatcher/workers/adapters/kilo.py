from __future__ import annotations

from cairn.dispatcher.config import WorkerConfig
from cairn.dispatcher.workers.base import DriverResult, WorkerDriver
from cairn.dispatcher.workers.health import HealthResult


class KiloDriver(WorkerDriver):
    """Runs Cairn tasks by invoking a Kilo agent CLI.

    The Kilo CLI is given the prompt on stdin and must print the task's JSON result on
    stdout. It is treated as a stateless process per invocation: pass a fresh CLI session
    on every execute and rely on the dispatcher's fact/intent graph for cross-task state,
    unless KILO_SESSION_ID / the CLI's own resume flag is set by the user.
    """

    type_name = "kilo"

    def __init__(self, local: bool = False):
        self.local = local

    def local_binary(self) -> str | None:
        return "kilo"

    def check_health(self, worker: WorkerConfig, *, timeout: float) -> HealthResult:
        # No LLM endpoint to ping: verify the CLI is installed and responds to --help.
        import shutil
        import subprocess

        binary = "kilo"
        if shutil.which(binary) is None:
            return HealthResult(ok=False, status=None, detail="kilo not found on PATH")
        try:
            proc = subprocess.run(
                [binary, "--help"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.SubprocessError as exc:
            return HealthResult(ok=False, status=None, detail=str(exc)[:200])
        ok = proc.returncode == 0
        return HealthResult(
            ok=ok,
            status=0 if ok else proc.returncode,
            detail="" if ok else (proc.stderr or proc.stdout)[:200],
        )

    def describe_health(self, worker: WorkerConfig) -> str:
        return "kilo --help (agent CLI availability)"

    def _argv(self, worker: WorkerConfig, prompt: str, session: str | None) -> list[str]:
        argv = ["kilo", "--print", "--no-color"]
        if session:
            argv.extend(["--session", session])
        argv.extend(["-p", prompt])
        return argv

    def build_execute(self, worker: WorkerConfig, prompt: str, session: str | None) -> DriverResult:
        return DriverResult(argv=self._argv(worker, prompt, session), session=session)

    def build_conclude(self, worker: WorkerConfig, prompt: str, session: str) -> list[str]:
        return self._argv(worker, prompt, session)