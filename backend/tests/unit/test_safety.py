"""Safety wrapper tests. Pass condition from the LLD: every refused case is refused,
every allowed case works."""

import time

import pytest

from qa_agent.models.enums import EvidenceKind
from qa_agent.tools.safety import (
    ActionBlocked,
    AgentEvent,
    BudgetExceeded,
    EvidenceRef,
    HostNotAllowed,
    RateLimiter,
    RunBudget,
    RunContext,
    RunNotActive,
    SafetyWrapper,
    ToolFailed,
    ToolRaw,
    ToolRequest,
    TransientToolError,
    redact_text,
    sha256_hex,
)

SECRET = "s3cr3t-vault-value-123"


# --- in-memory fakes -----------------------------------------------------------
class FakeSecrets:
    def get(self, ref: str) -> str:
        return SECRET


class FakeEvidence:
    def __init__(self) -> None:
        self.saved: list[tuple[EvidenceRef, bytes]] = []

    def save(self, run_id, kind, content, summary):
        ref = EvidenceRef(id=f"ev-{len(self.saved) + 1}", sha256=sha256_hex(content), uri="mem://x")
        self.saved.append((ref, content))
        return ref


class FakeEvents:
    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def record(self, event):
        self.events.append(event)


@pytest.fixture
def env():
    evidence, events = FakeEvidence(), FakeEvents()
    sleeps: list[float] = []
    wrapper = SafetyWrapper(
        secrets=FakeSecrets(),
        evidence=evidence,
        events=events,
        rate_limiter=RateLimiter(0, sleep=sleeps.append),
        timeout_s=1.0,
        max_retries=2,
        backoff_s=1.0,
        sleep=sleeps.append,
    )
    ctx = RunContext(
        run_id="run-1",
        allowed_hosts=frozenset({"shop.test"}),
        budget=RunBudget(token_budget=1000, tool_call_budget=10),
    )
    return wrapper, ctx, evidence, events, sleeps


def ok_tool(req, secret):
    return ToolRaw(EvidenceKind.RESPONSE, '{"status": 200}', "GET ok")


def req(**kw):
    base = dict(tool="http_client", url="https://shop.test/api/items")
    base.update(kw)
    return ToolRequest(**base)


# --- step 1: run active + budget ----------
def test_allowed_call_returns_summary_and_evidence_id(env):
    wrapper, ctx, evidence, events, _ = env
    out = wrapper.call(ctx, "api", req(), ok_tool)
    assert out.evidence_id == "ev-1"
    assert events.events[-1].event_type == "tool_call"


def test_stopped_run_is_refused(env):
    wrapper, ctx, *_ = env
    ctx.stop_event.set()
    with pytest.raises(RunNotActive):
        wrapper.call(ctx, "api", req(), ok_tool)


def test_tool_call_budget_stops_work_and_logs_budget_stop(env):
    wrapper, ctx, _, events, _ = env
    ctx.budget = RunBudget(token_budget=1000, tool_call_budget=1)
    wrapper.call(ctx, "api", req(), ok_tool)
    with pytest.raises(BudgetExceeded):
        wrapper.call(ctx, "api", req(), ok_tool)
    assert events.events[-1].event_type == "budget_stop"


def test_token_budget_stops_work(env):
    wrapper, ctx, *_ = env
    ctx.budget.record_tokens(1000)
    with pytest.raises(BudgetExceeded):
        wrapper.call(ctx, "api", req(), ok_tool)


# --- step 2: allowlist ----------
@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com/",
        "https://shop.test.evil.com/",  # lookalike suffix
        "https://evil.shop.test/",  # subdomain is not allowlisted
        "https://shop.test@evil.com/",  # userinfo trick: real host is evil.com
        "https://shop.test:pw@shop.test/",  # credentials in URL
        "ftp://shop.test/",  # wrong scheme
        "file:///etc/passwd",
    ],
)
def test_non_allowlisted_targets_are_refused(env, url):
    wrapper, ctx, _, events, _ = env
    with pytest.raises(HostNotAllowed):
        wrapper.call(ctx, "api", req(url=url), ok_tool)
    assert events.events[-1].event_type == "error"  # refusals are logged


def test_allowlist_is_case_insensitive(env):
    wrapper, ctx, *_ = env
    assert wrapper.call(ctx, "api", req(url="https://SHOP.test/x"), ok_tool)


# --- step 3: action policy ----------
def test_delete_blocked_by_default(env):
    wrapper, ctx, *_ = env
    with pytest.raises(ActionBlocked):
        wrapper.call(ctx, "api", req(method="DELETE"), ok_tool)


def test_delete_allowed_when_target_allows_destructive(env):
    wrapper, ctx, *_ = env
    ctx.allow_destructive = True
    assert wrapper.call(ctx, "api", req(method="DELETE"), ok_tool)


