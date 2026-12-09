"""Helpers shared by nodes: tracing, LLM calls with retry, and usage tallies."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.state import BudgetUsed, RunState, usage
from qa_agent.tools.safety import AgentEvent, RunContext

LLM_RETRIES = 2  # LLD: invalid structure -> retry twice, then record an error


class NodeFailed(Exception):
    """A node could not do its job even after retries. Becomes a gap in the report."""


@dataclass
class Tally:
    """Counts what one node spent, reported to ``budget_used`` when the node ends."""

    tokens: int = 0
    tool_calls: int = 0

    def as_usage(self) -> BudgetUsed:
        return usage(self.tokens, self.tool_calls)


def call_llm[T: BaseModel](
    deps: GraphDeps,
    ctx: RunContext,
    tally: Tally,
    *,
    agent: str,
    system: str,
    user: str,
    schema: type[T],
) -> T:
    """Call the LLM, enforcing the token budget and retrying invalid structures."""
    ctx.budget.ensure_room()  # raises BudgetExceeded: no model call once the cap is hit
    for _ in range(LLM_RETRIES + 1):
        try:
            result = deps.llm.structured(agent=agent, system=system, user=user, schema=schema)
        except ValidationError:
            continue
        ctx.budget.record_tokens(result.tokens)
        tally.tokens += result.tokens
        return result.parsed
    raise NodeFailed(f"{agent}: model returned an invalid structure {LLM_RETRIES + 1} times")


def traced(
    deps: GraphDeps, agent: str, node: Callable[[RunState], dict[str, Any]]
) -> Callable[[RunState], dict[str, Any]]:
    """Record node_start / node_end / error events with timing (observability)."""

    def wrapped(state: RunState) -> dict[str, Any]:
        run_id = state["run_id"]
        deps.events.record(AgentEvent(run_id=run_id, agent=agent, event_type="node_start"))
        started = time.perf_counter()
        try:
            update = node(state)
        except Exception as exc:
            deps.events.record(
                AgentEvent(
                    run_id=run_id,
                    agent=agent,
                    event_type="error",
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
            raise
        latency = int((time.perf_counter() - started) * 1000)
        deps.events.record(
            AgentEvent(run_id=run_id, agent=agent, event_type="node_end", latency_ms=latency)
        )
        return update

    return wrapped
