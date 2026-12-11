"""The safety wrapper: the single gate every tool call passes through.

Steps (from the Low Level Design):

 1. run is active and budget has room      6. run the tool with a timeout (+ retries)
 2. host is allowlisted                    7. redact personal data
 3. method/action policy                   8. store evidence and its SHA-256 hash
 4. per-host rate limit                    9. record an agent event with timing
 5. fetch credentials from the vault      10. return a short summary + evidence id

Agents never receive a raw tool, only ``SafetyWrapper.call``. The credential is
handed to the tool function and scrubbed from everything that comes back.
"""

import hashlib
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Any, Protocol

from qa_agent.models.enums import EvidenceKind
from qa_agent.tools.safety.budget import RunBudget
from qa_agent.tools.safety.errors import (
    BudgetExceeded,
    RunNotActive,
    SafetyViolation,
    SecretUnavailable,
    ToolFailed,
    TransientToolError,
)
from qa_agent.tools.safety.policy import check_action_allowed, check_host_allowed
from qa_agent.tools.safety.ratelimit import RateLimiter
from qa_agent.tools.safety.redaction import REDACTED, redact_text, redact_value

SUMMARY_MAX_CHARS = 300


# --- data passed in and out ---------------------------------------------------
@dataclass(frozen=True)
class ToolRequest:
    tool: str
    url: str
    method: str = "GET"
    body: str | None = None
    credentials_ref: str | None = None  # a vault *name*, never the secret
    timeout_s: float | None = None  # overrides the wrapper default for slow tools


@dataclass(frozen=True)
class ToolRaw:
    """What a tool function returns to the wrapper (never directly to an agent)."""

    kind: EvidenceKind
    content: str
    summary: str
    # Small machine-readable observations (e.g. {"status": 200}). Node code, not the
    # LLM, derives pass/fail from these, so results are never inferred.
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolOutcome:
    """The only thing an agent sees."""

    summary: str
    evidence_id: str
    facts: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1  # tool calls spent, retries included (feeds budget_used)


@dataclass(frozen=True)
class EvidenceRef:
    id: str
    sha256: str
    uri: str


@dataclass(frozen=True)
class AgentEvent:
    run_id: str
    agent: str
    event_type: str  # node_start | node_end | tool_call | error | budget_stop
    tool_name: str | None = None
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)
    latency_ms: int | None = None
    error: str | None = None


@dataclass
class RunContext:
    """Everything the wrapper needs to know about the run it is guarding."""

    run_id: str
    allowed_hosts: frozenset[str]
    budget: RunBudget
    allow_destructive: bool = False
    # Hosts only the repository tool may reach (for example github.com). Never usable by
    # the site testers, whose calls are checked against ``allowed_hosts`` alone.
    repo_hosts: frozenset[str] = frozenset()
    stop_event: threading.Event = field(default_factory=threading.Event)

    @property
    def is_active(self) -> bool:
        return not self.stop_event.is_set()


# --- collaborators (swapped for real implementations later) -------------------
class SecretProvider(Protocol):
    def get(self, ref: str) -> str: ...


class EvidenceStore(Protocol):
    def save(
        self, run_id: str, kind: EvidenceKind, content: bytes, summary: str
    ) -> EvidenceRef: ...


class EventSink(Protocol):
    def record(self, event: AgentEvent) -> None: ...


ToolFn = Callable[[ToolRequest, str | None], ToolRaw]