@pytest.mark.parametrize("path", ["/api/users/bulk", "/admin/purge", "/api/orders/delete-all"])
def test_bulk_write_endpoints_blocked(env, path):
    wrapper, ctx, *_ = env
    with pytest.raises(ActionBlocked):
        wrapper.call(ctx, "api", req(url=f"https://shop.test{path}", method="POST"), ok_tool)


def test_destructive_sql_in_body_blocked(env):
    wrapper, ctx, *_ = env
    with pytest.raises(ActionBlocked):
        wrapper.call(ctx, "api", req(method="POST", body="x'; DROP TABLE users;--"), ok_tool)


@pytest.mark.parametrize("method", ["TRACE", "CONNECT", "BREW"])
def test_unknown_or_dangerous_methods_blocked_even_if_destructive_allowed(env, method):
    wrapper, ctx, *_ = env
    ctx.allow_destructive = True
    with pytest.raises(ActionBlocked):
        wrapper.call(ctx, "api", req(method=method), ok_tool)


def test_get_on_bulk_looking_path_is_still_allowed(env):
    wrapper, ctx, *_ = env
    assert wrapper.call(ctx, "api", req(url="https://shop.test/api/bulk"), ok_tool)


# --- step 4: rate limit ----------
def test_rate_limiter_spaces_calls_to_same_host():
    now, slept = [100.0], []
    rl = RateLimiter(0.5, clock=lambda: now[0], sleep=slept.append)
    assert rl.acquire("shop.test") == 0
    assert rl.acquire("shop.test") == pytest.approx(0.5)
    assert rl.acquire("other.test") == 0  # separate host, separate limit
    assert slept == [pytest.approx(0.5)]


# --- steps 5, 7, 8: secrets, redaction, evidence ----------
def test_secret_reaches_tool_but_never_the_agent_or_storage(env):
    wrapper, ctx, evidence, events, _ = env
    seen = {}

    def leaky_tool(request, secret):
        seen["secret"] = secret
        return ToolRaw(EvidenceKind.RESPONSE, f"echoed {secret} back", f"token {secret}")

    out = wrapper.call(ctx, "api", req(credentials_ref="shop-test-login"), leaky_tool)
    assert seen["secret"] == SECRET  # the tool did get it
    assert SECRET not in out.summary
    assert all(SECRET not in c.decode() for _, c in evidence.saved)
    assert all(SECRET not in repr(e) for e in events.events)


def test_personal_data_redacted_before_storage(env):
    wrapper, ctx, evidence, *_ = env
    body = (
        "email jane@corp.com card 4111 1111 1111 1111 phone +92 300 1234567 Bearer abcdefgh12345678"
    )

    wrapper.call(ctx, "api", req(), lambda r, s: ToolRaw(EvidenceKind.RESPONSE, body, body))
    stored = evidence.saved[0][1].decode()
    for leaked in ("jane@corp.com", "4111", "1234567", "abcdefgh12345678"):
        assert leaked not in stored


def test_evidence_hash_matches_stored_content(env):
    wrapper, ctx, evidence, *_ = env
    wrapper.call(ctx, "api", req(), ok_tool)
    ref, content = evidence.saved[0]
    assert ref.sha256 == sha256_hex(content)


@pytest.mark.parametrize(
    "text, leaked",
    [
        ('{"password": "hunter2hunter2"}', "hunter2hunter2"),
        ("api_key=ABCDEF123456", "ABCDEF123456"),
        ("order 1234567890123456 shipped", None),  # fails Luhn: must NOT be redacted
    ],
)
def test_redaction_patterns(text, leaked):
    out = redact_text(text)
    if leaked:
        assert leaked not in out
    else:
        assert out == text


# --- step 6: timeout + retries ----------
def test_transient_error_is_retried_with_increasing_waits(env):
    wrapper, ctx, _, _, sleeps = env
    attempts = {"n": 0}

    def flaky(request, secret):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise TransientToolError("connection reset")
        return ToolRaw(EvidenceKind.RESPONSE, "ok", "ok")

    assert wrapper.call(ctx, "api", req(), flaky)
    assert attempts["n"] == 3
    assert sleeps == [1.0, 2.0]
    assert ctx.budget.tool_calls_used == 3  # each attempt is counted


def test_gives_up_after_retries_and_records_error(env):
    wrapper, ctx, _, events, _ = env

    def always_down(request, secret):
        raise TransientToolError("connection refused")

    with pytest.raises(ToolFailed):
        wrapper.call(ctx, "api", req(), always_down)
    assert events.events[-1].event_type == "error"


def test_slow_tool_times_out_and_is_treated_as_transient(env):
    wrapper, ctx, *_ = env
    wrapper._timeout_s = 0.05
    wrapper._max_retries = 0

    def slow(request, secret):
        time.sleep(0.3)
        return ToolRaw(EvidenceKind.RESPONSE, "late", "late")

    with pytest.raises(ToolFailed, match="timed out"):
        wrapper.call(ctx, "api", req(), slow)
