# Low Level Design: QA Testing Agent

Describes the code as built. Read with the [High Level Design](High%20Level%20Design.md) and the [Backend Schema](Backend%20Schema.md).

## 1. Module map

```
backend/qa_agent/
  main.py            ASGI entry: builds the app, enables the browser only if Chromium is installed
  app.py             create_app(): wires DB, storage, wrapper, graph, service, routes, static UI
  config/            settings.py  (QA_* environment variables)
  api/               routes.py, schemas.py, auth.py
  services/          run_service.py  (background runs, resume, approval)
  graph/
    state.py         RunState + merge rules      routing.py   every conditional edge
    builder.py       nodes and edges             deps.py      GraphDeps (llm, wrapper, tools)
    serde.py         checkpoint serializer
    nodes/           recon, code_scan, planner, approval_gate, api_tester, functional_tester,
                     security_tester, performance_tester, code_tester, tester_common,
                     unavailable, collect, analyst, writer, reviewer, finalise, common
  models/            enums, request, plan, checks, results, finding, report, site, code
  analysis/          findings, report_builder, review_rules, jargon, recon,
                     security_rules, perf_rules, code_rules   (pure functions)
  tools/
    safety/          wrapper, policy, budget, ratelimit, redaction, errors
    http_client.py   browser.py   repo_scanner.py   frames.py   secrets.py   memory.py
  llm/               base, groq, claude, fake, unconfigured, factory
  prompts/           *.v1.md  (versioned, one per agent)
  db/                tables, session, repositories, adapters
  storage/           object_store.py
  reports/           html.py, theme.py, store.py
frontend/src/        App.jsx, api.js, views/{Login,Home,Run,Report}.jsx, components/{Pipeline,BrowserScreen,ui}.jsx
```

### Layering rules (enforced by structure and tests)

1. **Nodes never talk to the database.** `RunService` reads saved graph state and writes through repositories.
2. **Nodes never call tools directly.** They call `deps.wrapper.call(...)`.
3. **Only `routing.py` decides what runs next.**
4. **Prompts and schemas are versioned** (`planner.v1.md`, ...).
5. **Analysis modules are pure.** Observations in, verdict out. No I/O, no model.

## 2. Graph state

```mermaid
classDiagram
    class RunState {
        run_id: str  «set once»
        request: TestRequest  «set once»
        status: RunStatus  «replace»
        site_snapshot: SiteSnapshot  «recon only»
        code_scan: CodeScan  «code_scan only»
        plan: TestPlan  «planner»
        plan_approved: yes|edited|no  «approval_gate»
        plan_feedback: str
        plan_round: int  «caps re-plans at 3»
        findings: list~Finding~  «analyst»
        report_draft: Report  «writer»
        review: Review  «reviewer»
        review_round: int  «0..3»
        report_uri: str  «finalise»
        test_results: list~TestResult~  «APPEND»
        errors: list~AgentError~  «APPEND»
        budget_used: BudgetUsed  «ADD»
    }
```

A node returns only the fields it changes. LangGraph merges them: single-writer fields are replaced; `test_results` and `errors`
use `operator.add`; `budget_used` uses `add_budget` (sums tokens and tool calls). This is what makes parallel testers safe.

## 3. Node specifications

