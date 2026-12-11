"""Performance tester: a light latency probe, deliberately NOT a load test.

It sends a handful of sequential GETs (3 to 10, spaced by the per-host rate limiter),
measures response times and compares them with a threshold. Heavy load against a target
is a denial-of-service risk, so it is out of scope for an automatic agent.
Each request opens a fresh connection, so the numbers are pessimistic, never flattering.
"""

from typing import Any

from qa_agent.analysis.perf_rules import latency_stats
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import Tally, traced
from qa_agent.graph.nodes.tester_common import http_get, run_cases
from qa_agent.graph.state import RunState
from qa_agent.models.checks import PerfCheck
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.plan import TestCase
from qa_agent.models.results import TestResult
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import RunContext, ToolFailed


def make_performance_tester(deps: GraphDeps):
    system = load_prompt("performance_tester").text

    def execute(
        ctx: RunContext, tally: Tally, case: TestCase, check: PerfCheck, base_url: str
    ) -> TestResult:
        times: list[int] = []
        wrong_status: list[int] = []
        evidence: list[str] = []
        failures = 0
        for _ in range(check.samples):
            try:
                outcome = http_get(deps, ctx, tally, "performance", base_url + check.path)
            except ToolFailed as exc:
                tally.tool_calls += exc.attempts
                failures += 1
                continue
            evidence.append(outcome.evidence_id)
            times.append(int(outcome.facts["elapsed_ms"]))
            if outcome.facts["status"] != check.expected_status:
                wrong_status.append(outcome.facts["status"])

        if not times:
            raise ToolFailed("every sample failed", attempts=0)
        stats = latency_stats(times)
        problems = []
        if stats.p95_ms > check.max_p95_ms:
            problems.append(f"p95 {stats.p95_ms}ms is over the {check.max_p95_ms}ms limit")
        if wrong_status:
            seen = sorted(set(wrong_status))
            problems.append(
                f"{len(wrong_status)} of {check.samples} replies were {seen}, "
                f"not {check.expected_status}"
            )
        if failures:
            problems.append(f"{failures} of {check.samples} requests failed")
        text = (
            f"GET {check.path} x{check.samples}: min {stats.min_ms}ms, median {stats.median_ms}ms, "
            f"p95 {stats.p95_ms}ms, max {stats.max_ms}ms (limit {check.max_p95_ms}ms)"
        )
        return TestResult(
            test_id=case.id,
            status=TestStatus.FAILED if problems else TestStatus.PASSED,
            actual_result=text + ("; " + "; ".join(problems) if problems else ""),
            evidence_ids=evidence,
            duration_ms=sum(times),
        )

    def performance_tester(state: RunState) -> dict[str, Any]:
        return run_cases(
            deps, state, agent="performance", test_type=TestType.PERFORMANCE, system=system,
            schema=PerfCheck, execute=execute,
        )  # fmt: skip

    return traced(deps, "performance", performance_tester)
