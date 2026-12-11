"""Security, performance and functional testers (functional with a fake browser tool)."""

import json
import time

import httpx
import pytest
from pydantic import ValidationError

from qa_agent.analysis import security_rules as sec
from qa_agent.analysis.perf_rules import latency_stats, percentile
from qa_agent.models.checks import BrowserStep, FunctionalCheck, PerfCheck, SecurityCheck
from qa_agent.models.enums import EvidenceKind, TestStatus
from qa_agent.tools.safety import ActionBlocked, ToolRaw
from qa_agent.tools.safety.policy import check_ui_step_allowed
from tests.harness import case

GOOD_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'self'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
}


def plan_of(*cases_):
    types = sorted({c["test_type"] for c in cases_})
    return {"risk_summary": "x", "test_cases": list(cases_), "selected_testers": types}


def results(result):
    return {r.test_id: r for r in result["test_results"]}


# --- pure rules -------------------------------------------------------------------------------
def test_security_header_rule_names_what_is_missing():
    r = sec.check_security_headers({"headers": {"x-content-type-options": "nosniff"}}, "https://a")
    assert not r.ok
    assert "Content-Security-Policy" in r.detail and "Strict-Transport-Security" in r.detail
    assert "X-Content-Type-Options" not in r.detail


def test_hsts_is_only_required_over_https():
    headers = {k.lower(): v for k, v in GOOD_HEADERS.items() if k != "Strict-Transport-Security"}
    assert sec.check_security_headers({"headers": headers}, "http://a").ok
    assert not sec.check_security_headers({"headers": headers}, "https://a").ok


def test_banner_cors_cookie_and_leak_rules():
    assert not sec.check_server_banner({"headers": {"server": "nginx/1.18.0"}}).ok
    assert sec.check_server_banner({"headers": {"server": "nginx"}}).ok
    cors = {
        "headers": {"access-control-allow-origin": "*", "access-control-allow-credentials": "true"}
    }
    assert not sec.check_cors(cors).ok
    assert sec.check_cors({"headers": {"access-control-allow-origin": "*"}}).ok
    weak = {"set_cookies": ["sid=1; Path=/"]}
    assert "HttpOnly/SameSite/Secure" in sec.check_cookie_flags(weak, "https://a").detail
    strong = {"set_cookies": ["sid=1; HttpOnly; Secure; SameSite=Lax"]}
    assert sec.check_cookie_flags(strong, "https://a").ok
    assert not sec.check_error_leak({"body": "Traceback (most recent call last):\n  File"}).ok
    assert not sec.check_directory_listing(
        {"status": 200, "body": "<title>Index of /backup</title>"}
    ).ok


def test_exposed_file_needs_the_real_signature_not_just_a_200():
    spa = {"status": 200, "body": "<html><div id=root></div></html>"}
    assert not sec.check_exposed("/.env", spa)  # a catch-all page is not an exposed .env
    assert sec.check_exposed("/.env", {"status": 200, "body": "APP_KEY=base64abc\nDEBUG=true"})
    assert not sec.check_exposed("/.env", {"status": 403, "body": "APP_KEY=x"})


def test_latency_percentiles_use_nearest_rank():
    assert percentile([10, 20, 30, 40, 50], 95) == 50  # p95 of 5 samples is the slowest
    stats = latency_stats([50, 10, 30])
    assert (stats.min_ms, stats.median_ms, stats.max_ms) == (10, 30, 50)


# --- schemas (the model's answer is validated like any other) ---------------------------------
def test_check_schemas_reject_hosts_and_bad_steps():
    with pytest.raises(ValidationError):
        SecurityCheck(check_ids=["https"], path="http://evil.test/")
    with pytest.raises(ValidationError):
        SecurityCheck(check_ids=["sql_injection_attack"], path="/")  # not in the catalog
    with pytest.raises(ValidationError):
        PerfCheck(path="/x", samples=500)  # not a load test
    with pytest.raises(ValidationError):
        BrowserStep(action="fill", target="Email")  # fill needs a value
    with pytest.raises(ValidationError):
        FunctionalCheck(path="//evil.test")
    assert FunctionalCheck(steps=[BrowserStep(action="click", target="Buy")]).path == "/"


def test_destructive_clicks_are_blocked_but_normal_ones_are_not():
    for label in ("Delete account", "Pay now", "Place order", "Checkout"):
        with pytest.raises(ActionBlocked):
            check_ui_step_allowed("click", label, allow_destructive=False)
    check_ui_step_allowed("click", "Add to wishlist", allow_destructive=False)
    check_ui_step_allowed("click", "Delete account", allow_destructive=True)
    check_ui_step_allowed("fill", "Delete", allow_destructive=False)  # typing is not clicking