| Node | Reads | Writes | Uses model? | Tools (via wrapper) | Responsibility |
| --- | --- | --- | --- | --- | --- |
| `recon` | request | site_snapshot, errors, budget_used | no | http_client | GET `/` plus up to 4 same-site links; parse pages, forms, buttons. Skipped when scope is code only. |
| `code_scan` | request | code_scan, errors | no | repo_scanner | Shallow clone, scan, delete. Runs only if `repo_url` set and `code` in scope. |
| `planner` | request, site_snapshot, code_scan, plan_feedback | plan, plan_round | strong | none | Risk-ranked plan, max 15 cases. Marks guesses "(assumed)". Code-only runs skip the model. |
| `approval_gate` | plan | plan_approved, plan_feedback | no | none | `interrupt()` until a person decides. |
| `api` | plan | test_results, errors, budget_used | fast | http_client | Model writes `ApiCheck`; code sends it, compares status, repeats a failure twice (flaky detection). |
| `functional` | plan | same | fast | browser | Model writes `FunctionalCheck` (steps); code runs in Chromium; one confirmation re-run. |
| `security` | plan | same | fast | http_client | Model picks `SecurityCheck.check_ids`; fixed code decides. |
| `performance` | plan | same | fast | http_client | Model sets path, samples (3 to 10), `max_p95_ms`; code measures min, median, p95, max. |
| `code` | plan, code_scan | same | no | none | Turns scan issues into `TestResult`s, one per check id. |
| `collect` | state | none | no | none | Barrier. Joins the parallel branches. |
| `analyst` | plan, results, errors | findings | strong | none | Model drafts wording; `build_findings` sets severity, confidence, evidence, dedupes. |
| `writer` | findings, results, review | report_draft | strong | none | Model writes only `ReportNarrative`; `assemble_report` builds every fact. |
| `reviewer` | report_draft | review, review_round | fast | none | `check_report` rules plus an AI pass for unclear wording. |
| `finalise` | all | report_uri, status | no | none | Save report, render HTML, set verdict. |

### Routing table (`graph/routing.py`)

| From | Condition | To |
| --- | --- | --- |
| planner | no plan | END |
| planner | tokens or tool calls used up | collect (everything listed as not tested) |
| planner | `approval_required` false | testers in `plan.selected_testers` (parallel) |
| planner | otherwise | approval_gate |
| approval_gate | `plan_approved == "yes"` | testers |
| approval_gate | `plan_round >= 3` | END (stopped) |
| approval_gate | otherwise | planner |
| reviewer | `review.passed` | finalise |
| reviewer | `review_round < 3` | writer |
| reviewer | otherwise | finalise (open issues copied to `unresolved_issues`, shown in the report) |

## 4. Shared tester loop (`tester_common.run_cases`)

```mermaid
flowchart TD
    A["for each TestCase of this tester's type"] --> B{"budget / run active?"}
    B -- "no" --> N["not_tested(reason)"]
    B -- "yes" --> C["call_llm(system prompt, case, schema)<br/>validated into a check object"]
    C -- "invalid after retries" --> N
    C --> D["execute(ctx, tally, case, check, base_url)"]
    D -->|"ActionBlocked / HostNotAllowed"| N
    D -->|"ToolFailed"| N
    D --> R["TestResult<br/>(evidence id attached)"]
    N --> E["announce_result -> agent_events (test_result)"]
    R --> E
    E --> A
```

A tester failure becomes a `not_tested` result plus an `AgentError`. It never stops the other testers or the run.

## 5. SafetyWrapper pipeline (`tools/safety/wrapper.py`)

```mermaid
flowchart TD
    IN["tool request"] --> G1{"1 run active?<br/>(not stopped)"}
    G1 --> G2{"2 budget has room?"}
    G2 --> G3{"3 host on allowlist?<br/>exact match; no user:pass@ URLs;<br/>repo_scanner uses repo host list"}
    G3 --> G4{"4 action allowed?<br/>DELETE, bulk paths, DROP/TRUNCATE bodies,<br/>CONNECT/TRACE blocked"}
    G4 --> G5["4b rate limit per host"]
    G5 --> S5["5 fetch secret by NAME<br/>(never shown to the model)"]
    S5 --> S6["6 run tool in pool with timeout,<br/>limited retries (each attempt costs budget)"]
    S6 --> S7["7 scrub secret + redact personal data"]
    S7 --> S8["8 save evidence (hash, URI) to DB + object store"]
    S8 --> S9["9 log agent_event"]
    S9 --> OUT["10 ToolOutcome: summary, evidence_id, facts, attempts"]
    G1 -. "SafetyViolation" .-> X["refusal logged, raised to caller"]
    G2 -. "BudgetExceeded" .-> X
    G3 -. "HostNotAllowed" .-> X
    G4 -. "ActionBlocked" .-> X
```

