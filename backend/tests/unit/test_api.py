"""The REST API, exercised end to end: real app, real SQLite, real graph, scripted model."""

import json

from tests.conftest import TOKENS, auth, build_api_env


# --- health and authentication -----------------------------------------------------------------
def test_health_needs_no_token_and_reports_the_model_state(api):
    body = api.client.get("/health").json()
    assert body["status"] == "ok" and body["llm_configured"] is True


def test_missing_or_wrong_token_is_401(api):
    assert api.client.get("/runs").status_code == 401
    assert api.client.get("/runs", headers=auth("wrong")).status_code == 401
    assert api.client.get("/runs", headers={"Authorization": "Basic abc"}).status_code == 401


def test_with_no_tokens_configured_nobody_gets_in(tmp_path):
    env = build_api_env(tmp_path, tokens={})
    try:
        assert env.client.get("/runs", headers=auth("tok-admin")).status_code == 401
    finally:
        env.client.__exit__(None, None, None)


def test_roles_are_enforced(api):
    target = api.make_target()
    assert api.start_run(target, token="tok-view").status_code == 403  # viewers read only
    assert api.start_run(target, token="tok-dev").status_code == 403
    body = {"name": "x", "base_url": "https://x.test", "environment": "test"}
    assert api.client.post("/targets", json=body, headers=auth("tok-lead")).status_code == 403
    assert api.client.get("/runs", headers=auth("tok-view")).status_code == 200


# --- targets -------------------------------------------------------------------------------------
def test_production_target_can_never_be_stored(api):
    body = {"name": "Live", "base_url": "https://shop.com", "environment": "production"}
    assert api.client.post("/targets", json=body, headers=auth("tok-admin")).status_code == 422


def test_run_against_a_target_that_is_not_allowlisted_is_refused(api):
    target = api.make_target(is_allowlisted=False)
    r = api.start_run(target)
    assert r.status_code == 403 and "allowlisted" in r.json()["detail"]
    patch = api.client.patch(
        f"/targets/{target}", json={"is_allowlisted": True}, headers=auth("tok-admin")
    )
    assert patch.status_code == 200
    assert api.start_run(target).status_code == 201


# --- a full run -------------------------------------------------------------------------------------
def test_full_run_is_saved_and_readable_through_the_api(api):
    target = api.make_target()
    created = api.start_run(target)
    assert created.status_code == 201 and created.json()["status"] == "queued"
    run_id = created.json()["id"]
    api.wait()

    run = api.run(run_id)
    assert run["status"] == "complete" and run["verdict"] == "not_ready"
    assert run["tokens_used"] > 0 and run["tool_calls_used"] > 0
    assert run["plan"]["version"] == 1 and run["finished_at"]

    report = api.client.get(f"/runs/{run_id}/report", headers=auth("tok-view")).json()
    assert report["verdict"] == "not_ready"
    assert [f["public_key"] for f in report["report"]["findings"]] == ["QA-001", "QA-002"]

    export = api.client.get(f"/runs/{run_id}/report/export?format=html", headers=auth("tok-view"))
    assert export.status_code == 200 and "Not ready" in export.text
    assert "attachment" in export.headers["content-disposition"]

    listed = api.client.get(f"/runs/{run_id}/findings", headers=auth("tok-view")).json()
    detail = api.client.get(f"/findings/{listed[0]['id']}", headers=auth("tok-view")).json()
    assert detail["public_key"] == "QA-001" and detail["evidence"]
    assert all(len(e["sha256"]) == 64 for e in detail["evidence"])


def test_evidence_is_served_with_its_hash_and_only_to_engineers(api):
    target = api.make_target()
    run_id = api.start_run(target).json()["id"]
    api.wait()
    listed = api.client.get(f"/runs/{run_id}/findings", headers=auth("tok-dev")).json()
    finding = api.client.get(f"/findings/{listed[0]['id']}", headers=auth("tok-dev")).json()
    evidence = finding["evidence"][0]

    ok = api.client.get(f"/evidence/{evidence['id']}", headers=auth("tok-dev"))
    assert ok.status_code == 200 and ok.headers["x-content-sha256"] == evidence["sha256"]
    assert json.loads(ok.text)["response"]["status"]  # the captured exchange
    assert (
        api.client.get(f"/evidence/{evidence['id']}", headers=auth("tok-view")).status_code == 403
    )


def test_tampered_evidence_file_is_reported_not_served(api):
    target = api.make_target()
    run_id = api.start_run(target).json()["id"]
    api.wait()
    listed = api.client.get(f"/runs/{run_id}/findings", headers=auth("tok-dev")).json()
    finding = api.client.get(f"/findings/{listed[0]['id']}", headers=auth("tok-dev")).json()
    evidence_id = finding["evidence"][0]["id"]

    path = api.data_dir / "objects" / "evidence" / run_id / evidence_id
    path.write_bytes(b"forged")
    r = api.client.get(f"/evidence/{evidence_id}", headers=auth("tok-dev"))
    assert r.status_code == 500 and "integrity" in r.json()["detail"]


