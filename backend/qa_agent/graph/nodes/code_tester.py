"""Code tester: turns the code scan into test results. No model, no network.

The checks are fixed (analysis/code_rules.CODE_CHECKS). Each becomes one test case with a
result decided by the scan: no issues is a pass, any issue is a fail listing file and line.
"""

from typing import Any

from qa_agent.analysis.code_rules import CODE_CHECKS
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import traced
from qa_agent.graph.nodes.tester_common import announce_result, not_tested
from qa_agent.graph.state import RunState
from qa_agent.models.code import CodeScan
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.plan import TestCase
from qa_agent.models.results import TestResult

SHOWN_ISSUES = 6
CHECK_BY_TITLE = {c.title: c.id for c in CODE_CHECKS}


def code_test_cases(repo_url: str) -> list[TestCase]:
    return [
        TestCase(
            id=f"CODE-{i:02d}",
            test_type=TestType.CODE,
            area=c.area,
            title=c.title,
            steps=[f"Read the source code at {repo_url}", f"Look for: {c.title.lower()}"],
            expected_result=c.expected,
            risk_level=c.risk,
        )
        for i, c in enumerate(CODE_CHECKS, start=1)
    ]


def _line(issue) -> str:
    where = f"{issue.file}:{issue.line}" if issue.file and issue.line else issue.file
    return f"{where} {issue.detail}".strip()


def judge(case: TestCase, scan: CodeScan | None, reason: str) -> TestResult:
    if scan is None:
        return not_tested(case.id, f"the code could not be scanned: {reason}")
    check_id = CHECK_BY_TITLE[case.title]
    if check_id == "route_auth" and not scan.routes:
        return not_tested(case.id, "no web routes were found in the Python code")
    issues = [i for i in scan.issues if i.check_id == check_id]
    evidence = [scan.evidence_id] if scan.evidence_id else []
    if not issues:
        return TestResult(
            test_id=case.id, status=TestStatus.PASSED,
            actual_result=f"scanned {scan.files_scanned} files: nothing found",
            evidence_ids=evidence,
        )  # fmt: skip
    shown = "; ".join(_line(i) for i in issues[:SHOWN_ISSUES])
    more = f" (+{len(issues) - SHOWN_ISSUES} more)" if len(issues) > SHOWN_ISSUES else ""
    return TestResult(
        test_id=case.id, status=TestStatus.FAILED,
        actual_result=f"{len(issues)} problem(s): {shown}{more}", evidence_ids=evidence,
    )  # fmt: skip


def make_code_tester(deps: GraphDeps):
    def code_tester(state: RunState) -> dict[str, Any]:
        scan = state.get("code_scan")
        reason = next(
            (e.message for e in state.get("errors", []) if e.agent == "code_scan"), "unknown"
        )
        results = []
        for case in (c for c in state["plan"].test_cases if c.test_type == TestType.CODE):
            if case.title in CHECK_BY_TITLE:
                results.append(judge(case, scan, reason))
            else:
                results.append(not_tested(case.id, "unknown code check"))
            announce_result(deps, state["run_id"], "code", case, results[-1])
        return {"test_results": results}

    return traced(deps, "code", code_tester)
