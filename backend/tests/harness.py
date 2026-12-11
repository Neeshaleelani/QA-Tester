"""The REAL graph, safety wrapper and http tool, driven by a scripted LLM and a fake
web server. No network, no API key. Used by the tests and by scripts/demo_report.py."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from langgraph.checkpoint.memory import MemorySaver

from qa_agent.graph import GraphDeps, build_graph, initial_state
from qa_agent.llm import FakeLLM
from qa_agent.models.analysis import AnalystOutput
from qa_agent.models.checks import ApiCheck, FunctionalCheck, PerfCheck, SecurityCheck
from qa_agent.models.plan import TestPlan
from qa_agent.models.report import ReportNarrative, Review
from qa_agent.models.request import TestRequest
from qa_agent.tools.http_client import make_http_client
from qa_agent.tools.memory import InMemoryEventSink, InMemoryEvidenceStore, StaticSecretProvider
from qa_agent.tools.safety import RateLimiter, SafetyWrapper

TARGET = "https://shop.test"
SECRET = "vault-secret-value-9999"


def case(id_, type_, risk, title="t"):
    return {
        "id": id_,
        "test_type": type_,
        "area": "x",
        "title": title,
        "steps": ["do it"],
        "expected_result": "ok",
        "risk_level": risk,
    }


# What the scripted "planner LLM" returns. TC-008 (security) is outside the scope
# the tests request, so the planner node must drop it.
PLAN = {
    "risk_summary": "Access control and money first.",
    "test_cases": [
        case("TC-001", "api", "high", "List items"),
        case("TC-002", "api", "critical", "Admin needs login"),
        case("TC-003", "functional", "medium"),
        case("TC-005", "api", "low", "Broken page"),
        case("TC-006", "api", "medium", "Unstable page"),
        case("TC-007", "api", "high", "Delete item"),
        case("TC-008", "security", "high"),
    ],
    "selected_testers": ["api", "functional", "security"],
}

HOME_CHECK = {"method": "GET", "path": "/", "expected_status": 200}  # for ids not in CHECKS

# What the scripted "API tester LLM" returns for each case id.
CHECKS = {
    "TC-001": {"method": "GET", "path": "/api/items", "expected_status": 200},
    "TC-002": {"method": "GET", "path": "/api/admin", "expected_status": 401},
    "TC-005": {"method": "GET", "path": "/api/broken", "expected_status": 200},
    "TC-006": {"method": "GET", "path": "/api/flaky", "expected_status": 200},
    "TC-007": {"method": "DELETE", "path": "/api/items/1", "expected_status": 204},
}


def default_analyst(user: str):
    """Scripted analyst: one finding per failing/flaky test it was given."""
    findings = []
    for p in json.loads(user)["problems"]:
        failed = p["status"] == "failed"
        findings.append(
            {
                "title": f"{p['title']} does not work as expected",
                "plain_explanation": f"The {p['area']} area gave a wrong answer.",
                "business_impact": "Some users may see errors.",
                "severity": "high" if failed else "medium",
                "confidence": "verified" if failed else "suspected",
                "area": p["area"],
                "reproduction_steps": p["steps"],
                "expected_result": p["expected_result"],
                "actual_result": p["actual_result"] or "no answer",
                "test_ids": [p["test_id"]],
                "developer_notes": {
                    "likely_cause": "Likely a server error.",
                    "suggested_fix": "Check the server logs.",
                    "how_to_verify": "Repeat the steps.",
                },
            }
        )
    return {"findings": findings}


def default_writer(user: str):
    """Scripted writer: states the verdict first, as the prompt demands."""
    data = json.loads(user)
    board = data["scoreboard"]
    return {
        "summary": (
            f"{data['verdict']}. We planned {board['tests_planned']} tests and "
            f"{board['passed']} passed. We found {len(data['findings'])} problems. "
            "The coverage table lists what was not tested."
        ),
        "next_steps": [
            {"group": "Fix now", "text": f"{f['key']}: {f['title']}", "effort": "small"}
            for f in data["findings"]
        ],
        "recommendations": ["Add an automatic check for each fixed problem."],
        "glossary": {},
    }


def default_reviewer(user: str):
    return {"passed": True, "issues": []}


@dataclass
class Harness:
    deps: GraphDeps
    graph: object
    llm: FakeLLM
    events: InMemoryEventSink
    evidence: InMemoryEvidenceStore
    seen_requests: list[httpx.Request] = field(default_factory=list)
    _n: int = 0

    def start(
        self,
        *,
        approval=False,
        scope=("api", "functional"),
        budgets=None,
        creds=None,
        target=TARGET,
        host="shop.test",
        repo_url=None,
    ):
        self._n += 1
        run_id = f"run-{self._n}"
        request = TestRequest(
            target_url=target,
            environment="staging",
            scope=list(scope),
            approval_required=approval,
            credentials_ref=creds,
            repo_url=repo_url,
            **({"budgets": budgets} if budgets else {}),
        )
        self.deps.register_run(
            run_id,
            request,
            frozenset({host}),
            repo_hosts=frozenset({"github.com"}) if repo_url else frozenset(),
        )
        config = {"configurable": {"thread_id": run_id}}
        result = self.graph.invoke(initial_state(run_id, request), config)
        return run_id, config, result

    def ctx(self, run_id):
        return self.deps.ctx_for(run_id)


def default_server(counter: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/items":
            return httpx.Response(200, json=[{"id": 1}])
        if path == "/api/admin":
            return httpx.Response(401, json={"error": "login required"})
        if path == "/api/broken":
            return httpx.Response(500, text="boom")
        if path == "/api/flaky":
            counter["flaky"] = counter.get("flaky", 0) + 1
            return httpx.Response(500 if counter["flaky"] == 1 else 200)
        return httpx.Response(404)

    return handler


def scripted_llm(
    *,
    plan_handler=None,
    check_handler=None,
    analyst_handler=None,
    writer_handler=None,
    reviewer_handler=None,
    security_handler=None,
    perf_handler=None,
    functional_handler=None,
) -> FakeLLM:
    return FakeLLM(
        {
            TestPlan: plan_handler or (lambda user: PLAN),
            ApiCheck: check_handler
            or (lambda user: CHECKS.get(json.loads(user)["id"], HOME_CHECK)),
            SecurityCheck: security_handler
            or (lambda user: {"check_ids": ["security_headers", "exposed_files"]}),
            PerfCheck: perf_handler or (lambda user: {"path": "/api/items"}),
            FunctionalCheck: functional_handler or (lambda user: {"path": "/"}),
            AnalystOutput: analyst_handler or default_analyst,
            ReportNarrative: writer_handler or default_writer,
            Review: reviewer_handler or default_reviewer,
        }
    )


def fake_http_tool(server=None):
    """An http tool talking to a fake web server. Returns (tool, list of requests seen)."""
    seen: list[httpx.Request] = []
    inner = server or default_server({})

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return inner(request)

    return make_http_client(transport=httpx.MockTransport(recording)), seen


def build_harness(
    *,
    server: Callable[[httpx.Request], httpx.Response] | None = None,
    browser_tool=None,
    repo_tool=None,
    recon=False,
    timeout_s=5,
    **handlers: Callable[[str], object] | None,
) -> Harness:
    """Handlers: plan_handler, check_handler, analyst_handler, writer_handler, reviewer_handler."""
    llm = scripted_llm(**handlers)
    http_tool, seen = fake_http_tool(server)
    events, evidence = InMemoryEventSink(), InMemoryEvidenceStore()
    wrapper = SafetyWrapper(
        secrets=StaticSecretProvider({"shop-login": SECRET}),
        evidence=evidence,
        events=events,
        rate_limiter=RateLimiter(0),
        timeout_s=timeout_s,
        max_retries=2,
        backoff_s=0,
        sleep=lambda s: None,
    )
    deps = GraphDeps(
        llm=llm,
        wrapper=wrapper,
        events=events,
        http_tool=http_tool,
        browser_tool=browser_tool,
        repo_tool=repo_tool,
        recon=recon,
    )
    graph = build_graph(deps, checkpointer=MemorySaver())
    return Harness(deps, graph, llm, events, evidence, seen)
