from __future__ import annotations

import logging
import time
from difflib import SequenceMatcher

from cairn.dispatcher.config import DispatchConfig, WorkerConfig
from cairn.dispatcher.contracts import parse_json_output, validate_reason_payload
from cairn.dispatcher.prompting import (
    format_fact_ids,
    format_open_intents,
    load_prompt,
    render_prompt,
)
from cairn.dispatcher.protocol.client import CairnClient
from cairn.dispatcher.runtime.cancellation import TaskCancellation
from cairn.dispatcher.runtime.containers import ContainerManager
from cairn.dispatcher.runtime.heartbeat import HeartbeatLease
from cairn.dispatcher.tasks.common import (
    best_effort_release_reason,
    cancel_reason,
    did_timeout,
    preview,
    run_worker_process,
    task_healthcheck_enabled,
    write_graph_snapshot_reference,
)
from cairn.dispatcher.workers.registry import get_driver
from cairn.server.models import ProjectDetail

LOG = logging.getLogger(__name__)

_DUP_RATIO = 0.75


def _is_duplicate_intent(description: str, existing: list[str]) -> bool:
    """True if `description` substantially overlaps an existing intent (reworded duplicate).

    Prevents the reason loop from re-creating the same exploration direction with
    reworded text (e.g. "Investigate/Search/Check/Report vulnerabilities in GLPI ...").
    Narrow follow-ups that add specifics (CVE, version, vector) fall below the ratio
    and are kept.
    """
    new = (description or "").strip().lower()
    if not new:
        return True
    for other in existing:
        o = (other or "").strip().lower()
        if not o:
            continue
        if o == new:
            return True
        if SequenceMatcher(None, new, o).ratio() >= _DUP_RATIO:
            return True
    return False


