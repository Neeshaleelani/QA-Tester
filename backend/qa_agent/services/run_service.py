"""Runs the agent graph in the background and keeps the database in step with it.

The graph does the thinking; this service does the bookkeeping:

* drives ``graph.stream`` in a worker thread and saves progress after every node;
* pauses at the approval gate and continues when a person decides;
* resumes unfinished runs from their last checkpoint after a crash or restart.

Nodes never touch the database (LLD rule). This service reads the graph's saved
state and writes it through the repositories, so the state and the tables never
disagree.
"""

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from langgraph.types import Command

from qa_agent.config.settings import Settings
from qa_agent.db.repositories import FINISHED, IN_FLIGHT, Repositories
from qa_agent.db.tables import RunRow, TargetRow
from qa_agent.graph import GraphDeps, initial_state
from qa_agent.llm.unconfigured import LLMNotConfigured, UnconfiguredLLM
from qa_agent.models.enums import RunStatus, TestType
from qa_agent.models.request import Budgets, TestRequest
from qa_agent.tools.safety import AgentEvent

log = logging.getLogger(__name__)


class ServiceError(Exception):
    """Base for errors the API turns into a clear HTTP response."""

    status_code = 400


class NotFound(ServiceError):
    status_code = 404


class Conflict(ServiceError):
    status_code = 409


class Forbidden(ServiceError):
    status_code = 403


class Unavailable(ServiceError):
    status_code = 503


class InvalidRequest(ServiceError):
    status_code = 422


@dataclass(frozen=True)
class NewRun:
    scope: list[TestType]
    approval_required: bool = True
    token_budget: int | None = None
    tool_call_budget: int | None = None


def _now() -> datetime:
    return datetime.now(UTC)


