# High Level Design: QA Testing Agent

Status: matches the code as built (Release 1 MVP plus recon, code scan, four live testers and the React UI).
Companion documents: [Low Level Design](Low%20Level%20Design.md), [Backend Schema](Backend%20Schema.md),
[Technical Requirements](Technical%20Requirements.md), [UI/UX Brief](UI%20UX%20Brief.md).

---

## 1. Purpose and design goals

A web UI and REST API sit in front of a **LangGraph agent engine**. The engine looks at a target,
plans tests, runs them through one safety wrapper, and writes a single two-layer report.

| Goal | How the design delivers it |
| --- | --- |
| **Safe** | Agents never get raw tools. Every call passes the `SafetyWrapper` (allowlist, budget, destructive-action block). |
| **Trustworthy** | *The AI proposes, the code decides.* Code owns hosts, counts, verdict and evidence. No evidence, no "Verified". |
| **Resumable** | Graph state is checkpointed after every node. A crash resumes from the last checkpoint. |
| **Understandable** | Verdict and plain-English summary first, developer detail after. |
| **Cost controlled** | Hard token and tool-call budgets per run. The run stops when either is used up. |
| **Extensible** | A new tester is one node file, one check schema and one prompt. |

Out of scope: fixing bugs, testing production (rejected at the API edge), load testing, replacing human release sign-off.

---

## 2. System context

```mermaid
flowchart LR
    QA(["QA lead"]) -->|"start run, approve plan"| SYS
    MG(["Manager"]) -->|"read verdict"| SYS
    DEV(["Developer"]) -->|"read findings, evidence"| SYS

    subgraph SYS["QA Testing Agent"]
        direction TB
        S1["React UI + FastAPI"]
    end

    SYS -->|"prompts / structured answers"| LLM["LLM provider<br/>Groq or Claude"]
    SYS -->|"allowlisted requests only"| TGT["Target website / API<br/>(dev, staging, test)"]
    SYS -->|"shallow read-only clone"| GH["Public GitHub repository<br/>(optional, code scan)"]
```

---

## 3. Component architecture

```mermaid
flowchart TB
    UI["<b>React UI</b> (Vite build, served by FastAPI)<br/>login, home/new run, live run, report"]
    API["<b>FastAPI</b><br/>REST + server-sent events<br/>bearer-token auth, roles"]
    SVC["<b>RunService</b><br/>background worker threads,<br/>state sync, crash resume"]

    subgraph ENGINE["Agent engine (LangGraph)"]
        GR["Graph: recon, code_scan, planner,<br/>approval gate, 5 testers, collect,<br/>analyst, writer, reviewer, finalise"]
        LLM["LLM interface<br/>Groq / Claude / Fake / Unconfigured"]
        GR --> LLM
    end

    SAFE{{"<b>SafetyWrapper</b><br/>the only door out"}}

    subgraph TOOLS["Tools (never called directly)"]
        T1["http_client"]
        T2["browser (Playwright, one shared Chromium)"]
        T3["repo_scanner (git clone --depth 1, scan, delete)"]
    end

    subgraph STORE["Storage"]
        DB[("SQLite app DB<br/>targets, runs, plans, findings,<br/>reports, events, evidence index")]
        CK[("SQLite checkpoints<br/>LangGraph state")]
        OBJ[("Object store (local files)<br/>evidence + HTML reports,<br/>SHA-256 verified")]
    end

    TGT["Target system<br/>allowlisted hosts only"]
    GH["github.com<br/>public repos only"]

    UI -- "HTTP + token" --> API --> SVC --> GR
    SVC --> DB
    SVC --> CK
    GR --> SAFE
    SAFE --> T1 --> TGT
    SAFE --> T2 --> TGT
    SAFE --> T3 --> GH
    SAFE --> OBJ
    SAFE --> DB
    API --> DB
    API --> OBJ
```

### Component responsibilities

| Component | Responsibility | Talks to |
| --- | --- | --- |
| React UI | Sign in, create a run, approve a plan, watch live, read the report | FastAPI only |
| FastAPI (`api/`) | Auth, validation, role checks, REST and SSE endpoints; also serves `frontend/dist` | RunService, repositories, object store |
| RunService | Runs the graph in worker threads, syncs state to tables, pauses and resumes at approval, resumes after a crash | Graph, repositories |
| LangGraph engine (`graph/`) | Holds shared state, routes between nodes, runs testers in parallel, saves checkpoints | LLM, SafetyWrapper |
| LLM interface (`llm/`) | One interface, adapters for Groq, Claude, a scripted Fake and an Unconfigured stub | Provider APIs |
| SafetyWrapper (`tools/safety/`) | Allowlist, budget, destructive-action block, rate limit, secrets, timeout, redaction, evidence, audit log | Tools, evidence store, event sink |
| Tools (`tools/`) | HTTP client, real browser, repository scanner | Target system, github.com |
| Repositories (`db/`) | All SQL; nodes never touch the database | SQLite |
| Object store (`storage/`) | Evidence files and exported reports, each with a SHA-256 hash | Local disk |

---

## 4. The agent graph