def run_reason_task(
    config: DispatchConfig,
    client: CairnClient,
    container_manager: ContainerManager,
    project: ProjectDetail,
    export_yaml: str,
    worker: WorkerConfig,
    cancellation: TaskCancellation,
) -> str:
    driver = get_driver(worker.type, config.runtime.execution)
    task_started = time.perf_counter()
    healthcheck_timeout = config.runtime.healthcheck_timeout
    lease = HeartbeatLease.for_reason(client, project.project.id, worker.name, config.runtime.interval)
    lease.start()
    try:
        container_name = container_manager.ensure_running(project.project.id)

        if task_healthcheck_enabled(config):
            LOG.info(
                "checking worker health project=%s worker=%s timeout=%ss",
                project.project.id,
                worker.name,
                healthcheck_timeout,
            )
            health = driver.check_health(worker, timeout=healthcheck_timeout)
            if cancellation.is_cancelled:
                LOG.info(
                    "reason cancelled during healthcheck project=%s worker=%s reason=%s",
                    project.project.id,
                    worker.name,
                    cancellation.reason,
                )
                return "cancelled"
            if lease.failure is not None:
                LOG.warning(
                    "heartbeat lost during reason healthcheck project=%s worker=%s status=%s",
                    project.project.id,
                    worker.name,
                    lease.failure.status_code,
                )
                return "failed"
            if not health.ok:
                LOG.warning(
                    "worker unhealthy project=%s worker=%s status=%s detail=%s",
                    project.project.id,
                    worker.name,
                    health.status,
                    health.detail,
                )
                return "unhealthy"
        open_intents = [
            {
                "id": intent.id,
                "from": intent.from_,
                "description": intent.description,
                "worker": intent.worker,
            }
            for intent in project.intents
            if intent.to is None
        ]
        covered_text = "\n".join(
            f"- {intent.id}: {intent.description}" + (f" (concluded -> {intent.to})" if intent.to else " (open)")
            for intent in project.intents
        ) or "- (none)"
        allowed_fact_ids = [fact.id for fact in project.facts if fact.id != "goal"]
        LOG.debug(
            "reason context prepared project=%s worker=%s facts=%s allowed_fact_ids=%s hints=%s open_intents=%s",
            project.project.id,
            worker.name,
            len(project.facts),
            len(allowed_fact_ids),
            len(project.hints),
            len(open_intents),
        )
        prompt = render_prompt(
            load_prompt(config.runtime.prompt_group, "reason.md"),
            {
                "graph_yaml": write_graph_snapshot_reference(
                    container_manager,
                    container_name,
                    export_yaml.strip(),
                    phase="reason_execute",
                ),
                "fact_ids": format_fact_ids(allowed_fact_ids),
                "open_intents": format_open_intents(open_intents),
                "covered_intents": covered_text,
                "max_intents": str(config.tasks.reason.max_intents),
            },
        )

        existing_descriptions = [intent.description for intent in project.intents]

        def attempt(prompt_text: str):
            """Run the reason model once; return (kind, data, error_message_or_None)."""
            session = driver.prepare_session()
            command = driver.build_execute(worker, prompt_text, session)
            execute_started = time.perf_counter()
            result = run_worker_process(
                container_manager,
                container_name,
                worker,
                command.argv,
                phase="reason_execute",
                timeout_seconds=config.tasks.reason.timeout,
                lease=lease,
                cancellation=cancellation,
            )
            execute_ms = int((time.perf_counter() - execute_started) * 1000)
            total_ms = int((time.perf_counter() - task_started) * 1000)
            session = driver.extract_session(session, result.stdout, result.stderr)
            cancelled = cancel_reason(result, cancellation)
            if cancelled is not None:
                LOG.info(
                    "reason cancelled project=%s worker=%s reason=%s execute_ms=%s",
                    project.project.id,
                    worker.name,
                    cancelled,
                    execute_ms,
                )
                return "cancelled", None, None
            if lease.failure is not None:
                LOG.warning(
                    "heartbeat lost during reason project=%s worker=%s status=%s execute_ms=%s",
                    project.project.id,
                    worker.name,
                    lease.failure.status_code,
                    execute_ms,
                )
                return "failed", None, "heartbeat_lost"
            if did_timeout(result):
                LOG.warning(
                    "reason timed out project=%s worker=%s execute_ms=%s total_ms=%s stdout_preview=%s stderr_preview=%s",
                    project.project.id,
                    worker.name,
                    execute_ms,
                    total_ms,
                    preview(result.stdout),
                    preview(result.stderr),
                )
                return "failed", None, "timeout"
            if result.returncode != 0:
                LOG.warning(
                    "reason command failed project=%s worker=%s code=%s execute_ms=%s total_ms=%s stdout_preview=%s stderr_preview=%s",
                    project.project.id,
                    worker.name,
                    result.returncode,
                    execute_ms,
                    total_ms,
                    preview(result.stdout),
                    preview(result.stderr),
                )
                return "failed", None, "command_failed"
            try:
                model_output = driver.extract_response_text(result.stdout, result.stderr)
                payload = parse_json_output(model_output)
                kind, data = validate_reason_payload(
                    payload, open_intents_empty=not open_intents, max_intents=config.tasks.reason.max_intents,
                )
            except Exception as exc:
                LOG.warning(
                    "reason parse failed project=%s worker=%s error=%s execute_ms=%s total_ms=%s stdout_preview=%s stderr_preview=%s",
                    project.project.id,
                    worker.name,
                    exc,
                    execute_ms,
                    total_ms,
                    preview(result.stdout),
                    preview(result.stderr),
                )
                return "failed", None, "parse_failed"
            if kind == "rejected":
                LOG.warning(
                    "reason rejected project=%s worker=%s execute_ms=%s total_ms=%s stdout_preview=%s",
                    project.project.id,
                    worker.name,
                    execute_ms,
                    total_ms,
                    preview(result.stdout),
                )
                return "rejected", None, None
            return kind, data, None

        def handle_complete(data: dict) -> str:
            response = client.complete(project.project.id, data["from"], data["description"], worker.name)
            if response.status_code == 403:
                LOG.info("project became inactive during reason complete project=%s worker=%s", project.project.id, worker.name)
                return "success"
            if not response.ok:
                LOG.warning(
                    "reason complete write failed project=%s worker=%s status=%s body=%s",
                    project.project.id,
                    worker.name,
                    response.status_code,
                    response.text,
                )
                return "failed"
            LOG.info(
                "project completed project=%s worker=%s from=%s total_ms=%s",
                project.project.id,
                worker.name,
                data["from"],
                int((time.perf_counter() - task_started) * 1000),
            )
            return "success"

        def create_intents(intents: list[dict]) -> int:
            created = 0
            for intent_data in intents:
                response = client.create_intent(project.project.id, intent_data["from"], intent_data["description"], worker.name)
                if response.status_code == 403:
                    LOG.info("project became inactive during reason intent create project=%s worker=%s created=%s", project.project.id, worker.name, created)
                    return created
                if response.status_code == 409:
                    LOG.info("reason intent lost race project=%s worker=%s from=%s", project.project.id, worker.name, intent_data["from"])
                    continue
                if not response.ok:
                    LOG.warning(
                        "reason intent write failed project=%s worker=%s status=%s body=%s",
                        project.project.id,
                        worker.name,
                        response.status_code,
                        response.text,
                    )
                    continue
                created += 1
                LOG.info(
                    "reason created intent project=%s worker=%s from=%s description=%s",
                    project.project.id,
                    worker.name,
                    intent_data["from"],
                    intent_data["description"],
                )
            return created

        def finish_intents(intents: list[dict]) -> str:
            created = create_intents(intents)
            LOG.info(
                "reason finished project=%s worker=%s created_intents=%s/%s total_ms=%s",
                project.project.id,
                worker.name,
                created,
                len(intents),
                int((time.perf_counter() - task_started) * 1000),
            )
            if created == 0 and intents:
                # real API/race failures, not duplicates
                return "failed"
            return "success"

        kind, data, fail = attempt(prompt)
        if fail is not None:
            LOG.warning("reason failed project=%s worker=%s reason=%s", project.project.id, worker.name, fail)
            return "failed"
        if kind == "cancelled":
            return "cancelled"
        if kind == "complete":
            return handle_complete(data)
        if kind == "rejected":
            return "rejected"
        if kind == "intents":
            if not data:
                LOG.info(
                    "reason proposed no intents project=%s worker=%s total_ms=%s",
                    project.project.id,
                    worker.name,
                    int((time.perf_counter() - task_started) * 1000),
                )
                return "success"
            survivors = [d for d in data if not _is_duplicate_intent(d["description"], existing_descriptions)]
            if not survivors:
                LOG.warning(
                    "reason proposed only duplicate intents project=%s worker=%s attempted=%s; strict retry with covered list",
                    project.project.id,
                    worker.name,
                    len(data),
                )
                strict_prompt = render_prompt(
                    load_prompt(config.runtime.prompt_group, "reason.md"),
                    {
                        "graph_yaml": write_graph_snapshot_reference(
                            container_manager, container_name, export_yaml.strip(), phase="reason_execute",
                        ),
                        "fact_ids": format_fact_ids(allowed_fact_ids),
                        "open_intents": format_open_intents(open_intents),
                        "covered_intents": covered_text
                        + "\n\nHard rule: every intent above is already covered. If you have nothing genuinely new, return empty data (no intents) instead of repeating one.",
                        "max_intents": str(config.tasks.reason.max_intents),
                    },
                )
                kind2, data2, fail2 = attempt(strict_prompt)
                if fail2 is not None:
                    LOG.warning("reason strict retry failed project=%s worker=%s reason=%s", project.project.id, worker.name, fail2)
                    return "failed"
                if kind2 == "cancelled":
                    return "cancelled"
                if kind2 == "complete":
                    return handle_complete(data2)
                if kind2 == "rejected":
                    return "rejected"
                if kind2 == "intents" and data2:
                    survivors = [d for d in data2 if not _is_duplicate_intent(d["description"], existing_descriptions)]
                else:
                    survivors = []
            if not survivors:
                LOG.warning(
                    "reason created no intents project=%s worker=%s (all duplicates or empty) — not re-proposing; waiting for a new fact/open-intent change",
                    project.project.id,
                    worker.name,
                )
                return "success"
            return finish_intents(survivors)
        LOG.info(
            "reason finished without graph change project=%s worker=%s total_ms=%s",
            project.project.id,
            worker.name,
            int((time.perf_counter() - task_started) * 1000),
        )
        return "success"
    finally:
        lease.stop()
        best_effort_release_reason(client, project.project.id, worker.name)