class RunService:
    def __init__(
        self, *, repos: Repositories, graph: Any, deps: GraphDeps, settings: Settings
    ) -> None:
        self._repos = repos
        self._graph = graph
        self._deps = deps
        self._settings = settings
        self._pool = ThreadPoolExecutor(
            max_workers=settings.worker_threads, thread_name_prefix="run"
        )
        self._futures: list[Future] = []
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ public API
    @property
    def llm_configured(self) -> bool:
        return not isinstance(self._deps.llm, UnconfiguredLLM)

    def create_run(
        self, *, target_id: str, new: NewRun, requested_by: str, idempotency_key: str | None
    ) -> tuple[RunRow, bool]:
        """Create a run and queue it. Returns ``(run, created)``; a repeated idempotency
        key returns the original run instead of starting a duplicate."""
        if idempotency_key:
            existing = self._repos.runs.by_idempotency_key(idempotency_key)
            if existing:
                return existing, False
        if not self.llm_configured:
            raise Unavailable("No LLM is configured, so runs cannot start yet.")

        target = self._repos.targets.get(target_id)
        if target is None:
            raise NotFound("target not found")
        if not target.is_allowlisted:
            raise Forbidden("target is not allowlisted; ask an admin to approve it")

        if TestType.CODE in new.scope and not target.repo_url:
            raise InvalidRequest("this target has no repo_url, so the code scan cannot run")

        token_budget = new.token_budget or self._settings.default_token_budget
        call_budget = new.tool_call_budget or self._settings.default_tool_call_budget
        if token_budget > self._settings.max_token_budget:
            raise InvalidRequest(
                f"token_budget exceeds the maximum {self._settings.max_token_budget}"
            )
        if call_budget > self._settings.max_tool_call_budget:
            raise InvalidRequest(
                f"tool_call_budget exceeds the maximum {self._settings.max_tool_call_budget}"
            )

        run = self._repos.runs.create(
            target_id=target.id,
            requested_by=requested_by,
            scope=[t.value for t in new.scope],
            approval_required=new.approval_required,
            token_budget=token_budget,
            tool_call_budget=call_budget,
            idempotency_key=idempotency_key,
        )
        self._submit(self._start, run.id)
        return run, True

    def approve_plan(self, run_id: str, by: str) -> None:
        self._decide(run_id, by, {"action": "approve"}, status="approved", feedback=None)

    def reject_plan(
        self, run_id: str, by: str, feedback: str | None, *, edit: bool = False
    ) -> None:
        decision = {"action": "edit" if edit else "reject", "feedback": feedback}
        self._decide(run_id, by, decision, status="rejected", feedback=feedback)

    def stop(self, run_id: str) -> None:
        run = self._must_get(run_id)
        if run.status in FINISHED:
            raise Conflict(f"run is already {run.status.value}")
        ctx = self._deps.contexts.get(run_id)
        if run.status in IN_FLIGHT and ctx is not None:
            ctx.stop_event.set()  # the worker finishes cleanly and reports what exists
            return
        # No worker is running it (waiting for approval, queued, or orphaned): stop directly.
        self._repos.runs.finish(run_id, RunStatus.STOPPED, None, "stopped by a person")

    def resume_unfinished(self) -> list[str]:
        """Call at startup. Picks up runs a crashed process left behind."""
        resumed = []
        for run in self._repos.runs.in_flight():
            self._submit(self._resume, run.id)
            resumed.append(run.id)
        for run in self._repos.runs.queued():
            self._submit(self._start, run.id)
            resumed.append(run.id)
        return resumed

    def wait_idle(self, timeout: float = 30.0) -> None:
        """Block until all background work has finished (used by tests and shutdown)."""
        with self._lock:
            pending = list(self._futures)
        wait(pending, timeout=timeout)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=False)

    # ------------------------------------------------------------------ internals
    def _must_get(self, run_id: str) -> RunRow:
        run = self._repos.runs.get(run_id)
        if run is None:
            raise NotFound("run not found")
        return run

    def _submit(self, fn, *args) -> None:
        future = self._pool.submit(fn, *args)
        with self._lock:
            self._futures.append(future)

    def _config(self, run_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": run_id}}

    def _build_request(self, run: RunRow, target: TargetRow) -> TestRequest:
        return TestRequest(
            target_url=target.base_url,
            environment=target.environment,
            scope=[TestType(s) for s in run.scope],
            credentials_ref=target.auth_secret_ref,
            budgets=Budgets(token_budget=run.token_budget, tool_call_budget=run.tool_call_budget),
            approval_required=run.approval_required,
            repo_url=target.repo_url,
        )

    def _ensure_context(self, run: RunRow) -> TestRequest:
        """(Re)build the run's safety context. It is not saved in the checkpoint on purpose:
        it holds threads and the allowlist, and the allowlist must come from the targets
        table, never from saved state."""
        target = self._repos.targets.get(run.target_id)
        request = self._build_request(run, target)
        ctx = self._deps.contexts.get(run.id)
        if ctx is None:
            host = urlsplit(target.base_url).hostname or ""
            ctx = self._deps.register_run(
                run.id,
                request,
                frozenset({host.lower()}) if target.is_allowlisted else frozenset(),
                allow_destructive=target.allow_destructive,
                repo_hosts=frozenset({"github.com"}) if target.repo_url else frozenset(),
            )
            ctx.budget.tokens_used = run.tokens_used  # carry spend across a restart
            ctx.budget.tool_calls_used = run.tool_calls_used
        return request

    def _decide(self, run_id: str, by: str, decision: dict, *, status: str, feedback: str | None):
        run = self._must_get(run_id)
        # Compare-and-set: of two people deciding at once, exactly one wins.
        if not self._repos.runs.transition(
            run_id,
            (RunStatus.AWAITING_APPROVAL,),
            RunStatus.PLANNING if decision["action"] != "approve" else RunStatus.RUNNING,
        ):
            raise Conflict(f"run is {run.status.value}, not waiting for approval")
        self._repos.plans.decide(run_id, status, by, feedback)
        self._ensure_context(run)
        self._submit(self._drive, run_id, Command(resume=decision))

    # -- worker-thread entry points ---------------------------------------------------
    def _start(self, run_id: str) -> None:
        run = self._must_get(run_id)
        request = self._ensure_context(run)
        self._repos.runs.sync(run_id, started_at=_now(), status=RunStatus.PLANNING)
        self._drive(run_id, initial_state(run_id, request))

    def _resume(self, run_id: str) -> None:
        run = self._must_get(run_id)
        self._ensure_context(run)
        saved = self._graph.get_state(self._config(run_id))
        if not saved.values:  # crashed before the first checkpoint: start from the beginning
            return self._start(run_id)
        log.info("resuming run %s from its last checkpoint", run_id)
        self._drive(run_id, None)  # None = continue from the checkpoint

    def _drive(self, run_id: str, graph_input: Any) -> None:
        config = self._config(run_id)
        try:
            paused = False
            for update in self._graph.stream(graph_input, config, stream_mode="updates"):
                if "__interrupt__" in update:
                    paused = True
                    continue
                self._sync_live(run_id, update)
            self._sync(run_id, config)
            if not paused:
                self._finish(run_id, config)
        except Exception as exc:
            log.exception("run %s failed", run_id)
            self._repos.events.add(
                run_id=run_id,
                agent="service",
                event_type="error",
                error=f"{type(exc).__name__}: {exc}",
            )
            self._repos.runs.finish(run_id, RunStatus.FAILED, None, f"{type(exc).__name__}: {exc}")

    def _sync_live(self, run_id: str, update: dict[str, Any]) -> None:
        """Keep the run record current while the graph runs.

        ``get_state`` is one step behind during streaming (the checkpoint of a node is
        written after its update is delivered), so a long tester would leave the record
        showing the start of the run. The node's own update, plus the live budget counters,
        are always current. ``_sync`` still writes the exact final state afterwards.
        """
        ctx = self._deps.contexts.get(run_id)
        fields: dict[str, Any] = {}
        if ctx:
            fields["tokens_used"] = ctx.budget.tokens_used
            fields["tool_calls_used"] = ctx.budget.tool_calls_used
        stopped = bool(ctx and ctx.stop_event.is_set())
        for out in update.values():
            if not isinstance(out, dict):
                continue
            if out.get("status") and not stopped:  # never overwrite a stop request
                fields["status"] = out["status"]
            if out.get("plan") is not None:
                self._repos.plans.save_draft(run_id, out.get("plan_round", 1), out["plan"])
        if fields:
            self._repos.runs.sync(run_id, **fields)

    def _sync(self, run_id: str, config: dict[str, Any]) -> None:
        values = self._graph.get_state(config).values
        if not values:
            return
        fields: dict[str, Any] = {
            "tokens_used": values["budget_used"]["tokens"],
            "tool_calls_used": values["budget_used"]["tool_calls"],
        }
        ctx = self._deps.contexts.get(run_id)
        if not (ctx and ctx.stop_event.is_set()):  # never overwrite a stop request
            fields["status"] = values["status"]
        self._repos.runs.sync(run_id, **fields)
        plan = values.get("plan")
        if plan is not None:
            self._repos.plans.save_draft(run_id, values.get("plan_round", 1), plan)

    def _finish(self, run_id: str, config: dict[str, Any]) -> None:
        values = self._graph.get_state(config).values
        ctx = self._deps.contexts.get(run_id)
        report = values.get("report_draft")
        findings = values.get("findings", [])
        if findings:
            self._repos.findings.replace_for_run(run_id, findings)

        if ctx and ctx.stop_event.is_set():
            status, error = RunStatus.STOPPED, "stopped by a person"
        elif values["status"] == RunStatus.COMPLETE:
            status, error = RunStatus.COMPLETE, None
        elif values["status"] == RunStatus.FAILED:
            msgs = [e.message for e in values.get("errors", [])]
            status, error = RunStatus.FAILED, "; ".join(msgs) or "the run failed"
        else:  # the graph ended without a report, e.g. the plan was rejected three times
            status, error = RunStatus.STOPPED, "the plan was not approved"
        self._repos.runs.finish(run_id, status, report.verdict if report else None, error)
        self._deps.events.record(AgentEvent(run_id=run_id, agent="service", event_type="node_end"))


__all__ = [
    "Conflict",
    "Forbidden",
    "InvalidRequest",
    "LLMNotConfigured",
    "NewRun",
    "NotFound",
    "RunService",
    "ServiceError",
    "Unavailable",
]
