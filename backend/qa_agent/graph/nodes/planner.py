"""Planner: reads the request, writes a risk-ranked test plan.

The LLM proposes; code disposes. After the model answers, plain code enforces the
scope and orders cases by risk, so the plan cannot exceed what was requested even if
the model ignores its prompt.
"""

import json
from typing import Any

from pydantic import ValidationError

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm, traced
from qa_agent.graph.state import RunState
from qa_agent.models.enums import RunStatus, Severity, TestType
from qa_agent.models.plan import TestPlan
from qa_agent.models.results import AgentError
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import BudgetExceeded

_RISK_ORDER = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}


def enforce_scope(plan: TestPlan, scope: list[TestType]) -> TestPlan:
    """Drop cases outside the requested scope and sort the rest by business risk."""
    cases = [c for c in plan.test_cases if c.test_type in scope]
    cases.sort(key=lambda c: _RISK_ORDER[c.risk_level])
    testers = sorted({c.test_type for c in cases}, key=lambda t: t.value)
    # Re-validating here raises ValidationError if nothing is left inside the scope.
    return TestPlan(risk_summary=plan.risk_summary, test_cases=cases, selected_testers=testers)


def make_planner(deps: GraphDeps):
    system = load_prompt("planner").text

    def planner(state: RunState) -> dict[str, Any]:
        ctx = deps.ctx_for(state["run_id"])
        request = state["request"]
        tally = Tally()
        user = json.dumps(
            {
                "target_url": str(request.target_url),
                "environment": request.environment.value,
                "scope": [t.value for t in request.scope],
                "feedback_on_previous_plan": state.get("plan_feedback"),
            }
        )
        try:
            plan = call_llm(
                deps, ctx, tally, agent="planner", system=system, user=user, schema=TestPlan
            )
            plan = enforce_scope(plan, request.scope)
        except (NodeFailed, BudgetExceeded, ValidationError) as exc:
            return {
                "status": RunStatus.FAILED,
                "plan": None,
                "errors": [AgentError(agent="planner", message=f"could not write a plan: {exc}")],
                "budget_used": tally.as_usage(),
            }

        return {
            "plan": plan,
            "plan_round": state.get("plan_round", 0) + 1,
            "plan_approved": None,
            "status": (
                RunStatus.AWAITING_APPROVAL if request.approval_required else RunStatus.RUNNING
            ),
            "budget_used": tally.as_usage(),
        }

    return traced(deps, "planner", planner)
