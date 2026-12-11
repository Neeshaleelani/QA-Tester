"""Security tester: safe, read-only checks that a browser's dev tools would also show.

The model only picks WHICH checks fit a test case; fixed code runs them and judges the
result (analysis/security_rules.py). No attack traffic is ever sent: only ordinary GETs
for the page, one unknown URL, and a short list of sensitive file names.
"""

from typing import Any

from qa_agent.analysis import security_rules as rules
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import Tally, traced
from qa_agent.graph.nodes.tester_common import http_get, run_cases
from qa_agent.graph.state import RunState
from qa_agent.models.checks import SecurityCheck
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.plan import TestCase
from qa_agent.models.results import TestResult
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import RunContext


def make_security_tester(deps: GraphDeps):
    system = load_prompt("security_tester").text

    def execute(
        ctx: RunContext, tally: Tally, case: TestCase, check: SecurityCheck, base_url: str
    ) -> TestResult:
        page_url = base_url + check.path
        evidence: list[str] = []
        cache: dict[str, dict] = {}

        def observe(path: str) -> dict:
            if path not in cache:
                outcome = http_get(deps, ctx, tally, "security", base_url + path)
                evidence.append(outcome.evidence_id)
                cache[path] = outcome.facts
            return cache[path]

        outcomes: list[rules.CheckResult] = []
        for check_id in dict.fromkeys(check.check_ids):  # keep order, drop repeats
            if check_id == "https":
                observe(check.path)  # evidence that the page was reached
                outcomes.append(rules.check_https(page_url))
            elif check_id in rules.PAGE_CHECKS:
                outcomes.append(rules.PAGE_CHECKS[check_id](observe(check.path), page_url))
            elif check_id == "error_leak":
                outcomes.append(rules.check_error_leak(observe(rules.NOT_FOUND_PROBE)))
            elif check_id == "exposed_files":
                paths = check.files or list(rules.EXPOSED_FILES)
                exposed = [p for p in paths if rules.check_exposed(p, observe(p))]
                outcomes.append(
                    rules.CheckResult(
                        "exposed_files",
                        not exposed,
                        "sensitive files are publicly readable: " + ", ".join(exposed)
                        if exposed
                        else "no sensitive files exposed",
                    )
                )

        failed = [o for o in outcomes if not o.ok]
        summary = "; ".join(
            f"{o.check_id}: {'ok' if o.ok else 'FAILED: ' + o.detail}" for o in outcomes
        )
        return TestResult(
            test_id=case.id,
            status=TestStatus.FAILED if failed else TestStatus.PASSED,
            actual_result=summary,
            evidence_ids=list(dict.fromkeys(evidence)),
        )

    def security_tester(state: RunState) -> dict[str, Any]:
        return run_cases(
            deps, state, agent="security", test_type=TestType.SECURITY, system=system,
            schema=SecurityCheck, execute=execute,
        )  # fmt: skip

    return traced(deps, "security", security_tester)
