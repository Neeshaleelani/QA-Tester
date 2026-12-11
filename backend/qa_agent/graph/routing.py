"""Every conditional edge of the graph lives here, and only here (LLD rule).

Routing functions are pure: they read the state and return the name(s) of the next
node(s). That makes the whole routing table unit-testable without running any agent.
Returning a list makes LangGraph run those nodes in parallel.
"""

from langgraph.graph import END

from qa_agent.graph.state import RunState
from qa_agent.models.enums import TestType
from qa_agent.models.plan import TestPlan

MAX_PLAN_ROUNDS = 3
MAX_REVIEW_ROUNDS = 3  # TR-10: at most 3 rewrite rounds

TESTER_NODES: dict[TestType, str] = {
    TestType.FUNCTIONAL: "functional",
    TestType.API: "api",
    TestType.SECURITY: "security",
    TestType.PERFORMANCE: "performance",
    TestType.CODE: "code",
}


def budget_exhausted(state: RunState) -> bool:
    used, budgets = state["budget_used"], state["request"].budgets
    return used["tokens"] >= budgets.token_budget or used["tool_calls"] >= budgets.tool_call_budget


def tester_nodes(plan: TestPlan) -> list[str]:
    return [TESTER_NODES[t] for t in plan.selected_testers]


def route_after_planner(state: RunState) -> str | list[str]:
    if state.get("plan") is None:
        return END  # planning failed; the error is already in state
    if budget_exhausted(state):
        return "collect"  # lists everything as not tested
    if state["request"].approval_required:
        return "approval_gate"
    return tester_nodes(state["plan"])


def route_after_approval(state: RunState) -> str | list[str]:
    if state.get("plan_approved") == "yes":
        return tester_nodes(state["plan"])
    if state.get("plan_round", 0) >= MAX_PLAN_ROUNDS:
        return END  # too many rejected plans: stop rather than loop forever
    return "planner"  # edited or rejected: re-plan using the feedback


def route_after_review(state: RunState) -> str:
    review = state["review"]
    if review is not None and review.passed:
        return "finalise"
    if state.get("review_round", 0) < MAX_REVIEW_ROUNDS:
        return "writer"  # send it back with the reviewer's issues
    return "finalise"  # rounds used up: finalise with a visible note that issues remain
