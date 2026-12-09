"""Database guarantees: the rules live in the database, not only in application code."""

import hashlib

import pytest
import sqlalchemy as sa

from qa_agent.db import Repositories, init_db, make_engine, make_session_factory
from qa_agent.models.enums import Environment, EvidenceKind, RunStatus
from qa_agent.models.finding import DeveloperNotes, Finding
from qa_agent.models.plan import TestCase, TestPlan
from qa_agent.storage.object_store import IntegrityError, LocalObjectStore, read_verified
from qa_agent.tools.memory import InMemoryEventSink, InMemoryEvidenceStore, StaticSecretProvider
from qa_agent.tools.safety import (
    RateLimiter,
    RunBudget,
    RunContext,
    SafetyWrapper,
    SecretUnavailable,
    ToolRaw,
    ToolRequest,
)
from qa_agent.tools.secrets import EnvSecretProvider


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    init_db(engine)
    session = make_session_factory(engine)
    yield Repositories(session), session
    engine.dispose()


def make_run(repos, **over):
    target = repos.targets.create(
        name="t", base_url="https://shop.test", environment=Environment.STAGING, is_allowlisted=True
    )
    fields = dict(
        target_id=target.id,
        requested_by="lee",
        scope=["api"],
        approval_required=False,
        token_budget=1000,
        tool_call_budget=10,
    )
    fields.update(over)
    return repos.runs.create(**fields)


def test_run_id_is_also_the_resume_thread_id(db):
    repos, _ = db
    run = make_run(repos)
    assert run.thread_id == run.id and run.status == RunStatus.QUEUED


def test_evidence_rows_cannot_be_updated(db):
    repos, session = db
    run = make_run(repos)
    repos.evidence.add(
        id="e1", run_id=run.id, kind=EvidenceKind.LOG, summary="s", uri="u", sha256="x"
    )
    with pytest.raises(sa.exc.DBAPIError, match="append-only"), session() as s, s.begin():
        s.execute(sa.text("UPDATE evidence SET summary='tampered' WHERE id='e1'"))


def test_agent_events_cannot_be_updated(db):
    repos, session = db
    run = make_run(repos)
    event_id = repos.events.add(run_id=run.id, agent="api", event_type="tool_call")
    with pytest.raises(sa.exc.DBAPIError, match="append-only"), session() as s, s.begin():
        s.execute(sa.text(f"UPDATE agent_events SET agent='x' WHERE id={event_id}"))


def test_database_rejects_an_invalid_enum_value(db):
    repos, session = db
    run = make_run(repos)
    with pytest.raises(sa.exc.IntegrityError), session() as s, s.begin():
        s.execute(sa.text(f"UPDATE runs SET status='bogus' WHERE id='{run.id}'"))


def test_foreign_keys_are_enforced(db):
    repos, _ = db
    with pytest.raises(sa.exc.IntegrityError):
        repos.runs.create(
            target_id="no-such-target",
            requested_by="x",
            scope=["api"],
            approval_required=False,
            token_budget=1,
            tool_call_budget=1,
        )


def test_idempotency_key_is_unique(db):
    repos, _ = db
    run = make_run(repos, idempotency_key="k1")
    assert repos.runs.by_idempotency_key("k1").id == run.id
    with pytest.raises(sa.exc.IntegrityError):
        make_run(repos, idempotency_key="k1")


def test_transition_is_compare_and_set(db):
    repos, _ = db
    run = make_run(repos)
    repos.runs.sync(run.id, status=RunStatus.AWAITING_APPROVAL)
    first = repos.runs.transition(run.id, (RunStatus.AWAITING_APPROVAL,), RunStatus.RUNNING)
    second = repos.runs.transition(run.id, (RunStatus.AWAITING_APPROVAL,), RunStatus.RUNNING)
    assert (first, second) == (True, False)  # only one of two approvals can win


def test_saving_a_plan_version_twice_is_harmless(db):
    repos, _ = db
    run = make_run(repos)
    case = TestCase(
        id="TC-1",
        test_type="api",
        area="a",
        title="t",
        steps=["s"],
        expected_result="e",
        risk_level="high",
    )
    plan = TestPlan(risk_summary="r", test_cases=[case], selected_testers=["api"])
    repos.plans.save_draft(run.id, 1, plan)
    repos.plans.save_draft(run.id, 1, plan)  # e.g. after a resume
    assert repos.plans.latest(run.id).version == 1


def test_findings_are_replaced_as_a_set(db):
    repos, _ = db
    run = make_run(repos)
    notes = DeveloperNotes(likely_cause="c", suggested_fix="f", how_to_verify="v")
    finding = Finding(
        public_key="QA-001",
        title="t",
        plain_explanation="p",
        business_impact="b",
        severity="high",
        priority=1,
        confidence="suspected",
        area="a",
        reproduction_steps=["s"],
        expected_result="e",
        actual_result="a",
        developer_notes=notes,
    )
    repos.findings.replace_for_run(run.id, [finding])
    repos.findings.replace_for_run(run.id, [finding])
    assert len(repos.findings.list_for_run(run.id)) == 1


# --- object store ------------------------------------------------------------------------------
def test_object_key_cannot_escape_the_storage_root(tmp_path):
    store = LocalObjectStore(tmp_path / "objects")
    with pytest.raises(ValueError):
        store.put("../../evil.txt", b"x")


def test_tampered_evidence_is_detected_on_read(tmp_path):
    store = LocalObjectStore(tmp_path / "objects")
    uri = store.put("evidence/r/e1", b"original")
    digest = hashlib.sha256(b"original").hexdigest()
    assert read_verified(store, uri, digest) == b"original"
    (tmp_path / "objects" / "evidence" / "r" / "e1").write_bytes(b"changed")
    with pytest.raises(IntegrityError):
        read_verified(store, uri, digest)


# --- secrets ---------------------------------------------------------------------------------------
def test_env_secret_provider_maps_names_to_variables(monkeypatch):
    monkeypatch.setenv("QA_SECRET_SHOP_LOGIN", "s3cret-value")
    assert EnvSecretProvider().get("shop-login") == "s3cret-value"
    with pytest.raises(KeyError):
        EnvSecretProvider().get("missing-one")


def test_missing_credential_is_a_clean_refusal_not_a_crash():
    wrapper = SafetyWrapper(
        secrets=StaticSecretProvider({}),
        evidence=InMemoryEvidenceStore(),
        events=InMemoryEventSink(),
        rate_limiter=RateLimiter(0),
    )
    ctx = RunContext("r", frozenset({"shop.test"}), RunBudget(1000, 10))
    request = ToolRequest(tool="http_client", url="https://shop.test/x", credentials_ref="nope")
    with pytest.raises(SecretUnavailable, match="'nope' is not available"):
        wrapper.call(ctx, "api", request, lambda r, s: ToolRaw(EvidenceKind.RESPONSE, "x", "x"))
