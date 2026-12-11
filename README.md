# QA Testing Agent

An AI "QA team" that tests a website or web API for you and writes **one report** that two
kinds of people can read:

- **Managers** get the answer first: *Ready to ship? Yes / Not yet / Not ready*, in plain English.
- **Developers** get the detail after it: steps to reproduce, evidence, likely cause.

## Live demo

**Try it here:** https://qa-tester-production-5e534c1d.up.railway.app/

Paste this access token on the login page:

```
qa-neesha-8f3k29xz
```

How to try it:

1. Log in with the token above.
2. Pick a site in **New analysis** (or add a new one you own), choose what to test, and press **Start analysis**.
3. Watch the agent team work live, then read the report: the verdict first, the details after.
4. Optional: add a public GitHub repository link and tick **Code** to scan the source code too.

Notes about the hosted demo:

- It is a demo, so please only test sites you own or have permission to test. A good practice site is https://the-internet.herokuapp.com.
- The real-browser tester needs Chromium, which is not installed on the host. Browser tests show as "Not tested"; the API, security, speed and code testers all work.
- It runs on a free AI model with a small budget per run, and saved runs may be cleared when the app is redeployed.

Design documents live in [docs/](docs/) (see the [document index](#design-documents) below). We build **Release 1 (MVP)** from the Product Requirements.

---

## 1. What it does, in plain words

Think of a small QA team where each member has one job:

| Member | Job | Who does the work |
| --- | --- | --- |
| **Recon** | Looks at the site first (home page and a few links): pages, forms, buttons | Plain code, read-only |
| **Planner** | Writes a test plan from what Recon saw, riskiest things first (max 15 tests) | AI model |
| **You (approval)** | Look at the plan and say "go" or "no" | Human |
| **API tester** | Sends requests and checks the answers | AI writes the check, code runs it |
| **Functional tester** | Uses the site in a **real browser** (open, click, type, see text) | AI writes the steps, code drives Chromium |
| **Security tester** | Safe read-only checks: HTTPS, security headers, cookies, exposed `.env`/`.git`, error leaks | AI picks the checks, fixed code runs them |
| **Performance tester** | Times a page or API a few times and compares with a limit | AI sets the limit, code measures |
| **Analyst** | Looks at what failed and groups it into findings | AI proposes, code decides |
| **Writer** | Writes the plain-English report | AI model |
| **Reviewer** | Checks the report for unsupported claims and hard words | Code rules + AI |

> **The golden rule: the AI proposes, the code decides.**
> The AI only writes *words* and gives *judgement*. Code owns every fact: which hosts may be
> touched, the test counts, the verdict, the evidence. So the AI cannot invent a pass, skip a
> safety check, or claim something it has no evidence for.

---

## 2. The flow, step by step

```mermaid
flowchart TD
    U([You: test my site]) --> RC["<b>Recon</b><br/>reads the home page and links:<br/>real pages, forms, buttons"]
    RC --> P["<b>Planner</b><br/>writes a test plan from what is<br/>really there, riskiest first"]
    P --> G{{"<b>Approval gate</b> (optional)<br/>run pauses until you decide"}}
    G -- "reject: re-plan (max 3, then stop)" --> P
    G -- approve --> T

    subgraph T["Testers run in parallel, each through the safety wrapper"]
        direction LR
        A1["API<br/>requests and status"]
        A2["Functional<br/>real browser"]
        A3["Security<br/>safe read-only checks"]
        A4["Performance<br/>latency probe"]
    end

    T --> C["<b>Collect</b><br/>gather every result"]
    C --> AN["<b>Analyst</b><br/>groups failures into findings;<br/>code sets severity and evidence"]
    AN --> W["<b>Writer</b><br/>plain-English report"]
    W --> R{"<b>Reviewer</b><br/>unsupported claims?<br/>hard words?"}
    R -- "fails: rewrite (max 3 rounds)" --> W
    R -- "passes, or rounds used up<br/>(then with a visible notice)" --> F["<b>Finalise</b><br/>save the report"]
    F --> OUT([Report: verdict first,<br/>developer detail after])

    classDef human fill:#D9EFBD,stroke:#450C3F,color:#450C3F;
    classDef ai fill:#450C3F,stroke:#450C3F,color:#F5FBDA;
    classDef code fill:#F5FBDA,stroke:#450C3F,color:#450C3F;
    classDef soon fill:#ffffff,stroke:#999999,color:#666666,stroke-dasharray: 4 3;
    class U,G,OUT human;
    class P,W,R ai;
    class RC code;
    class C,AN,F,A1,A2,A3,A4 code;
```

Colour key: **dark maroon** = the AI writes or judges here, **cream** = plain code,
**green** = a human or the final output.

### The life of a run

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> planning
    planning --> awaiting_approval: plan saved
    awaiting_approval --> running: approved
    awaiting_approval --> planning: rejected, re-plan
    awaiting_approval --> stopped: rejected 3 times
    planning --> running: approval not required
    running --> analysing
    analysing --> writing
    writing --> reviewing
    reviewing --> writing: needs a rewrite
    reviewing --> complete: passed, or 3 rewrites used
    planning --> failed
    running --> stopped: stop button or budget reached
    complete --> [*]
    failed --> [*]
    stopped --> [*]
```

### Who talks to whom (one run)

```mermaid
sequenceDiagram
    actor L as QA lead
    participant API as FastAPI
    participant S as RunService
    participant G as LangGraph agents
    participant M as Model (Groq or Claude)
    participant W as Safety wrapper
    participant X as Target system

    L->>API: POST /runs
    API->>S: start run in the background
    S->>G: planner
    G->>M: write a test plan
    M-->>G: plan (checked against the schema)
    G-->>L: paused, awaiting approval
    L->>API: POST /runs/id/plan/approve
    S->>G: resume
    loop every test case
        G->>M: write the check
        G->>W: call the target
        W->>X: request (allowlisted host only)
        X-->>W: response
        W-->>G: summary + hashed evidence
    end
    G->>M: analyse, write, review
    G-->>S: report saved
    L->>API: GET /runs/id/report
    API-->>L: verdict first, then findings
```

**In one sentence:** *request → look at the site → plan → you approve → tests run → findings → report → review → done.*

All four testers work. If something cannot be tested (for example the browser is not
installed, a click is blocked as destructive, or the site is unreachable), the report says
**"not tested"** with the reason. It never pretends.

### What each tester will and will not do

| Tester | Does | Never does |
| --- | --- | --- |
| API | Any allowed request; compares the status; repeats a failure twice to spot flaky tests | DELETE, bulk or destructive calls |
| Functional | Real Chromium, fresh and isolated per test; steps: click, fill, expect text/URL/title; fails on JavaScript errors | Click Delete / Pay / Buy / Checkout; load anything from a host that is not allowlisted (it is blocked and reported) |
| Security | 8 fixed checks (see below); judged by code, so no false claims | Attack, fuzz, guess passwords or send credentials |
| Performance | 3 to 10 sequential requests; min, median, p95, max versus a limit | Load testing: that could take a site down |

Security checks: `https`, `security_headers`, `server_banner`, `cors`, `cookie_flags`,
`directory_listing`, `error_leak`, `exposed_files`.

### What the verdict means

| Verdict | Meaning |
| --- | --- |
| **Ready** | No serious problems found in what was tested |
| **Almost ready** | Small problems; fix them soon |
| **Not ready** | A serious problem (or a failed critical test) was found |

---

## 3. Architecture (how the code is organised)

```mermaid
flowchart TB
    UI["<b>React UI</b> (built, served by FastAPI)<br/>login, new run, approve plan,<br/>live progress, report"]
    API["<b>FastAPI</b><br/>REST routes, bearer-token auth<br/>roles: admin, qa_lead, developer, viewer"]
    SVC["<b>RunService</b><br/>runs the graph in the background,<br/>saves progress after every step,<br/>resumes unfinished runs after a crash"]

    subgraph BRAIN["Agents"]
        AG["<b>LangGraph agents</b><br/>planner, testers, analyst,<br/>writer, reviewer"]
        LLM["<b>LLM interface</b>"]
        GROQ["Groq (free)"]
        CL["Claude"]
        FK["Fake (tests)"]
        AG --> LLM
        LLM --> GROQ
        LLM --> CL
        LLM --> FK
    end

    subgraph STORE["Storage"]
        DB[("<b>SQLite</b><br/>runs, plans, findings,<br/>reports, events")]
        OBJ[("<b>Object store</b><br/>evidence and reports,<br/>SHA-256 verified")]
        CK[("<b>Checkpoints</b><br/>lets a crashed run resume")]
    end

    SAFE{{"<b>SAFETY WRAPPER</b><br/>the only door to the outside world"}}
    TGT["<b>Target system</b><br/>only hosts on the allowlist"]

    UI -- "HTTPS + token" --> API --> SVC --> AG
    SVC --> DB
    SVC --> CK
    AG -- every tool call --> SAFE --> TGT
    SAFE --> OBJ
    SAFE --> DB

    classDef maroon fill:#450C3F,stroke:#450C3F,color:#F5FBDA;
    classDef cream fill:#F5FBDA,stroke:#450C3F,color:#450C3F;
    classDef green fill:#D9EFBD,stroke:#450C3F,color:#450C3F;
    class AG,LLM,SAFE maroon;
    class API,SVC,GROQ,CL,FK cream;
    class DB,OBJ,CK,TGT,UI green;
```

### Folder map

```
backend/qa_agent/
  config/    settings and budgets
  models/    typed schemas every agent must return (validated at the boundary)
  llm/       LLM interface + Groq, Claude and Fake adapters + provider factory
  prompts/   versioned prompt files (planner.v1.md, api_tester.v1.md, ...)
  graph/     shared state, routing rules, one file per agent node (recon, code_scan, planner, 5 testers, analyst, writer, reviewer), graph builder
  analysis/  recon parsing, security/performance/code rules, findings, verdict, coverage, reviewer rules (plain, testable code)
  reports/   HTML template and brand theme (colours checked for readability)
  tools/
    safety/  the single gate every tool call passes through
    http_client.py  the HTTP tool (never follows redirects)
    browser.py      real Chromium (Playwright), one shared instance
    repo_scanner.py shallow read-only clone of a public GitHub repo, then scan
  db/        tables, repositories (all SQL), SQL-backed adapters
  storage/   object store for evidence and exported reports (hash-checked)
  services/  RunService: background runs, saved progress, crash resume
  api/       REST routes, bearer-token auth, role checks
frontend/src/  React UI: views (Login, Home, Run, Report) and components
```

### Why it is safe to point at a real system

Agents never get raw tools. **Every** call goes through `SafetyWrapper`, which, in order:

1. checks the run is still active and inside its token/tool budget
2. checks the host is on the **allowlist** (exact match; tricks like `good.com@evil.com` are refused)
3. blocks destructive actions (DELETE, bulk or destructive paths)
4. rate-limits calls per host
5. injects secrets from the vault (the agent never sees them)
6. runs the call with a timeout and limited retries
7. redacts personal data
8. stores the response as **hashed, tamper-evident evidence**
9. logs an event for the audit trail

There is one test per rule in [backend/tests/unit/test_safety.py](backend/tests/unit/test_safety.py).
Runs also have a hard budget: when tokens or tool calls run out, the run stops and the
report lists whatever did not run.

---

## 4. The UI flow (React, built)

Full detail in the [UI/UX Brief](docs/UI%20UX%20Brief.md).

The screens map one-to-one onto API calls that already exist, so the UI is a thin layer.
Palette: Maroon `#450C3F`, Sage `#B9D175`, Mint `#D9EFBD`, Cream `#F5FBDA`.

```mermaid
flowchart LR
    S1["<b>1 Login</b><br/>paste a token"] --> S2["<b>2 Targets</b><br/>list or add;<br/>must be allowlisted"]
    S2 --> S3["<b>3 New run</b><br/>what to test<br/>+ optional budget"]
    S3 --> S4["<b>4 Review plan</b><br/>approve or reject"]
    S4 --> S5["<b>5 Live progress</b><br/>timeline; stop button"]
    S5 --> S6["<b>6 Report</b><br/>verdict, findings,<br/>test log"]
    S6 --> S7["<b>7 Evidence / Export</b><br/>proof for a finding;<br/>download HTML"]

    classDef screen fill:#450C3F,stroke:#450C3F,color:#F5FBDA;
    classDef done fill:#B9D175,stroke:#450C3F,color:#450C3F;
    class S1,S2,S3,S4,S5 screen;
    class S6,S7 done;
```

| Screen | What the user does | API it calls | Who can |
| --- | --- | --- | --- |
| 1. Login | Paste an access token | any call (401 if wrong) | everyone |
| 2. Targets | See or add a system to test; it must be allowlisted | `GET/POST /targets` | add: admin |
| 3. New run | Choose target, what to test, optional budget | `POST /runs` | qa_lead, admin |
| 4. Review plan | Read the risk-ordered plan, approve or reject | `POST /runs/{id}/plan/approve` or `/reject` | qa_lead, admin |
| 5. Live progress | Watch each agent step as it happens; stop if needed | `GET /runs/{id}/events`, `POST /runs/{id}/stop` | everyone |
| 6. Report | Read the verdict first, then findings and the test log | `GET /runs/{id}/report` | everyone |
| 7. Evidence / export | Open proof for a finding; download the report | `GET /evidence/{id}`, `GET /runs/{id}/report/export?format=html` | everyone |

The report page shows the **manager layer on top** (verdict, scoreboard, what works, next
steps, glossary) and the **developer layer below** (each finding with steps, expected vs
actual, evidence, likely cause).

---

### Run the UI

```
cd frontend
npm install
npm run build        # creates frontend/dist
cd ../backend
uv run uvicorn qa_agent.main:app --port 8000
```

Open http://127.0.0.1:8000/ and paste a token from `QA_API_TOKENS`. One process serves both the API and the UI.
For the scripted demo (no AI key needed): `uv run python -m scripts.demo_server`, then open http://127.0.0.1:8001/ with token `demo-admin`.
While an analysis runs, the UI shows the agent team lighting up, tests flipping to pass/fail live, a request-speed chart, the site map found by Recon and a live activity log.

### Code scan (optional, no AI tokens)

Give a target a public GitHub repository (`repo_url`) and tick **Code** to also test the source code, next to the black-box tests or on its own.
A shallow read-only copy is cloned, scanned by plain code (never executed) and deleted. Eight fixed checks: secrets, dangerous calls (`eval`, shell, `pickle`), SQL built from strings, debug/open-CORS/TLS-off settings, weak hashes, write endpoints with no visible login check, unlocked dependencies, project hygiene. Python only for now.
Every problem has a file and line number, and secret values are masked before anything is saved. The route-protection check is a pattern guess, so its findings are always marked Suspected. Routes found in the code are also given to the planner, so the live API tests can target real paths. A code-only run uses no model for planning.
Limits: static patterns only (no business-logic bugs, no vulnerability database), public repos only, no database access.

## 5. Get it running

All commands run from `backend/`. There is no `requirements.txt` and no manual virtualenv:
`uv` reads `pyproject.toml` and manages `.venv` itself.

```bash
cd backend
cp .env.example .env                         # then edit .env (see below)
uv run uvicorn qa_agent.main:app --reload    # API at http://127.0.0.1:8000, docs at /docs
uv run pytest                                # tests
uv run ruff check . && uv run ruff format .  # lint + format
uv add <package>                             # add a dependency
```

### Test any small website in one command (light on your PC)

```bash
uv run python -m scripts.test_site https://your-small-site.example
uv run python -m scripts.test_site https://site.example --approve      # you approve the plan first
uv run python -m scripts.test_site https://site.example --no-browser   # even lighter (skips Chromium)
```

It looks at the site, plans, tests, and opens the report. About 1 to 2.5 minutes, no server to
start. **Only test sites you own or may test**; practice sites such as
`https://the-internet.herokuapp.com` exist for this. The step-by-step presentation and
low-memory tips are in [docs/Demo Guide.md](docs/Demo%20Guide.md).

How it stays light: one shared Chromium (closed after 45 s idle), images/fonts/video not
downloaded, one test at a time, at most 15 tests per run, one request per 0.4 s to the site.

### Try it without any API key

```bash
uv run python -m scripts.demo_server    # http://127.0.0.1:8001/docs  (scripted model, fake shop)
uv run python -m scripts.demo_report    # writes out/sample_report.html
```

The functional tester needs a browser, installed once: `uv run playwright install chromium`.
Without it the server still works and functional tests are reported as "not tested".

In `/docs` press **Authorize** and paste a demo token (`demo-lead`, `demo-admin`, ...).

### Run with a real model (free option: Groq)

1. Get a free key at <https://console.groq.com>.
2. In `backend/.env` set:
   ```
   QA_API_TOKENS={"a-long-random-token":{"name":"you","role":"admin"}}
   QA_GROQ_API_KEY=gsk_...
   ```
3. Start the server. `GET /health` should show `"llm_configured": true`.
4. Full run against a fake shop (no real site touched): `uv run python -m scripts.live_run`
   then open `out/live_report.html`.
5. **All four testers on a real local website** (real model, real browser; the demo site has
   planted weaknesses the security tester should find): `uv run python -m scripts.live_site`
   then open `out/live_site_report.html`. Takes about 2 minutes and uses real tokens.

**Switching models later** needs no code change: `QA_LLM_PROVIDER=auto|groq|anthropic|none`.
`auto` uses Groq if a Groq key exists, otherwise Claude if `QA_ANTHROPIC_API_KEY` is set.
The `.env` file is git-ignored; never commit keys.

### The API flow

admin creates a **target** (allowlisted) → qa_lead `POST /runs` → plan saved and run pauses →
`POST /runs/{id}/plan/approve` → watch `GET /runs/{id}/events` → read `GET /runs/{id}/report`.

Data lives in `backend/data/` (database, checkpoints, evidence, reports). A run interrupted by
a crash or restart resumes from its last checkpoint on the next start.

---

## 6. Progress and honest limits

- [x] Step 1: project scaffold
- [x] Step 2: typed data models
- [x] Step 3: safety wrapper
- [x] Step 4: LangGraph graph (planner, approval gate, API tester, parallel fan-out)
- [x] Step 5: analyst, writer/reviewer loop, HTML report
- [x] Step 6: run API and persistence (SQLite, checkpoints, crash recovery)
- [x] Step 7a: model adapters: **Groq** (verified with a live full run) and **Claude** (fake-client tests only, not yet run live)
- [x] Step 7c: the three remaining testers: **functional** (real Chromium via Playwright), **security**, **performance**. Verified with a live run on a local demo site.
- [x] Step 7b: React UI (maroon and green palette): login, new analysis, live run view with browser screenshots, report with evidence
- [x] Recon (reads the site before planning) and Code scan (static scan of a public GitHub repo)
- [x] Design documents rewritten to match the code (see below)

Known limits (none are hidden; the report shows them as "not tested" where relevant):

- All four testers work, but they are **first versions**: the browser tester has a small step
  vocabulary and cannot log in yet (secrets are never typed into pages); screenshots are shown live
  during a run but are not yet saved as report evidence; security is passive checks only (no scanner); performance is a probe, not a load test.
- The planner now sees the site first (Recon reads the home page and up to 4 links), so it
  plans real pages. Sites built entirely by JavaScript show little HTML; Recon says so and the
  planner plans fewer, broader tests. Pages behind a login are not seen (no OpenAPI import yet).
- When the planner still has to guess, it marks the test "(assumed)". A failed guess can
  **never** become a Verified finding: the feature may simply not exist. It is shown as Suspected.
- Real-world check: against the public practice site the-internet.herokuapp.com the agent found
  true problems (no security headers, unsafe cookies) in about 2 minutes. Performance numbers
  from a distant site are pessimistic because every request opens a fresh connection.
- PDF and Word export are not built (HTML export works). Re-run a finding and compare runs are Release 2.
- Storage is SQLite with no migrations yet; the design documents call for Postgres.
- Stopping a run does not cancel a model call that is already in flight.
- Free-tier models follow strict formats less reliably than Claude, so expect an occasional retry.

---

## Design documents

All live in [docs/](docs/). The Markdown files match the code as built and carry Mermaid diagrams; the PDFs are the original proposals.

| Document | What it covers |
| --- | --- |
| [High Level Design](docs/High%20Level%20Design.md) | Goals, system context, components, agent graph, end-to-end flow, deployment, gaps against the original design |
| [Low Level Design](docs/Low%20Level%20Design.md) | Module map, graph state, node specs, routing table, safety pipeline, tools, rules, RunService, API, LLM layer, tests |
| [Backend Schema](docs/Backend%20Schema.md) | ER diagram, every table and column, stored JSON shapes, differences from the Postgres design |
| [Technical Requirements](docs/Technical%20Requirements.md) | TR-01 to TR-14 with build status, non-functional targets, stack, config, risks, acceptance criteria |
| [UI/UX Brief](docs/UI%20UX%20Brief.md) | Principles, palette, screen map, user flow, report and live-run design, accessibility, UI backlog |
| [Demo Guide](docs/Demo%20Guide.md) and [Project Explainer Script](docs/Project%20Explainer%20Script.md) | How to present the project |
| Original PDFs (`docs/*.pdf`) | The first proposals, including Product Requirements |