# --- the wrapper ----------------------------------------------------------------
class SafetyWrapper:
    def __init__(
        self,
        *,
        secrets: SecretProvider,
        evidence: EvidenceStore,
        events: EventSink,
        rate_limiter: RateLimiter,
        timeout_s: float = 30.0,
        max_retries: int = 2,
        backoff_s: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._secrets = secrets
        self._evidence = evidence
        self._events = events
        self._rate_limiter = rate_limiter
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._backoff_s = backoff_s
        self._sleep = sleep
        self._clock = clock
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool")

    def call(
        self, ctx: RunContext, agent: str, request: ToolRequest, tool_fn: ToolFn
    ) -> ToolOutcome:
        started = self._clock()
        try:
            self._guard(ctx, request)  # steps 1-4
            secret = self._fetch_secret(request.credentials_ref)  # 5
            raw, attempts = self._run_with_retries(ctx, request, tool_fn, secret)  # 6
        except SafetyViolation as exc:
            self._log_refusal(ctx, agent, request, exc, started)
            raise
        except ToolFailed as exc:
            self._log(ctx, agent, "error", request, started, error=str(exc))
            raise

        content = self._scrub(raw.content, secret)  # 7
        summary = self._scrub(raw.summary, secret)[:SUMMARY_MAX_CHARS]
        ref = self._evidence.save(ctx.run_id, raw.kind, content.encode("utf-8"), summary)  # 8
        observed = {"status": raw.facts["status"]} if "status" in raw.facts else {}
        self._log(
            ctx, agent, "tool_call", request, started, output={"evidence_id": ref.id, **observed}
        )  # 9
        facts = redact_value(raw.facts)
        return ToolOutcome(
            summary=summary, evidence_id=ref.id, facts=facts, attempts=attempts
        )  # 10

    # -- steps 1-4 ---------------------------------------------------------------
    def _guard(self, ctx: RunContext, request: ToolRequest) -> None:
        if not ctx.is_active:
            raise RunNotActive("run was stopped")
        ctx.budget.ensure_room()
        hosts = ctx.repo_hosts if request.tool == "repo_scanner" else ctx.allowed_hosts
        host = check_host_allowed(request.url, hosts)
        check_action_allowed(request.method, request.url, request.body, ctx.allow_destructive)
        self._rate_limiter.acquire(host)

    # -- step 6 --------------------------------------------------------------------
    def _run_with_retries(
        self, ctx: RunContext, request: ToolRequest, tool_fn: ToolFn, secret: str | None
    ) -> tuple[ToolRaw, int]:
        last_error = "unknown error"
        for attempt in range(self._max_retries + 1):
            ctx.budget.reserve_tool_call()  # every attempt counts against the budget
            try:
                future = self._pool.submit(tool_fn, request, secret)
                try:
                    return future.result(timeout=request.timeout_s or self._timeout_s), attempt + 1
                except FutureTimeout as exc:
                    raise TransientToolError(
                        f"timed out after {request.timeout_s or self._timeout_s}s"
                    ) from exc
            except TransientToolError as exc:
                last_error = str(exc)
                if attempt < self._max_retries:
                    self._sleep(self._backoff_s * (attempt + 1))  # increasing waits
        raise ToolFailed(
            f"{request.tool} failed after {self._max_retries + 1} attempts: {last_error}",
            attempts=self._max_retries + 1,
        )

    # -- helpers -------------------------------------------------------------------
    def _fetch_secret(self, ref: str | None) -> str | None:
        if not ref:
            return None
        try:
            return self._secrets.get(ref)
        except LookupError as exc:  # KeyError included
            # Name only: the message must never contain a secret value.
            raise SecretUnavailable(f"credential '{ref}' is not available") from exc

    @staticmethod
    def _scrub(text: str, secret: str | None) -> str:
        if secret:
            text = text.replace(secret, REDACTED)
        return redact_text(text)

    def _log_refusal(
        self,
        ctx: RunContext,
        agent: str,
        request: ToolRequest,
        exc: SafetyViolation,
        started: float,
    ) -> None:
        kind = "budget_stop" if isinstance(exc, BudgetExceeded) else "error"
        self._log(ctx, agent, kind, request, started, error=f"{exc.code}: {exc.message}")

    def _log(
        self,
        ctx: RunContext,
        agent: str,
        event_type: str,
        request: ToolRequest,
        started: float,
        *,
        output: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        self._events.record(
            AgentEvent(
                run_id=ctx.run_id,
                agent=agent,
                event_type=event_type,
                tool_name=request.tool,
                input=redact_value({"method": request.method, "url": request.url}),
                output=output or {},
                latency_ms=int((self._clock() - started) * 1000),
                error=redact_text(error) if error else None,
            )
        )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
