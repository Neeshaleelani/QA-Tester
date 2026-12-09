"""Join point after the testers (a LangGraph "barrier").

LangGraph runs this node only after every parallel tester has finished or failed. Any
planned test that still has no result (the run was stopped, or a budget ran out before
the testers started) is recorded as Not tested, so nothing silently disappears.

Step 5 connects the Analyst after this node.
"""

from typing import Any

from qa_agent.graph.state import RunState
from qa_agent.models.enums import RunStatus, TestStatus
from qa_agent.models.results import TestResult


def collect(state: RunState) -> dict[str, Any]:
    plan = state.get("plan")
    done = {r.test_id for r in state.get("test_results", [])}
    gaps = [
        TestResult(
            test_id=c.id,
            status=TestStatus.NOT_TESTED,
            not_tested_reason="run stopped before this test could run",
        )
        for c in (plan.test_cases if plan else [])
        if c.id not in done
    ]
    return {"test_results": gaps, "status": RunStatus.ANALYSING}
