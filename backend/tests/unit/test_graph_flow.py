"""End-to-end tests of the real graph (fake LLM + fake web server)."""

import httpx
import pytest
from langgraph.types import Command

from qa_agent.models.enums import RunStatus, TestStatus
from qa_agent.tools.safety import HostNotAllowed
from tests.harness import PLAN, SECRET


def by_id(result):
    return {r.test_id: r for r in result["test_results"]}


# --- the happy path and result classification ----------
def test_full_run_classifies_every_case(make_harness):
    h = make_harness()
    _, _, result = h.start()
    r = by_id(result)

    assert r["TC-001"].status == TestStatus.PASSED
    assert r["TC-002"].status == TestStatus.PASSED  # expected 401, got 401
    assert r["TC-005"].status == TestStatus.FAILED  # 500 three times
    assert r["TC-006"].status == TestStatus.FLAKY  # failed once, then passed
    assert r["TC-007"].status == TestStatus.NOT_TESTED  # DELETE is blocked by default
    assert "blocked by safety rules" in r["TC-007"].not_tested_reason
    assert r["TC-003"].status == TestStatus.NOT_TESTED  # browser tester not built yet
    assert result["status"] == RunStatus.COMPLETE


def test_out_of_scope_case_is_dropped_by_code_not_by_the_prompt(make_harness):
    h = make_harness()
    _, _, result = h.start()
    assert "TC-008" not in {c.id for c in result["plan"].test_cases}  # security not requested
    assert "TC-008" not in by_id(result)


def test_plan_is_ordered_by_business_risk(make_harness):
    h = make_harness()
    _, _, result = h.start()
    assert result["plan"].test_cases[0].id == "TC-002"  # the only critical case


def test_every_observed_result_links_to_stored_evidence(make_harness):
    h = make_harness()
    _, _, result = h.start()
    for r in result["test_results"]:
        if r.status in (TestStatus.PASSED, TestStatus.FAILED, TestStatus.FLAKY):
            assert r.evidence_ids
            assert all(e in h.evidence.items for e in r.evidence_ids)


def test_state_budget_matches_what_was_really_spent(make_harness):
    """Parallel nodes each report their own spend and the reducer sums it."""
    h = make_harness()
    run_id, _, result = h.start()
    ctx = h.ctx(run_id)
    assert result["budget_used"]["tokens"] == ctx.budget.tokens_used
    assert result["budget_used"]["tool_calls"] == ctx.budget.tool_calls_used


def test_blocked_delete_never_reached_the_server(make_harness):
    h = make_harness()
    h.start()
    assert all(req.method != "DELETE" for req in h.seen_requests)


def test_nodes_leave_a_trace_of_events(make_harness):
    h = make_harness()
    h.start()
    kinds = {(e.agent, e.event_type) for e in h.events.events}
    assert ("planner", "node_start") in kinds and ("api", "node_end") in kinds
    assert any(
        e.event_type == "error" and "action_blocked" in (e.error or "") for e in h.events.events
    )  # the refusal was logged


# --- secrets ----------
def test_credential_reaches_server_but_never_storage(make_harness):
    h = make_harness()
    _, _, _ = h.start(creds="shop-login")
    assert any(r.headers.get("authorization") == f"Bearer {SECRET}" for r in h.seen_requests)
    assert all(SECRET not in c.decode() for _, _, c in h.evidence.items.values())
    assert all(SECRET not in repr(e) for e in h.events.events)


# --- approval gate ----------
def test_run_pauses_for_approval_then_resumes(make_harness):
    h = make_harness()
    _, config, first = h.start(approval=True)
    assert "__interrupt__" in first  # paused at the gate
    assert not first.get("test_results")  # nothing has been tested yet
    assert h.seen_requests == []  # and the target was not touched

    final = h.graph.invoke(Command(resume={"action": "approve"}), config)
    assert by_id(final)["TC-001"].status == TestStatus.PASSED


