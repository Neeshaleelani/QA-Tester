"""Pure unit tests: the routing table and the merge rules need no agents at all."""

import pytest
from langgraph.graph import END

from qa_agent.graph.routing import (
    MAX_PLAN_ROUNDS,
    budget_exhausted,
    route_after_approval,
    route_after_planner,
)
from qa_agent.graph.state import add_budget, usage
from qa_agent.models.plan import TestCase, TestPlan
from qa_agent.models.request import Budgets, TestRequest


def make_state(*, approval=True, used=None, plan=True, **extra):
    request = TestRequest(
        target_url="https://shop.test",
        environment="staging",
        scope=["api", "functional"],
        approval_required=approval,
        budgets=Budgets(token_budget=1000, tool_call_budget=10),
    )
    the_plan = (
        TestPlan(
            risk_summary="r",
            test_cases=[
                TestCase(
                    id="TC-1",
                    test_type="api",
                    area="a",
                    title="t",
                    steps=["s"],
                    expected_result="e",
                    risk_level="high",
                )
            ],
            selected_testers=["api", "functional"],
        )
        if plan
        else None
    )
    return {"request": request, "plan": the_plan, "budget_used": used or usage(), **extra}


# --- merge rules ---------------------------------------------------------------
def test_budget_reducer_adds_parallel_contributions():
    assert add_budget(usage(100, 2), usage(50, 3)) == usage(150, 5)


def test_budget_reducer_handles_missing_side():
    assert add_budget(None, usage(5, 1)) == usage(5, 1)


# --- routing table ---------------------------------------------------------------
def test_planning_failure_ends_the_run():
    assert route_after_planner(make_state(plan=False)) == END


def test_approval_required_goes_to_gate():
    assert route_after_planner(make_state(approval=True)) == "approval_gate"


def test_no_approval_fans_out_to_selected_testers_in_parallel():
    assert route_after_planner(make_state(approval=False)) == ["api", "functional"]


def test_exhausted_budget_skips_testers():
    state = make_state(approval=False, used=usage(1000, 0))
    assert route_after_planner(state) == "collect"


@pytest.mark.parametrize(
    "used, expected",
    [
        (usage(999, 9), False),
        (usage(1000, 0), True),
        (usage(0, 10), True),
    ],
)
def test_budget_exhausted(used, expected):
    assert budget_exhausted(make_state(used=used)) is expected


def test_approved_plan_fans_out():
    assert route_after_approval(make_state(plan_approved="yes")) == ["api", "functional"]


@pytest.mark.parametrize("decision", ["no", "edited"])
def test_rejected_or_edited_plan_returns_to_planner(decision):
    assert route_after_approval(make_state(plan_approved=decision, plan_round=1)) == "planner"


def test_rejection_loop_is_capped():
    state = make_state(plan_approved="no", plan_round=MAX_PLAN_ROUNDS)
    assert route_after_approval(state) == END