def test_secrets_never_reach_the_database(tmp_path):
    env = build_api_env(tmp_path)
    try:
        target = env.make_target(auth_secret_ref="shop-login")
        env.start_run(target)
        env.wait()
        assert any(
            r.headers.get("authorization", "").startswith("Bearer vault-secret")
            for r in env.http_seen
        )
        blob = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
        assert b"vault-secret-value-9999" not in blob  # not in the db, checkpoints or evidence
    finally:
        env.client.__exit__(None, None, None)


def test_every_node_and_tool_call_is_in_the_event_log(api):
    target = api.make_target()
    run_id = api.start_run(target).json()["id"]
    api.wait()
    text = api.client.get(f"/runs/{run_id}/events?follow=false", headers=auth("tok-lead")).text
    for expected in ("event: node_start", "event: node_end", "event: tool_call", "event: end"):
        assert expected in text
    first_id = int(text.split("id: ")[1].split("\n")[0])
    later = api.client.get(
        f"/runs/{run_id}/events?follow=false&after={first_id}", headers=auth("tok-lead")
    ).text
    assert f"id: {first_id}\n" not in later  # resuming a stream skips what was already seen


# --- approval flow --------------------------------------------------------------------------------------
def test_run_waits_for_approval_then_continues(api):
    target = api.make_target()
    run_id = api.start_run(target, approval=True).json()["id"]
    api.wait()
    paused = api.run(run_id)
    assert paused["status"] == "awaiting_approval" and paused["plan"]["status"] == "draft"
    assert api.http_seen == []  # nothing was tested before approval

    assert (
        api.client.post(f"/runs/{run_id}/plan/approve", headers=auth("tok-dev")).status_code == 403
    )
    assert (
        api.client.post(f"/runs/{run_id}/plan/approve", headers=auth("tok-lead")).status_code == 202
    )
    api.wait()
    done = api.run(run_id)
    assert done["status"] == "complete"
    assert done["plan"]["status"] == "approved" and done["plan"]["decided_by"] == "lee"


def test_a_plan_can_only_be_decided_once(api):
    target = api.make_target()
    run_id = api.start_run(target, approval=True).json()["id"]
    api.wait()
    assert (
        api.client.post(f"/runs/{run_id}/plan/approve", headers=auth("tok-lead")).status_code == 202
    )
    again = api.client.post(f"/runs/{run_id}/plan/approve", headers=auth("tok-admin"))
    assert again.status_code == 409


def test_rejection_sends_feedback_to_a_new_plan_version(api):
    target = api.make_target()
    run_id = api.start_run(target, approval=True).json()["id"]
    api.wait()
    r = api.client.post(
        f"/runs/{run_id}/plan/reject",
        json={"feedback": "Test login first"},
        headers=auth("tok-lead"),
    )
    assert r.status_code == 202
    api.wait()
    run = api.run(run_id)
    assert run["status"] == "awaiting_approval" and run["plan"]["version"] == 2
    planner_prompts = [u for agent, u in api.llm.calls if agent == "planner"]
    assert "Test login first" in planner_prompts[-1]


def test_three_rejections_stop_the_run_without_testing(api):
    target = api.make_target()
    run_id = api.start_run(target, approval=True).json()["id"]
    api.wait()
    for _ in range(3):
        api.client.post(
            f"/runs/{run_id}/plan/reject", json={"feedback": "no"}, headers=auth("tok-lead")
        )
        api.wait()
    run = api.run(run_id)
    assert run["status"] == "stopped" and "not approved" in run["error"]
    assert api.http_seen == []


def test_stopping_a_run_that_is_waiting(api):
    target = api.make_target()
    run_id = api.start_run(target, approval=True).json()["id"]
    api.wait()
    assert api.client.post(f"/runs/{run_id}/stop", headers=auth("tok-lead")).status_code == 202
    assert api.run(run_id)["status"] == "stopped"
    assert api.client.post(f"/runs/{run_id}/stop", headers=auth("tok-lead")).status_code == 409


# --- idempotency, limits, listing ----------------------------------------------------------------------
def test_same_idempotency_key_returns_the_same_run(api):
    target = api.make_target()
    first = api.start_run(target, key="abc")
    second = api.start_run(target, key="abc")
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert api.start_run(target, key="other").json()["id"] != first.json()["id"]
    api.wait()
    assert len(api.client.get("/runs", headers=auth("tok-lead")).json()) == 2


def test_budget_above_the_maximum_is_refused(api):
    target = api.make_target()
    r = api.start_run(target, token_budget=99_999_999)
    assert r.status_code == 422 and "maximum" in r.json()["detail"]