Browser-specific policy (`check_ui_step_allowed`): a `click` whose target matches
`delete|remove|destroy|purge|wipe|drop|deactivate|close account|unsubscribe|pay|buy|purchase|place order|confirm order|checkout`
is refused unless the target has `allow_destructive`. Inside Chromium every request is also checked against the allowlist; anything else is aborted and reported.

## 6. Tools

| Tool | File | Behaviour |
| --- | --- | --- |
| `http_client` | `tools/http_client.py` | httpx; never follows redirects (so a redirect cannot leave the allowlist); returns status, headers, cookies, body sample, timing. |
| `browser` | `tools/browser.py` | One shared Chromium on one dedicated thread; fresh isolated context per call; closed after 45 s idle; light mode skips images, video, fonts; steps limited to `click`, `fill`, `expect_text`, `expect_url_contains`, `expect_title_contains`; screenshots go to `FRAMES` (memory only) for the live view. |
| `repo_scanner` | `tools/repo_scanner.py` | `git clone --depth 1 --single-branch --no-tags` into a temp dir (hooks not copied, file protocol blocked, 90 s, 150 MB cap), `scan_directory`, then delete. Public GitHub only. Nothing is executed or imported. |

## 7. Deterministic rules

### Verdict (`analysis/report_builder.compute_verdict`)

| Condition | Verdict |
| --- | --- |
| any Critical finding, or any **Verified** High finding | `not_ready` |
| any other finding, or any `not_tested` result | `ready_with_conditions` |
| none of the above | `ready` |

### Confidence (`analysis/findings.py`)

- A failure from an **assumed** test case (planner guessed the page) is `suspected`.
- A **heuristic** code check (`route_auth`) is always `suspected`.
- `verified` requires at least one evidence id; the `Finding` validator rejects it otherwise.

### Security checks (`analysis/security_rules.py`, all passive)

