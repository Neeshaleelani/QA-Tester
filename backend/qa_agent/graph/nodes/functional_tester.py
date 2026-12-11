"""Functional tester: opens the page in a REAL browser and does what a user would.

The model turns a test case into a short list of steps (click, fill, expect_*). Code
checks each step against the safety policy, runs them through the browser tool (which
sits behind the safety wrapper) and decides pass/fail from what the browser observed.
A failing scenario is repeated once; a different result the second time means Flaky.
"""

from dataclasses import replace
from typing import Any

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import Tally, traced
from qa_agent.graph.nodes.tester_common import run_cases
from qa_agent.graph.state import RunState
from qa_agent.models.checks import FunctionalCheck
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.plan import TestCase
from qa_agent.models.results import TestResult
from qa_agent.prompts import load_prompt
from qa_agent.tools.browser import encode_payload
from qa_agent.tools.safety import RunContext, ToolOutcome, ToolRequest
from qa_agent.tools.safety.policy import check_ui_step_allowed
from qa_agent.tools.safety.wrapper import ToolFn

CONFIRMATION_RUNS = 1


def _passed(facts: dict[str, Any]) -> bool:
    return (
        facts["status"] < 400
        and facts["steps_ok"] == facts["steps_total"]
        and not facts["page_errors"]
    )


def _describe(path: str, facts: dict[str, Any]) -> str:
    parts = [f"opened {path} (HTTP {facts['status']}, title '{facts['title']}')"]
    parts.append(f"steps passed {facts['steps_ok']}/{facts['steps_total']}")
    failed = facts["failed_step"]
    if failed:
        what = f"{failed['action']} '{failed.get('target') or failed.get('value')}'"
        parts.append(f"failed at {what}: {failed.get('error', 'unknown')}")
    if facts["page_errors"]:
        parts.append(f"{len(facts['page_errors'])} JavaScript error(s): {facts['page_errors'][0]}")
    if facts["blocked_hosts"]:
        parts.append("blocked non-allowlisted hosts: " + ", ".join(facts["blocked_hosts"]))
    return "; ".join(parts)


def make_functional_tester(deps: GraphDeps, browser_tool: ToolFn):
    system = load_prompt("functional_tester").text

    def execute(
        ctx: RunContext, tally: Tally, case: TestCase, check: FunctionalCheck, base_url: str
    ) -> TestResult:
        steps = [s.model_dump(exclude_none=True) for s in check.steps]
        for step in check.steps:  # raises ActionBlocked -> "blocked by safety rules"
            check_ui_step_allowed(step.action, step.target, ctx.allow_destructive)
        request = ToolRequest(
            tool="browser",
            url=base_url + check.path,
            method="GET",
            body=encode_payload(steps, ctx.allowed_hosts),
        )

        def attempt() -> ToolOutcome:
            meta = {"run_id": ctx.run_id, "test_id": case.id, "title": case.title}
            tries = len(attempts_made) + 1
            body = encode_payload(steps, ctx.allowed_hosts, meta | {"attempt": tries})
            outcome = deps.wrapper.call(
                ctx, "functional", replace(request, body=body), browser_tool
            )
            attempts_made.append(1)
            tally.tool_calls += outcome.attempts
            return outcome

        attempts_made: list[int] = []
        outcomes = [attempt()]
        if not _passed(outcomes[0].facts):
            for _ in range(CONFIRMATION_RUNS):
                outcomes.append(attempt())
        verdicts = [_passed(o.facts) for o in outcomes]
        status = (
            TestStatus.PASSED
            if all(verdicts)
            else TestStatus.FLAKY
            if any(verdicts)
            else TestStatus.FAILED
        )
        return TestResult(
            test_id=case.id,
            status=status,
            actual_result=_describe(check.path, outcomes[-1].facts),
            evidence_ids=[o.evidence_id for o in outcomes],
            duration_ms=sum(o.facts.get("elapsed_ms", 0) for o in outcomes),
        )

    def functional_tester(state: RunState) -> dict[str, Any]:
        return run_cases(
            deps, state, agent="functional", test_type=TestType.FUNCTIONAL, system=system,
            schema=FunctionalCheck, execute=execute,
        )  # fmt: skip

    return traced(deps, "functional", functional_tester)