def test_rejection_replans_with_the_feedback_then_approval_runs(make_harness):
    h = make_harness()
    _, config, first = h.start(approval=True)
    assert "__interrupt__" in first

    second = h.graph.invoke(
        Command(resume={"action": "reject", "feedback": "Test checkout first"}), config
    )
    assert "__interrupt__" in second  # a new plan is waiting for approval
    planner_prompts = [u for agent, u in h.llm.calls if agent == "planner"]
    assert "Test checkout first" in planner_prompts[-1]

    final = h.graph.invoke(Command(resume={"action": "approve"}), config)
    assert by_id(final)["TC-001"].status == TestStatus.PASSED


def test_endless_rejection_stops_the_run_without_testing(make_harness):
    h = make_harness()
    _, config, result = h.start(approval=True)
    for _ in range(3):
        result = h.graph.invoke(Command(resume={"action": "reject", "feedback": "no"}), config)
    assert "__interrupt__" not in result
    assert h.seen_requests == []  # an unapproved plan was never executed


def test_unrecognised_decision_is_treated_as_rejection(make_harness):
    h = make_harness()
    _, config, _ = h.start(approval=True)
    result = h.graph.invoke(Command(resume={"action": "maybe"}), config)
    assert "__interrupt__" in result  # went back to planning, did not run
    assert h.seen_requests == []


# --- failure handling: one failure never stops the run ----------
def test_unreachable_target_becomes_gaps_not_a_crash(make_harness):
    def down(request):
        raise httpx.ConnectError("refused")

    h = make_harness(server=down)
    _, _, result = h.start()
    api_results = [r for r in result["test_results"] if r.test_id in {"TC-001", "TC-002"}]
    assert api_results
    assert all(r.status == TestStatus.NOT_TESTED for r in api_results)
    assert all("unreachable" in r.not_tested_reason for r in api_results)
    assert any(e.agent == "api" for e in result["errors"])
    assert result["status"] == RunStatus.COMPLETE  # the run still completed


def test_budget_stop_turns_remaining_tests_into_gaps(make_harness, small_budget):
    h = make_harness()
    _, _, result = h.start(budgets=small_budget)  # only 1 tool call allowed
    r = by_id(result)
    assert r["TC-002"].status == TestStatus.PASSED  # first (highest-risk) case got the one call
    stopped = [
        x for x in result["test_results"] if (x.not_tested_reason or "").startswith("run stopped")
    ]
    assert stopped  # the rest are listed as not tested, never silently dropped
    assert {x.test_id for x in result["test_results"]} == {
        c["id"] for c in PLAN["test_cases"] if c["test_type"] != "security"
    }


# --- model misbehaviour ----------
def test_planner_recovers_from_one_invalid_answer(make_harness):
    calls = {"n": 0}

    def flaky_plan(user):
        calls["n"] += 1
        return {} if calls["n"] == 1 else PLAN  # first answer breaks the schema

    h = make_harness(plan_handler=flaky_plan)
    _, _, result = h.start()
    assert result["plan"] is not None and calls["n"] == 2


def test_planner_gives_up_after_retries_and_run_fails_visibly(make_harness):
    h = make_harness(plan_handler=lambda user: {})
    _, _, result = h.start()
    assert result["plan"] is None
    assert result["status"] == RunStatus.FAILED
    assert result["errors"][0].agent == "planner"


def test_bad_check_from_model_becomes_a_gap_for_that_case_only(make_harness):
    def checks(user):
        import json

        cid = json.loads(user)["id"]
        if cid == "TC-001":
            return {"method": "GET", "path": "//evil.com/x", "expected_status": 200}  # invalid path
        return {"method": "GET", "path": "/api/admin", "expected_status": 401}

    h = make_harness(check_handler=checks)
    _, _, result = h.start()
    r = by_id(result)
    assert r["TC-001"].status == TestStatus.NOT_TESTED
    assert r["TC-002"].status == TestStatus.PASSED  # other cases unaffected


# --- target safety ----------
def test_run_against_a_non_allowlisted_target_is_refused(make_harness):
    from qa_agent.models.request import TestRequest

    h = make_harness()
    request = TestRequest(target_url="https://prod.shop.com", environment="staging", scope=["api"])
    with pytest.raises(HostNotAllowed):
        h.deps.register_run("run-x", request, frozenset({"shop.test"}))
