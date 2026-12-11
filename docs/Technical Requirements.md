# Technical Requirements: QA Testing Agent

Requirements from the original Technical Requirement Document, each marked with its **status in the code today**.
Flow diagrams show how each group of requirements is met.

Legend: ✅ built and tested · 🟡 partly built · ⏳ planned (Release 2 or production hardening)

## 1. Scope

**In scope:** risk-based planning; functional, API, security, performance and code-scan testing; analysis (dedupe, severity, likely cause);
a two-layer report (verdict and plain English first, developer detail after); storage of runs, findings and evidence.

**Out of scope:** fixing bugs, testing production, replacing human release sign-off, load tests above agreed limits.

## 2. Functional requirements (TR-01 to TR-14)

| ID | Requirement | Owner | Status | Where in the code |
| --- | --- | --- | --- | --- |
| TR-01 | Accept a test request: target, environment, scope, credentials reference | API service | ✅ | `models/request.py`, `POST /runs` |
| TR-02 | Risk-ranked plan; choose testers | Planner | ✅ | `graph/nodes/planner.py`, `models/plan.py` |
| TR-03 | Run testers in parallel | Agent graph | ✅ | `graph/routing.py` (returns a list of nodes) |
| TR-04 | Functional, API, security, performance testers (plus code) | Testers | ✅ | `graph/nodes/*_tester.py`, `code_tester.py` |
| TR-05 | Act only on allowlisted test environments; block production | Tool layer | ✅ | `tools/safety/policy.py`, `Environment` enum has no `production` |
| TR-06 | Evidence for every test (request, response, log, screenshot or timing) | Testers | 🟡 | request/response/metric/code_excerpt stored; **screenshots are live only, not saved as evidence** |
| TR-07 | Remove duplicates; severity and priority | Analyst | ✅ | `analysis/findings.py` |
| TR-08 | Likely cause and fix per finding; Verified or Suspected | Analyst | ✅ | `models/finding.py` |
| TR-09 | Report with verdict and plain summary first | Report writer | ✅ | `analysis/report_builder.py`, `reports/html.py` |
| TR-10 | List every Not tested area with the reason | Report writer | ✅ | `build_coverage`, `TestResult` validator |
| TR-11 | Reject unsupported claims and unclear wording; max 3 rewrites | Reviewer | ✅ | `analysis/review_rules.py`, `route_after_review` |
| TR-12 | Pause for human plan approval | Agent graph | ✅ | `approval_gate`, `RunService._decide` |
| TR-13 | Save runs, findings, evidence, reports; compare two runs | Storage | 🟡 | saving ✅; `GET /runs/compare` returns 501 |
| TR-14 | Export HTML, PDF, Word | Report service | 🟡 | HTML ✅; PDF and Word return 501 |
| (TR-15) | Re-run a single finding | Testers | ⏳ | `POST /findings/{id}/rerun` returns 501 |

Added since the original document: **Recon** (look at the site before planning), **Code scan** (static scan of a public GitHub repo),
**live browser view** (screenshots streamed during the run) and a **React UI**.

### Requirement to component flow

```mermaid
flowchart LR
    R1["TR-01 request"] --> A["API service<br/>validate, allowlist, role"]
    A --> P["TR-02 Planner"]
    P --> H{"TR-12 approval"}
    H --> T["TR-03/04 testers in parallel"]
    T --> W["Safety wrapper<br/>TR-05 allowlist, budget<br/>TR-06 evidence"]
    W --> AN["TR-07/08 Analyst"]
    AN --> WR["TR-09/10 Writer"]
    WR --> RV{"TR-11 Reviewer<br/>max 3 rounds"}
    RV --> ST["TR-13 Save"]
    ST --> EX["TR-14 Export"]
```

## 3. Non-functional requirements

| Category | Requirement | Target | Status | How it is met |
| --- | --- | --- | --- | --- |
| Speed | Plan ready after request | under 2 min | ✅ | A real small-site run, plan to report, takes about 1 to 2.5 min |
| Speed | Full run of a small system (up to 50 tests) | under 30 min | ✅ | Plans are capped at **15** tests; tests run one at a time |
| Reliability | One tester failing must not stop the run | gap listed | ✅ | Failures become `not_tested` + `AgentError` |
| Reliability | Crash recovery | resume from checkpoint | ✅ | `SqliteSaver` + `RunService.resume_unfinished()` (`test_crash_resume.py`) |
| Accuracy | Findings without evidence | zero in final report | ✅ | `Finding` validator rejects Verified without evidence |
| Security | Secrets never in prompts or logs | vault only | 🟡 | referenced by name, injected after the model step, scrubbed from output; vault is env-var based |
| Security | Personal data redacted before storage | redacted | ✅ | `tools/safety/redaction.py`; code-scan secret values masked |
| Cost | Hard token and call budget | stop when reached | ✅ | `Budget` in wrapper + `route_after_planner`; defaults 200k tokens, 200 calls |
| Safety | Destructive actions blocked | unless allowed | ✅ | `check_action_allowed`, `check_ui_step_allowed`, no redirects followed |
| Observability | Every node, tool call and token count recorded | replayable | ✅ | `agent_events` (append-only) |

### Budget and stop flow

```mermaid
flowchart TD
    C["any tool call or LLM call"] --> E{"ensure_room()"}
    E -- "room left" --> RUN["reserve and run"]
    RUN --> U["budget_used += tokens, calls"]
    E -- "exhausted" --> X["BudgetExceeded"]
    X --> G["remaining tests become not_tested<br/>(reason: budget reached)"]
    G --> RPT["report still written,<br/>notice: run stopped at budget"]
    U --> E2{"planner router:<br/>used >= budget?"}
    E2 -- "yes" --> COL["go straight to collect"]
```