`https`, `security_headers`, `server_banner`, `cors`, `cookie_flags`, `directory_listing`, `error_leak`, `exposed_files`
(`/.env`, `/.git/config`, `/.git/HEAD`, `/server-status`, `/phpinfo.php`, `/wp-config.php.bak`, each matched against the real file's signature so a catch-all SPA is not falsely accused).

### Code checks (`analysis/code_rules.py`, Python `ast`, never executed)

`secrets` (Critical, value masked), `dangerous_calls`, `sql_injection`, `insecure_settings`, `weak_crypto`, `route_auth` (heuristic), `dependencies`, `hygiene`.
Limits: 3000 files, 200 KB per file, 25 issues per check.

### Reviewer (`analysis/review_rules.py`)

Rejects: a claim with no evidence, jargon not in the glossary (`analysis/jargon.py`), a coverage gap with no reason. At most 3 rewrite rounds.

## 8. RunService (`services/run_service.py`)

```mermaid
stateDiagram-v2
    [*] --> queued: create_run (idempotency key checked)
    queued --> planning: _start in worker thread
    planning --> awaiting_approval: graph interrupt
    awaiting_approval --> running: approve
    awaiting_approval --> planning: reject / edit
    planning --> running: approval not required
    running --> analysing
    analysing --> writing
    writing --> reviewing
    reviewing --> writing: rewrite
    reviewing --> complete
    planning --> failed
    running --> stopped: stop(), budget or 3 rejections
    complete --> [*]
    failed --> [*]
    stopped --> [*]
```

- `_decide` uses a **compare-and-set** transition (`awaiting_approval` to `planning|running`), so two simultaneous decisions cannot both win.
- `_drive` streams the graph, syncs run status and budgets after every node (`_sync_live`) and persists plan, findings and report at the end (`_finish`).
- `resume_unfinished()` runs on startup (FastAPI lifespan) and re-drives every in-flight run from its checkpoint.
- `stop()` marks the run stopped; the wrapper's `ctx.is_active` check refuses further tool calls. A model call already in flight is not cancelled.

## 9. API endpoints

| Method and path | Role | Purpose |
| --- | --- | --- |
| `GET /health` | none | status, `llm_configured` |
| `POST /runs` | qa_lead, admin | create a run (`Idempotency-Key` header supported) |
| `GET /runs` | any | list, filter by `status`, `target_id`; `limit`, `offset` |
| `GET /runs/{id}` | any | run plus latest plan |
| `GET /runs/{id}/events` | qa_lead, admin | SSE stream; resume with `?after=<id>` |
| `GET /runs/{id}/frames` | qa_lead, admin | live browser screenshots |
| `POST /runs/{id}/plan/approve` | qa_lead, admin | approve |
| `POST /runs/{id}/plan/reject?edit=` | qa_lead, admin | reject or request edit, with feedback |
| `POST /runs/{id}/stop` | qa_lead, admin | stop |
| `GET /runs/{id}/report` | any | latest report JSON |
| `GET /runs/{id}/report/export?format=html` | any | download HTML (pdf and docx return 501) |
| `GET /runs/{id}/findings`, `GET /findings/{id}` | any | findings with evidence summaries |
| `GET /evidence/{id}` | developer and up | evidence content, hash re-verified |
| `GET/POST/PATCH /targets` | list: qa_lead; write: admin | manage targets and allowlist |
| `GET /runs/compare`, `POST /findings/{id}/rerun` | | 501, Release 2 |

Auth: `Authorization: Bearer <token>`; tokens from `QA_API_TOKENS`, compared in constant time; an empty list means nobody gets in.
Errors from `RunService` map to HTTP via `ServiceError.status_code` (404, 409, 403, 503, 422).

## 10. LLM layer

```mermaid
classDiagram
    class LLM {
        <<interface>>
        +structured(agent, system, user, schema) LLMResult
    }
    LLM <|.. GroqLLM
    LLM <|.. ClaudeLLM
    LLM <|.. FakeLLM
    LLM <|.. UnconfiguredLLM
    class factory {
        build_llm(settings)
    }
    factory ..> LLM
```

`QA_LLM_PROVIDER = auto | groq | anthropic | none`. `auto` prefers Groq, then Claude, else `UnconfiguredLLM` (the API starts; creating a run returns 503).
Strong model for planner, analyst, writer, reviewer; fast model for testers. Every answer is validated against a Pydantic schema; invalid answers are retried, then become a gap.

## 11. Front end (React 18 + Vite)

| File | Role |
| --- | --- |
| `App.jsx` | Hash router (`#/`, `#/run/<id>`, `#/report/<id>`), top bar, health pill, sign-out |
| `api.js` | `fetch` wrapper with bearer token in `localStorage`; fires `qa-auth-error` on 401; SSE reader; blob download |
| `views/Home.jsx` | Target picker or new URL, scope toggles (functional, api, security, performance, code), repo URL, approval toggle, recent runs |
| `views/Run.jsx` | Live view: header gauges, pipeline, approve/reject, test board, site map, request-speed chart, activity log, live browser |
| `views/Report.jsx` | Verdict banner, scoreboard, next steps, coverage, findings, test log, export |
| `components/Pipeline.jsx` | Animated agent strip: recon, code scan, planner, approval, testers, analyst, writer, reviewer |
| `components/BrowserScreen.jsx` | Polls `/frames` for the live Chromium view |

## 12. Test strategy

| Layer | Examples (`backend/tests/unit/`) |
| --- | --- |
| Safety | `test_safety.py`: one test per wrapper rule |
| Routing and state | `test_routing_and_state.py`, `test_graph_flow.py`, `test_crash_resume.py` |
| Analysis | `test_analysis.py`, `test_recon.py`, `test_code_scan.py` |
| Testers | `test_new_testers.py`, `test_http_client.py`, `test_browser_real.py` |
| LLM adapters | `test_claude_adapter.py`, `test_groq_and_factory.py` |
| API and DB | `test_api.py`, `test_db.py`, `test_report_flow.py`, `test_models.py` |

`FakeLLM` plus a scripted HTTP tool run the real graph with no key and no network. Run: `uv run pytest`.