def test_runs_can_be_filtered_by_status(api):
    target = api.make_target()
    api.start_run(target)
    api.wait()
    lead = auth("tok-lead")
    assert len(api.client.get("/runs?status=complete", headers=lead).json()) == 1
    assert api.client.get("/runs?status=failed", headers=lead).json() == []
    assert api.client.get("/runs?status=bogus", headers=lead).status_code == 422


# --- not found, not ready, not built yet -------------------------------------------------------------------
def test_unknown_things_are_404(api):
    lead = auth("tok-lead")
    assert api.client.get("/runs/nope", headers=lead).status_code == 404
    assert api.client.get("/findings/nope", headers=lead).status_code == 404
    assert api.client.get("/evidence/nope", headers=auth("tok-dev")).status_code == 404
    assert api.start_run("no-such-target").status_code == 404


def test_report_is_404_until_the_run_has_one(api):
    target = api.make_target()
    run_id = api.start_run(target, approval=True).json()["id"]
    api.wait()
    assert api.client.get(f"/runs/{run_id}/report", headers=auth("tok-lead")).status_code == 404


def test_features_planned_for_later_say_so_clearly(api):
    target = api.make_target()
    run_id = api.start_run(target).json()["id"]
    api.wait()
    lead = auth("tok-lead")
    assert api.client.get("/runs/compare?a=1&b=2", headers=lead).status_code == 501
    assert (
        api.client.get(f"/runs/{run_id}/report/export?format=pdf", headers=lead).status_code == 501
    )
    assert api.client.post("/findings/x/rerun", headers=lead).status_code == 501
    assert (
        api.client.get(f"/runs/{run_id}/report/export?format=zip", headers=lead).status_code == 422
    )


# --- no model configured --------------------------------------------------------------------------------------
def test_without_a_model_runs_answer_503_and_nothing_is_created(tmp_path):
    env = build_api_env(tmp_path, configured=False)
    try:
        target = env.make_target()
        r = env.start_run(target)
        assert r.status_code == 503 and "LLM" in r.json()["detail"]
        assert env.client.get("/runs", headers=auth("tok-lead")).json() == []
        assert env.client.get("/health").json()["llm_configured"] is False
    finally:
        env.client.__exit__(None, None, None)


def test_every_role_in_the_fixture_is_a_real_role():
    assert {t.role.value for t in TOKENS.values()} == {"admin", "qa_lead", "developer", "viewer"}


# --- code scanning through the API -----------------------------------------------------------
def test_code_scope_needs_a_target_with_a_repository(api):
    target = api.make_target()
    r = api.start_run(target, scope=["code"])
    assert r.status_code == 422 and "repo_url" in r.json()["detail"]


def test_only_public_github_urls_are_accepted_as_a_repository(api):
    body = {
        "name": "x",
        "base_url": "https://x.test",
        "environment": "test",
        "repo_url": "https://evil.com/a/b",
    }
    assert api.client.post("/targets", json=body, headers=auth("tok-admin")).status_code == 422


def test_code_only_run_completes_through_the_api(tmp_path):
    from qa_agent.tools.repo_scanner import make_repo_scanner
    from tests.unit.test_code_scan import BAD_APP, copy_clone, make_repo

    repo = make_repo(tmp_path / "src", {"app.py": BAD_APP})
    env = build_api_env(tmp_path / "data", repo_tool=make_repo_scanner(clone=copy_clone(repo)))
    try:
        target = env.make_target(repo_url="https://github.com/acme/shop")
        assert env.client.get("/targets", headers=auth("tok-lead")).json()[0]["repo_url"]
        created = env.start_run(target, scope=["code"])
        assert created.status_code == 201, created.text
        env.wait()
        run = env.run(created.json()["id"])
        assert run["status"] == "complete" and run["verdict"] == "not_ready"
        report = env.client.get(f"/runs/{run['id']}/report", headers=auth("tok-lead")).json()
        assert report["report"]["scoreboard"]["failed"] >= 1
    finally:
        env.client.__exit__(None, None, None)


def test_frames_endpoint_needs_a_lead_and_returns_only_newer_screenshots(api):
    from qa_agent.tools.frames import FRAMES

    target = api.make_target()
    run_id = api.start_run(target).json()["id"]
    api.wait()
    FRAMES.add(run_id, b"\xff\xd8x", label="one", ok=True)
    FRAMES.add(run_id, b"\xff\xd8y", label="two", ok=None)
    got = api.client.get(f"/runs/{run_id}/frames", headers=auth("tok-lead")).json()
    assert [f["label"] for f in got["frames"]] == ["one", "two"]
    newer = api.client.get(
        f"/runs/{run_id}/frames?after={got['frames'][0]['seq']}", headers=auth("tok-lead")
    ).json()
    assert [f["label"] for f in newer["frames"]] == ["two"]
    assert api.client.get(f"/runs/{run_id}/frames", headers=auth("tok-view")).status_code == 403