```mermaid
flowchart TD
    START([START]) --> RC["recon<br/><i>code only</i>"]
    RC --> CS["code_scan<br/><i>code only</i>"]
    CS --> PL["planner<br/><i>AI</i>"]
    PL -->|"no plan"| END1([END: failed])
    PL -->|"budget gone"| CO
    PL -->|"approval off"| TST
    PL -->|"approval on"| AG{{"approval_gate<br/><i>human</i>"}}
    AG -->|"approved"| TST
    AG -->|"rejected / edited, round below 3"| PL
    AG -->|"3 plans rejected"| END2([END: stopped])

    subgraph TST["Selected testers run in parallel"]
        direction LR
        F["functional<br/>real browser"]
        A["api"]
        S["security"]
        P["performance"]
        C["code<br/>static scan results"]
    end

    TST --> CO["collect<br/>barrier + merge"]
    CO --> AN["analyst<br/><i>AI proposes, code decides</i>"]
    AN --> WR["writer<br/><i>AI</i>"]
    WR --> RV{"reviewer<br/>rules + AI"}
    RV -->|"issues and round below 3"| WR
    RV -->|"passed, or 3 rounds used"| FN["finalise<br/>save report"]
    FN --> END3([END: complete])

    classDef ai fill:#450C3F,stroke:#450C3F,color:#F5FBDA;
    classDef code fill:#F5FBDA,stroke:#450C3F,color:#450C3F;
    classDef human fill:#D9EFBD,stroke:#450C3F,color:#450C3F;
    class PL,WR,RV ai;
    class RC,CS,CO,AN,FN,F,A,S,P,C code;
    class AG human;
```

Notes on the diagram:

- `recon` and `code_scan` do nothing when they are not needed (a code-only run skips recon; no `repo_url` skips the scan).
- Only the testers named in `plan.selected_testers` run. Their edges all join at `collect`, which waits for every one.
- The analyst and the testers use the model only to write words or choose a check. Severity, counts, coverage and verdict are computed by code.

---

## 5. End-to-end flow of one run

```mermaid
sequenceDiagram
    actor L as QA lead
    participant UI as React UI
    participant API as FastAPI
    participant S as RunService
    participant G as LangGraph
    participant M as LLM
    participant W as SafetyWrapper
    participant X as Target

    L->>UI: choose target, scope, budget
    UI->>API: POST /runs
    API->>API: check target allowlisted, role, budgets
    API->>S: create run (queued), start in worker thread
    S->>G: stream(initial_state)
    G->>W: recon GETs (home + up to 4 links)
    W->>X: allowlisted request
    G->>M: planner writes plan from site snapshot
    M-->>G: TestPlan (schema validated)
    G-->>S: interrupt at approval_gate
    S-->>UI: status awaiting_approval
    L->>UI: Approve
    UI->>API: POST /runs/id/plan/approve
    S->>G: resume
    par every selected tester
        G->>M: turn test case into a small check
        G->>W: run the check
        W->>X: request / browser steps
        W-->>G: facts + hashed evidence id
    end
    G->>M: analyst, writer, reviewer
    G-->>S: report saved, verdict set
    UI->>API: GET /runs/id/events (SSE)
    UI->>API: GET /runs/id/report
    API-->>UI: verdict first, then findings
```

Run status lifecycle: `queued → planning → awaiting_approval → running → analysing → writing → reviewing → complete`,
with `failed` and `stopped` as other end states. The budget is checked on every tool call.

---

## 6. Deployment view (as built)

```mermaid
flowchart LR
    B["Browser"] -- "http :8000" --> P
    subgraph P["One Python process: uvicorn qa_agent.main:app"]
        direction TB
        P1["FastAPI routes + static UI"]
        P2["Worker thread pool (4)"]
        P3["Chromium (started on demand,<br/>closed after 45 s idle)"]
    end
    P --> D[("backend/data/<br/>qa_agent.db<br/>checkpoints.sqlite<br/>objects/")]
    P --> L["LLM API"]
    P --> T["Target"]
```

One process serves the API and the UI. The design documents call for Postgres, a job queue and an isolated runner; those are the
production path (see section 8) and are not built in Release 1.

---

## 7. Key design decisions

| Decision | Reason |
| --- | --- |
| Typed schemas (Pydantic) at every agent boundary | A malformed AI answer is rejected where it arrives, never travels through the graph. |
| Model chooses among fixed checks (security, code) | The model cannot invent a security result. Code evaluates observed facts. |
| Failed guesses are *Suspected*, never *Verified* | The planner may guess a page that does not exist. Only evidence-backed, non-assumed failures can be Verified. |
| `not_tested` is a first-class result | Every gap appears in the report with its reason. |
| Reducers on `test_results`, `errors`, `budget_used` | Parallel testers merge instead of overwriting each other. |
| One shared Chromium on one thread, one test at a time | Keeps the tool usable on a busy laptop. |
| Evidence is append-only and hashed | A DB trigger rejects updates; every read re-checks SHA-256. |
| Provider switch by setting only (`QA_LLM_PROVIDER`) | No code change to move between Groq and Claude. |

---

## 8. Gaps against the original design (honest list)

| Design target | Built in Release 1 |
| --- | --- |
| PostgreSQL + Postgres checkpointer | SQLite (`create_all` plus a small column patcher). Move is a connection-string change plus Alembic. |
| Job queue and background workers | In-process thread pool inside RunService. |
| Isolated runner network | Allowlist enforced in the wrapper; no container isolation. |
| S3 object store | Local-disk object store behind the same interface. |
| Secrets vault | Environment-variable provider behind the `SecretProvider` interface. |
| HTML, PDF, Word export | HTML only. PDF and Word return 501. |
| Compare runs, re-run a finding | Endpoints exist and return 501 (Release 2). |
| Users table, SSO | Static bearer tokens in `QA_API_TOKENS`. |
| Load tester, OWASP ZAP | Performance is a latency probe; security is eight passive checks. |
