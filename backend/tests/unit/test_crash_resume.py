"""Acceptance criterion: "A crashed run resumes from its last checkpoint."

A crash is simulated faithfully: the first process dies in the middle of the run (the
writer step), leaving the run marked as in flight with its checkpoint on disk. A
brand-new process (a new app over the same data folder) then starts, finds the run,
and finishes it WITHOUT repeating the work that was already saved.
"""

import pytest

from qa_agent.models.enums import RunStatus
from tests.conftest import auth, build_api_env


def test_a_crashed_run_resumes_from_its_checkpoint_without_redoing_work(tmp_path):
    # --- process 1: dies while the writer is working -------------------------------------
    def crash(user):
        raise RuntimeError("process killed")

    first = build_api_env(tmp_path, llm_handlers={"writer_handler": crash})
    try:
        target = first.make_target()
        run_id = first.start_run(target).json()["id"]
        first.wait()
        assert first.run(run_id)["status"] == "failed"  # the failure was recorded...
        tested_calls = len(first.http_seen)
        assert tested_calls > 0

        # ...but a real kill gives the process no chance to record anything. Put the row back
        # the way a killed process would have left it: still "writing", no finish time.
        repos = first.app.state.repos
        repos.runs.sync(run_id, status=RunStatus.WRITING, error=None, finished_at=None)
    finally:
        first.client.__exit__(None, None, None)

    # --- process 2: a fresh app over the same data folder, with a healthy model -------------
    second = build_api_env(tmp_path)  # startup resumes unfinished runs
    try:
        second.wait()
        run = second.run(run_id)
        assert run["status"] == "complete" and run["verdict"] == "not_ready"

        done_by_second = {agent for agent, _ in second.llm.calls}
        assert done_by_second == {"writer", "reviewer"}  # planner, api tester, analyst NOT repeated
        assert second.http_seen == []  # no test was run a second time
        assert run["tokens_used"] > 0

        report = second.client.get(f"/runs/{run_id}/report", headers=auth("tok-lead")).json()
        assert [f["public_key"] for f in report["report"]["findings"]] == ["QA-001", "QA-002"]
    finally:
        second.client.__exit__(None, None, None)


def test_a_run_that_never_started_is_started_after_a_restart(tmp_path):
    first = build_api_env(tmp_path)
    try:
        target = first.make_target()
        # A run row exists, but the process died before any worker picked it up.
        run = first.app.state.repos.runs.create(
            target_id=target,
            requested_by="lee",
            scope=["api"],
            approval_required=False,
            token_budget=100_000,
            tool_call_budget=100,
        )
    finally:
        first.client.__exit__(None, None, None)

    second = build_api_env(tmp_path)
    try:
        second.wait()
        assert second.run(run.id)["status"] == "complete"
    finally:
        second.client.__exit__(None, None, None)


def test_a_run_waiting_for_approval_survives_a_restart(tmp_path):
    first = build_api_env(tmp_path)
    try:
        target = first.make_target()
        run_id = first.start_run(target, approval=True).json()["id"]
        first.wait()
        assert first.run(run_id)["status"] == "awaiting_approval"
    finally:
        first.client.__exit__(None, None, None)

    second = build_api_env(tmp_path)
    try:
        second.wait()
        assert second.run(run_id)["status"] == "awaiting_approval"  # still waiting, not restarted
        approve = second.client.post(f"/runs/{run_id}/plan/approve", headers=auth("tok-lead"))
        assert approve.status_code == 202
        second.wait()
        assert second.run(run_id)["status"] == "complete"
        assert not any(a == "planner" for a, _ in second.llm.calls)  # the saved plan was reused
    finally:
        second.client.__exit__(None, None, None)


@pytest.mark.parametrize("status", ["complete", "failed", "stopped"])
def test_finished_runs_are_left_alone_on_restart(tmp_path, status):
    first = build_api_env(tmp_path)
    try:
        target = first.make_target()
        run_id = first.start_run(target).json()["id"]
        first.wait()
        first.app.state.repos.runs.sync(run_id, status=RunStatus(status))
    finally:
        first.client.__exit__(None, None, None)
    second = build_api_env(tmp_path)
    try:
        second.wait()
        assert second.llm.calls == [] and second.run(run_id)["status"] == status
    finally:
        second.client.__exit__(None, None, None)
