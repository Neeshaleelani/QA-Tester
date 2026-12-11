"""API tester: turns each API test case into an HTTP check, runs it through the safety
wrapper, and decides the result in code.

Division of labour (the key idea of a trustworthy tester):
* the LLM only translates a test case into a concrete request (``ApiCheck``);
* the safety wrapper runs it and returns facts such as the status code;
* plain code compares fact with expectation. Results are observed, never guessed.
"""

from typing import Any

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm, traced
from qa_agent.graph.nodes.tester_common import announce_result
from qa_agent.graph.state import RunState
from qa_agent.models.checks import ApiCheck
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.plan import TestCase
from qa_agent.models.results import AgentError, TestResult
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import (
    BudgetExceeded,
    RunContext,
    SafetyViolation,
    ToolFailed,
    ToolRequest,
)

CONFIRMATION_RUNS = 2  # LLD: a failing test is repeated twice; differing results = Flaky


def _not_tested(test_id: str, reason: str) -> TestResult:
    return TestResult(test_id=test_id, status=TestStatus.NOT_TESTED, not_tested_reason=reason)


def make_api_tester(deps: GraphDeps):
    system = load_prompt("api_tester").text

    def run_check(
        ctx: RunContext,
        tally: Tally,
        case: TestCase,
        check: ApiCheck,
        base_url: str,
        credentials_ref: str | None,
    ) -> TestResult:
        tool_request = ToolRequest(
            tool="http_client",
            url=base_url + check.path,
            method=check.method,
            body=check.body,
            credentials_ref=credentials_ref,
        )

        def attempt():
            outcome = deps.wrapper.call(ctx, "api", tool_request, deps.http_tool)
            tally.tool_calls += outcome.attempts
            return outcome

        outcomes = [attempt()]
        note = ""
        if outcomes[0].facts["status"] != check.expected_status:
            try:
                for _ in range(CONFIRMATION_RUNS):
                    outcomes.append(attempt())
            except ToolFailed as exc:
                tally.tool_calls += exc.attempts
                note = " (could not re-confirm)"
            except SafetyViolation:
                note = " (could not re-confirm)"

        statuses = [o.facts["status"] for o in outcomes]
        passed = [s == check.expected_status for s in statuses]
        if all(passed):
            status = TestStatus.PASSED
        elif any(passed):
            status = TestStatus.FLAKY  # results differed between runs
        else:
            status = TestStatus.FAILED
        return TestResult(
            test_id=case.id,
            status=status,
            actual_result=(
                f"{check.method} {check.path} returned {statuses}; "
                f"expected {check.expected_status}{note}"
            ),
            evidence_ids=[o.evidence_id for o in outcomes],
            duration_ms=sum(o.facts.get("elapsed_ms", 0) for o in outcomes),
        )

    def api_tester(state: RunState) -> dict[str, Any]:
        ctx = deps.ctx_for(state["run_id"])
        request = state["request"]
        base_url = str(request.target_url).rstrip("/")
        tally = Tally()
        results: list[TestResult] = []
        errors: list[AgentError] = []
        stopped: str | None = None  # once the budget is gone, remaining cases become gaps

        for case in (c for c in state["plan"].test_cases if c.test_type == TestType.API):
            if stopped:
                results.append(_not_tested(case.id, stopped))
                announce_result(deps, state["run_id"], "api", case, results[-1])
                continue
            try:
                check = call_llm(
                    deps,
                    ctx,
                    tally,
                    agent="api",
                    system=system,
                    user=case.model_dump_json(),
                    schema=ApiCheck,
                )
                results.append(
                    run_check(ctx, tally, case, check, base_url, request.credentials_ref)
                )
            except BudgetExceeded as exc:
                stopped = f"run stopped: {exc.message}"
                results.append(_not_tested(case.id, stopped))
            except SafetyViolation as exc:
                results.append(_not_tested(case.id, f"blocked by safety rules: {exc.message}"))
            except ToolFailed as exc:
                tally.tool_calls += exc.attempts
                errors.append(
                    AgentError(agent="api", message=str(exc), affected_test_ids=[case.id])
                )
                results.append(_not_tested(case.id, "target unreachable after retries"))
            except NodeFailed as exc:
                errors.append(
                    AgentError(agent="api", message=str(exc), affected_test_ids=[case.id])
                )
                results.append(_not_tested(case.id, "tester could not interpret this test case"))
            announce_result(deps, state["run_id"], "api", case, results[-1])

        return {"test_results": results, "errors": errors, "budget_used": tally.as_usage()}

    return traced(deps, "api", api_tester)
