"""Honest placeholders for testers that are not built yet.

The plan may select any of the four testers. Instead of silently skipping one, this
node records every one of its cases as Not tested, with the reason. That keeps the
report truthful ("never claim something was tested if it was not") and shows how a
new tester slots in later: replace one node, change nothing else.
"""

from typing import Any

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import traced
from qa_agent.graph.state import RunState
from qa_agent.models.enums import TestStatus, TestType
from qa_agent.models.results import AgentError, TestResult


def make_unavailable_tester(deps: GraphDeps, test_type: TestType, reason: str):
    def node(state: RunState) -> dict[str, Any]:
        cases = [c for c in state["plan"].test_cases if c.test_type == test_type]
        return {
            "test_results": [
                TestResult(test_id=c.id, status=TestStatus.NOT_TESTED, not_tested_reason=reason)
                for c in cases
            ],
            "errors": [
                AgentError(
                    agent=test_type.value, message=reason, affected_test_ids=[c.id for c in cases]
                )
            ],
        }

    return traced(deps, test_type.value, node)
