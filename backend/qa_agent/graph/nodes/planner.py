"""Planner: reads the request, writes a risk-ranked test plan.

The LLM proposes; code disposes. After the model answers, plain code enforces the
scope and orders cases by risk, so the plan cannot exceed what was requested even if
the model ignores its prompt.
"""

import json
from typing import Any

from pydantic import ValidationError

from qa_agent.analysis.code_rules import planner_hints
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.code_tester import code_test_cases
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm, traced
from qa_agent.graph.state import RunState
from qa_agent.models.enums import RunStatus, Severity, TestType
from qa_agent.models.plan import TestPlan
from qa_agent.models.results import AgentError
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import BudgetExceeded

MAX_TEST_CASES = 15  # keeps a run affordable on a small machine and a free model
_RISK_ORDER = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}


def enforce_scope(plan: TestPlan, scope: list[TestType]) -> TestPlan:
    """Drop cases outside the requested scope and sort the rest by business risk."""
    # Code checks are added by code (add_code_cases), never chosen by the model.
    cases = [c for c in plan.test_cases if c.test_type in scope and c.test_type != TestType.CODE]
    cases.sort(key=lambda c: _RISK_ORDER[c.risk_level])
    cases = cases[:MAX_TEST_CASES]  # the riskiest cases are kept
    testers = sorted({c.test_type for c in cases}, key=lambda t: t.value)
    # Re-validating here raises ValidationError if nothing is left inside the scope.
    return TestPlan(risk_summary=plan.risk_summary, test_cases=cases, selected_testers=testers)


def add_code_cases(plan: TestPlan, repo_url: str) -> TestPlan:
    """Append the fixed code-scan checks (they are not subject to the model's case cap)."""
    cases = [*plan.test_cases, *code_test_cases(repo_url)]
    testers = sorted({*plan.selected_testers, TestType.CODE}, key=lambda t: t.value)
    return TestPlan(risk_summary=plan.risk_summary, test_cases=cases, selected_testers=testers)


def code_only_plan(repo_url: str) -> TestPlan:
    return TestPlan(
        risk_summary="Only the source code was requested, so no website tests were planned.",
        test_cases=code_test_cases(repo_url),
        selected_testers=[TestType.CODE],
    )


def make_planner(deps: GraphDeps):
    system = load_prompt("planner").text

    def planner(state: RunState) -> dict[str, Any]:
        ctx = deps.ctx_for(state["run_id"])
        request = state["request"]
        tally = Tally()
        site_scope = [t for t in request.scope if t != TestType.CODE]
        with_code = request.repo_url and TestType.CODE in request.scope
        if not site_scope:  # code only: nothing for the model to plan, so no tokens are spent
            return {
                "plan": code_only_plan(request.repo_url),
                "plan_round": state.get("plan_round", 0) + 1,
                "plan_approved": None,
                "status": (
                    RunStatus.AWAITING_APPROVAL if request.approval_required else RunStatus.RUNNING
                ),
            }
        scan = state.get("code_scan")
        user = json.dumps(
            {
                "target_url": str(request.target_url),
                "environment": request.environment.value,
                "scope": [t.value for t in site_scope],
                "feedback_on_previous_plan": state.get("plan_feedback"),
                # What recon really saw on the site (None when it could not read it).
                "site": snapshot.model_dump() if (snapshot := state.get("site_snapshot")) else None,
                # What the source code revealed (routes only; a few hundred tokens at most).
                "code": planner_hints(scan) if scan else None,
            }
        )
        try:
            plan = call_llm(
                deps, ctx, tally, agent="planner", system=system, user=user, schema=TestPlan
            )
            plan = enforce_scope(plan, site_scope)
            if with_code:
                plan = add_code_cases(plan, request.repo_url)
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