# --- security tester, end to end through the real graph ---------------------------------------
def security_server(*, headers=None, cookie=None, env=None, leak=False, spa=False):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        h = dict(headers or {})
        if path == "/.env" and env:
            return httpx.Response(200, text=env)
        if path == "/qa-agent-probe-not-found" and leak:
            return httpx.Response(500, text="Traceback (most recent call last): boom")
        if path == "/":
            if cookie:
                h["Set-Cookie"] = cookie
            return httpx.Response(200, text="<html>home</html>", headers=h)
        return httpx.Response(200, text="<html>app</html>") if spa else httpx.Response(404)

    return handler


def run_security(make_harness, server, check_ids, **start):
    h = make_harness(
        server=server,
        plan_handler=lambda u: plan_of(case("TC-S1", "security", "high", "Basic hardening")),
        security_handler=lambda u: {"check_ids": check_ids},
    )
    _, _, result = h.start(scope=("security",), **start)
    return h, results(result)["TC-S1"], result


def test_weak_site_fails_with_the_missing_headers_named(make_harness):
    _, r, _ = run_security(
        make_harness,
        security_server(headers={"Server": "nginx/1.18.0"}),
        ["security_headers", "server_banner"],
    )
    assert r.status == TestStatus.FAILED
    assert "missing headers" in r.actual_result and "nginx/1.18.0" in r.actual_result
    assert r.evidence_ids  # observed results always carry evidence


def test_hardened_site_passes(make_harness):
    server = security_server(headers=GOOD_HEADERS, cookie="sid=1; HttpOnly; Secure; SameSite=Lax")
    _, r, _ = run_security(
        make_harness, server, ["https", "security_headers", "cookie_flags", "exposed_files"]
    )
    assert r.status == TestStatus.PASSED, r.actual_result


def test_exposed_env_file_is_found_but_a_catch_all_site_is_not_accused(make_harness):
    _, r, _ = run_security(
        make_harness, security_server(env="APP_KEY=base64abc\nDEBUG=true"), ["exposed_files"]
    )
    assert r.status == TestStatus.FAILED and "/.env" in r.actual_result

    _, r, _ = run_security(make_harness, security_server(spa=True), ["exposed_files"])
    assert r.status == TestStatus.PASSED  # 200 for every URL, but no real secret inside


def test_error_page_leaking_a_stack_trace_fails(make_harness):
    _, r, _ = run_security(make_harness, security_server(leak=True), ["error_leak"])
    assert r.status == TestStatus.FAILED and "technical internals" in r.actual_result


def test_security_probes_never_send_the_credential(make_harness):
    h, r, _ = run_security(
        make_harness, security_server(), ["security_headers", "exposed_files"], creds="shop-login"
    )
    assert h.seen_requests
    assert all("authorization" not in req.headers for req in h.seen_requests)
    assert all(req.method == "GET" for req in h.seen_requests)  # read-only, always


# --- performance tester -----------------------------------------------------------------------
def run_perf(make_harness, server, **check):
    h = make_harness(
        server=server,
        plan_handler=lambda u: plan_of(case("TC-P1", "performance", "medium", "Items is fast")),
        perf_handler=lambda u: {"path": "/api/items", **check},
    )
    _, _, result = h.start(scope=("performance",))
    return h, results(result)["TC-P1"]


def test_fast_endpoint_passes_and_reports_the_numbers(make_harness):
    h, r = run_perf(make_harness, lambda req: httpx.Response(200, json=[]), samples=4)
    assert r.status == TestStatus.PASSED
    assert "x4" in r.actual_result and "p95" in r.actual_result
    assert len(h.seen_requests) == 4 and len(r.evidence_ids) == 4  # exactly what was asked


def test_slow_endpoint_fails_the_limit(make_harness):
    def slow(request):
        time.sleep(0.15)
        return httpx.Response(200, json=[])

    _, r = run_perf(make_harness, slow, samples=3, max_p95_ms=100)
    assert r.status == TestStatus.FAILED and "over the 100ms limit" in r.actual_result


def test_errors_during_the_probe_fail_the_test(make_harness):
    _, r = run_perf(make_harness, lambda req: httpx.Response(500), samples=3)
    assert r.status == TestStatus.FAILED and "[500]" in r.actual_result


