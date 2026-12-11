"""The loop shared by the security, performance and functional testers.

For each case of their type: the model turns the case into a small structured check,
then ``execute`` (plain code) runs it through the safety wrapper and decides the result.
Failures become visible gaps ("not tested" plus a reason), never silent skips.
"""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm
from qa_agent.graph.state import RunState
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.plan import TestCase
from qa_agent.models.results import AgentError, TestResult
from qa_agent.tools.safety import (
    AgentEvent,
    BudgetExceeded,
    RunContext,
    SafetyViolation,
    ToolFailed,
    ToolOutcome,
    ToolRequest,
    redact_value,
)

Execute = Callable[[RunContext, Tally, TestCase, Any, str], TestResult]


def not_tested(test_id: str, reason: str) -> TestResult:
    return TestResult(test_id=test_id, status=TestStatus.NOT_TESTED, not_tested_reason=reason)


def announce_result(
    deps: GraphDeps, run_id: str, agent: str, case: TestCase, result: TestResult
) -> None:
    """Tell the live view (and the audit trail) that one test just finished."""
    deps.events.record(
        AgentEvent(
            run_id=run_id,
            agent=agent,
            event_type="test_result",
            input={
                "test_id": case.id,
                "title": case.title,
                "risk": case.risk_level.value,
                "test_type": case.test_type.value,
            },
            output=redact_value(
                {
                    "status": result.status.value,
                    "detail": (result.actual_result or result.not_tested_reason or "")[:240],
                }
            ),
        )
    )


def http_get(deps: GraphDeps, ctx: RunContext, tally: Tally, agent: str, url: str) -> ToolOutcome:
    """One read-only GET through the wrapper. No credentials: probes never carry secrets."""
    outcome = deps.wrapper.call(
        ctx, agent, ToolRequest(tool="http_client", url=url, method="GET"), deps.http_tool
    )
    tally.tool_calls += outcome.attempts
    return outcome


def run_cases(
    deps: GraphDeps,
    state: RunState,
    *,
    agent: str,
    test_type: TestType,
    system: str,
    schema: type[BaseModel],
    execute: Execute,
) -> dict[str, Any]:
    ctx = deps.ctx_for(state["run_id"])
    base_url = str(state["request"].target_url).rstrip("/")
    tally = Tally()
    results: list[TestResult] = []
    errors: list[AgentError] = []
    stopped: str | None = None  # once the budget is gone, remaining cases become gaps

    for case in (c for c in state["plan"].test_cases if c.test_type == test_type):
        if stopped:
            results.append(not_tested(case.id, stopped))
            announce_result(deps, state["run_id"], agent, case, results[-1])
            continue
        try:
            check = call_llm(
                deps, ctx, tally, agent=agent, system=system, user=case.model_dump_json(),
                schema=schema,
            )  # fmt: skip
            results.append(execute(ctx, tally, case, check, base_url))
        except BudgetExceeded as exc:
            stopped = f"run stopped: {exc.message}"
            results.append(not_tested(case.id, stopped))
        except SafetyViolation as exc:
            results.append(not_tested(case.id, f"blocked by safety rules: {exc.message}"))
        except ToolFailed as exc:
            tally.tool_calls += exc.attempts
            errors.append(AgentError(agent=agent, message=str(exc), affected_test_ids=[case.id]))
            results.append(not_tested(case.id, "target unreachable after retries"))
        except NodeFailed as exc:
            errors.append(AgentError(agent=agent, message=str(exc), affected_test_ids=[case.id]))
            results.append(not_tested(case.id, "tester could not interpret this test case"))
        announce_result(deps, state["run_id"], agent, case, results[-1])

    return {"test_results": results, "errors": errors, "budget_used": tally.as_usage()}