## 4. Technology stack

| Layer | Original proposal | Built | Reason or note |
| --- | --- | --- | --- |
| Orchestration | LangGraph, Postgres checkpointer | LangGraph 1.x, **SQLite** checkpointer | Parallel fan-out, loops, interrupt for approval, resume |
| LLM | Claude (strong + fast) | **Groq** (verified live) or **Claude** (adapter tested with fakes), selected by `QA_LLM_PROVIDER` | Free tier for development |
| API | FastAPI | FastAPI + uvicorn | Typed, documented at `/docs` |
| Database | PostgreSQL | **SQLite** via SQLAlchemy 2.x | Postgres is a connection-string change plus Alembic |
| Evidence storage | S3-compatible | Local-disk object store behind an interface | Same interface, swap later |
| Background workers | Celery | Thread pool in `RunService` | One process for the MVP |
| Browser | Playwright | Playwright, one shared Chromium | `uv run playwright install chromium` |
| HTTP | httpx | httpx, no redirects | |
| Security scans | OWASP ZAP baseline | Eight fixed passive checks in code | No scanner dependency |
| Load testing | k6 or Locust | Sequential latency probe (3 to 10 requests) | Cannot take a site down |
| UI | not specified | React 18 + Vite, served by FastAPI | Palette in the [UI/UX Brief](UI%20UX%20Brief.md) |
| Tooling | | `uv` (pyproject + lock), ruff, pytest | No requirements.txt |
| Python | | 3.12+ | |
| Tracing | LangSmith or OpenTelemetry | Own `agent_events` table + SSE | |
| Hosting | Docker, isolated network | Local process | ⏳ |

## 5. Tools, users and guardrails

| Tool | Used by | Guardrail |
| --- | --- | --- |
| http_client | api, security, performance, recon | allowlisted host, rate limit, no redirects, destructive methods blocked |
| browser | functional | allowlist on every sub-request, fresh context per test, click vocabulary only, destructive buttons blocked, one test at a time |
| repo_scanner | code_scan | public GitHub only, shallow read-only clone, never executed, temp copy deleted, secrets masked |

| Role | Can |
| --- | --- |
| admin | everything, including creating and editing targets |
| qa_lead | create runs, approve or reject plans, stop, watch live events |
| developer | read runs, reports, findings, evidence |
| viewer | read runs, reports, findings |

## 6. Configuration (`backend/.env`, prefix `QA_`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `QA_API_TOKENS` | `{}` (nobody can sign in) | JSON map `token → {name, role}` |
| `QA_LLM_PROVIDER` | `auto` | `auto`, `groq`, `anthropic`, `none` |
| `QA_GROQ_API_KEY` | none | Groq key; `QA_GROQ_STRONG_MODEL`, `QA_GROQ_FAST_MODEL` choose models |
| `QA_ANTHROPIC_API_KEY` | none | Claude key; `QA_STRONG_MODEL`, `QA_FAST_MODEL` choose models |
| `QA_DEFAULT_TOKEN_BUDGET` / `QA_DEFAULT_TOOL_CALL_BUDGET` | 200000 / 200 | per-run defaults (max 1,000,000 / 1,000) |
| `QA_DATA_DIR`, `QA_DATABASE_URL` | `data`, SQLite file | where data lives; set a URL to use another database |
| `QA_BROWSER_LIGHT` | true | skip images, video, fonts in the test browser |
| `QA_RATE_LIMIT_INTERVAL_S` | 0.2 | minimum gap between calls to one host |
| `QA_TOOL_TIMEOUT_S`, `QA_LLM_TIMEOUT_S` | 30, 120 | timeouts |
| `QA_WORKER_THREADS` | 4 | background run threads |

## 7. Risks and mitigations

| Risk | Impact | Mitigation | Status |
| --- | --- | --- | --- |
| Agent invents or misreads a bug | trust lost | evidence per finding; reviewer; assumed-test failures stay Suspected | ✅ (re-run to confirm ⏳) |
| Tests hit a production system | real data affected | no `production` environment; allowlist; destructive block | ✅ |
| Agents loop or overspend | cost | round caps (3 plans, 3 rewrites), budgets | ✅ |
| Flaky results | false alarms | repeat failures (API twice, browser once), mark Flaky | ✅ |
| Sensitive data in evidence | privacy | redaction before storage; roles on `/evidence` | ✅ |
| Free-tier model breaks a strict format | retry cost | schema validation and retries; failure becomes a gap | 🟡 |
| SPA sites show little HTML to recon | thin plan | snapshot says so; planner plans fewer, broader tests | 🟡 |

## 8. Acceptance criteria and current state

| Criterion | State |
| --- | --- |
| A request becomes a plan, a full run and a report with no manual step (approval off) | ✅ |
| Every finding links to stored evidence (Verified) | ✅ |
| A non-technical reader can state the verdict and top three problems from page one | ✅ (verdict banner, scoreboard, next steps) |
| Not-tested areas listed with reasons | ✅ |
| A production address is refused | ✅ |
| A run stops cleanly at its budget | ✅ |
| A crashed run resumes from its last checkpoint | ✅ |
| Two runs can be compared | ⏳ (Release 2) |
| Developers reproduce 90% of Verified findings from the steps | not yet measured |

## 9. Open questions carried forward

1. Which system is tested first in production use? (Practice site used so far: `the-internet.herokuapp.com`.)
2. How should testers sign in (form login, token, SSO)? The browser tester cannot log in yet; secrets are never typed into pages.
3. Which LLM provider and hosting location does the company approve?
4. Which export formats do managers prefer (PDF, Word)?