# --- functional tester with a fake browser (real browser tests: test_browser_real.py) --------
def fake_browser(*outcomes):
    """Each call returns the next prepared facts dict (the last one repeats)."""
    calls: list[dict] = []

    def tool(request, secret):
        payload = json.loads(request.body)
        calls.append({"url": request.url, **payload})
        facts = outcomes[min(len(calls) - 1, len(outcomes) - 1)]
        return ToolRaw(EvidenceKind.LOG, json.dumps(facts), "fake browser", facts)

    return tool, calls


def facts(*, ok=2, total=2, status=200, failed=None, errors=(), blocked=()):
    return {
        "status": status, "title": "Shop", "final_url": "x", "steps_total": total,
        "steps_ok": ok, "failed_step": failed, "page_errors": list(errors),
        "console_errors": 0, "failed_requests": [], "blocked_hosts": list(blocked),
        "elapsed_ms": 5,
    }  # fmt: skip


def run_functional(make_harness, browser, steps):
    h = make_harness(
        browser_tool=browser,
        plan_handler=lambda u: plan_of(case("TC-F1", "functional", "high", "Search works")),
        functional_handler=lambda u: {"path": "/search", "steps": steps},
    )
    _, _, result = h.start(scope=("functional",))
    return h, results(result)["TC-F1"]


STEPS = [
    {"action": "fill", "target": "Search", "value": "shoes"},
    {"action": "expect_text", "value": "Results"},
]


def test_functional_pass_sends_steps_and_allowlist_to_the_browser(make_harness):
    tool, calls = fake_browser(facts())
    _, r = run_functional(make_harness, tool, STEPS)
    assert r.status == TestStatus.PASSED and len(calls) == 1
    assert calls[0]["url"] == "https://shop.test/search"
    assert calls[0]["allowed_hosts"] == ["shop.test"]  # the browser polices its own requests
    assert calls[0]["steps"][0] == {"action": "fill", "target": "Search", "value": "shoes"}


def test_functional_failure_names_the_step_and_is_confirmed_once(make_harness):
    failed = {"action": "expect_text", "value": "Results", "error": "timeout waiting for text"}
    tool, calls = fake_browser(facts(ok=1, failed=failed))
    _, r = run_functional(make_harness, tool, STEPS)
    assert r.status == TestStatus.FAILED and len(calls) == 2  # one re-run to rule out flakiness
    assert "expect_text 'Results'" in r.actual_result and "1/2" in r.actual_result


def test_functional_flaky_when_the_rerun_passes(make_harness):
    failed = {"action": "expect_text", "value": "Results", "error": "slow"}
    tool, _ = fake_browser(facts(ok=1, failed=failed), facts())
    _, r = run_functional(make_harness, tool, STEPS)
    assert r.status == TestStatus.FLAKY


def test_javascript_errors_fail_a_scenario_and_blocked_hosts_are_reported(make_harness):
    tool, _ = fake_browser(facts(errors=["TypeError: x is undefined"], blocked=["ads.evil.test"]))
    _, r = run_functional(make_harness, tool, STEPS)
    assert r.status == TestStatus.FAILED
    assert "JavaScript error" in r.actual_result and "ads.evil.test" in r.actual_result


def test_destructive_click_is_refused_before_the_browser_starts(make_harness):
    tool, calls = fake_browser(facts())
    _, r = run_functional(make_harness, tool, [{"action": "click", "target": "Delete account"}])
    assert r.status == TestStatus.NOT_TESTED and "blocked by safety rules" in r.not_tested_reason
    assert calls == []


def test_without_a_browser_functional_cases_are_honest_gaps(make_harness):
    _, r = run_functional(make_harness, None, STEPS)
    assert r.status == TestStatus.NOT_TESTED and "playwright install" in r.not_tested_reason


def test_exposed_files_can_be_limited_to_the_files_the_case_names(make_harness):
    server = security_server(env="APP_KEY=base64abc\nDEBUG=true")  # .env exposed, .git is not
    h = make_harness(
        server=server,
        plan_handler=lambda u: plan_of(case("TC-S1", "security", "high", "No .git folder exposed")),
        security_handler=lambda u: {"check_ids": ["exposed_files"], "files": ["/.git/config"]},
    )
    _, _, result = h.start(scope=("security",))
    r = results(result)["TC-S1"]
    assert r.status == TestStatus.PASSED  # the exposed .env is a different test's business
    assert [req.url.path for req in h.seen_requests] == ["/.git/config"]


def test_https_is_not_demanded_of_a_local_address():
    assert sec.check_https("http://127.0.0.1:8000/").ok
    assert sec.check_https("http://localhost:3000").ok
    assert not sec.check_https("http://shop.example.com/").ok
