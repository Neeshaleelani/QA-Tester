"""Analyst: turns failing tests into findings.

The LLM supplies judgement and wording (severity, plain explanation, likely cause).
``build_findings`` then enforces the trust rules in code. If the model is unavailable
or the budget is gone, mechanical findings are produced instead, so a failing test is
never lost and a report can always be written from what exists.
"""

import json
from typing import Any

from qa_agent.analysis.findings import build_findings, problem_results
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm, traced
from qa_agent.graph.state import RunState
from qa_agent.models.analysis import AnalystOutput, FindingDraft
from qa_agent.models.enums import RunStatus
from qa_agent.models.results import AgentError
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import BudgetExceeded


def make_analyst(deps: GraphDeps):
    system = load_prompt("analyst").text

    def analyst(state: RunState) -> dict[str, Any]:
        ctx = deps.ctx_for(state["run_id"])
        tally = Tally()
        errors: list[AgentError] = []
        plan = state.get("plan")
        results = state.get("test_results", [])
        cases = {c.id: c for c in plan.test_cases} if plan else {}

        drafts: list[FindingDraft] = []
        problems = problem_results(results)
        if problems:  # nothing failed: no model call needed, and none is paid for
            user = json.dumps(
                {
                    "problems": [
                        {
                            "test_id": r.test_id,
                            "title": cases[r.test_id].title,
                            "area": cases[r.test_id].area,
                            "steps": cases[r.test_id].steps,
                            "expected_result": cases[r.test_id].expected_result,
                            "status": r.status.value,
                            "actual_result": r.actual_result,
                            "evidence_ids": r.evidence_ids,
                        }
                        for r in problems
                        if r.test_id in cases
                    ]
                }
            )
            try:
                drafts = call_llm(
                    deps,
                    ctx,
                    tally,
                    agent="analyst",
                    system=system,
                    user=user,
                    schema=AnalystOutput,
                ).findings
            except (NodeFailed, BudgetExceeded) as exc:
                errors.append(
                    AgentError(
                        agent="analyst",
                        message=f"Findings were written mechanically, with less detail: {exc}",
                    )
                )

        return {
            "findings": build_findings(drafts, results, cases),
            "errors": errors,
            "status": RunStatus.WRITING,
            "budget_used": tally.as_usage(),
        }

    return traced(deps, "analyst", analyst)
