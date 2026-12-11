# Backend Schema: QA Testing Agent

Source of truth: [backend/qa_agent/db/tables.py](../backend/qa_agent/db/tables.py).
This file describes the **tables as built** (SQLite via SQLAlchemy 2.0) and lists what the original
PostgreSQL design still has that Release 1 does not.

## 1. Design decisions

- **UUID strings** (`varchar(36)`) as primary keys, portable between SQLite and PostgreSQL. `agent_events` uses an integer sequence so events have a cheap, ordered cursor (`?after=<id>`).
- **Enums stored as text with a CHECK constraint**: the database rejects any value outside the vocabulary.
- **JSON columns only for flexible agent output** (scope, plan content, finding content). Anything filtered or sorted on is a real column.
- **Evidence is append-only.** A trigger (`evidence_no_update`, `agent_events_no_update`) aborts any UPDATE. Evidence files live in the object store; the row keeps the URI and a SHA-256.
- **Reports are versioned.** A rewrite adds a row; it never edits one.
- **LangGraph checkpoints** live in a separate file, `data/checkpoints.sqlite`, managed by the library.
- **Production is not a valid environment**: the `environment` enum is `dev | staging | test`.

## 2. Entity relationship diagram

```mermaid
erDiagram
    TARGETS ||--o{ RUNS : "is tested by"
    RUNS ||--o{ TEST_PLANS : "has versions"
    RUNS ||--o{ EVIDENCE : "collects"
    RUNS ||--o{ FINDINGS : "produces"
    RUNS ||--o{ REPORTS : "has versions"
    RUNS ||--o{ AGENT_EVENTS : "traces"
    FINDINGS }o--o{ EVIDENCE : "cites via evidence_ids JSON"

    TARGETS {
        string id PK
        text name
        text base_url
        enum environment "dev|staging|test"
        bool is_allowlisted
        bool allow_destructive
        text auth_secret_ref "vault NAME only"
        text notes
        text repo_url "public GitHub repo"
        datetime created_at
    }
    RUNS {
        string id PK
        string target_id FK
        text requested_by
        enum status
        json scope
        bool approval_required
        int token_budget
        int tokens_used
        int tool_call_budget
        int tool_calls_used
        enum verdict "null until final"
        text thread_id UK "LangGraph thread"
        text idempotency_key UK
        text error
        datetime created_at
        datetime started_at
        datetime finished_at
    }
    TEST_PLANS {
        string id PK
        string run_id FK
        int version "unique with run_id"
        text risk_summary
        json content "TestPlan incl. test cases"
        string status "draft|approved|rejected"
        text decided_by
        datetime decided_at
        text feedback
        datetime created_at
    }
    EVIDENCE {
        string id PK
        string run_id FK
        enum kind
        text summary
        text storage_uri
        string sha256
        bool redacted
        datetime created_at
    }
    FINDINGS {
        string id PK
        string run_id FK
        string public_key "QA-007, unique per run"
        string severity
        int priority
        string confidence
        text title
        text area
        json evidence_ids
        json content "full Finding"
        datetime created_at
    }
    REPORTS {
        string id PK
        string run_id FK
        int version "unique with run_id"
        enum verdict
        text summary_text
        json content "full Report"
        text html_uri
        text created_by
        datetime created_at
    }
    AGENT_EVENTS {
        int id PK "autoincrement"
        string run_id FK
        string agent
        string event_type
        string tool_name
        json input "redacted"
        json output
        int latency_ms
        text error
        datetime created_at
    }
```

## 3. Table definitions

### targets

| Column | Type | Notes |
| --- | --- | --- |
| id | varchar(36) | PK |
| name | text | not null |
| base_url | text | not null |
| environment | text (enum) | `dev`, `staging`, `test` |
| is_allowlisted | boolean | default false. Tools refuse any target where this is false. |
| allow_destructive | boolean | default false. Unlocks DELETE and destructive clicks. |
| auth_secret_ref | text | a vault **name**, never the secret |
| notes | text | optional |
| repo_url | text | optional public GitHub repo for the code scan (added by `add_missing_columns`) |
| created_at | timestamptz | |

### runs

| Column | Type | Notes |
| --- | --- | --- |
| id | varchar(36) | PK |
| target_id | varchar(36) | FK targets, not null |
| requested_by | text | token holder's name |
| status | text (enum) | `queued, planning, awaiting_approval, running, analysing, writing, reviewing, complete, failed, stopped` |
| scope | json | list of test types: `functional, api, security, performance, code` |
| approval_required | boolean | default true |
| token_budget / tokens_used | integer | hard stop when reached |
| tool_call_budget / tool_calls_used | integer | hard stop when reached |
| verdict | text (enum) | `ready, ready_with_conditions, not_ready`; null until final |
| thread_id | text | unique; the LangGraph thread used to resume |
| idempotency_key | text | unique; same key returns the original run |
| error | text | failure message |
| created_at, started_at, finished_at | timestamptz | |

Indexes: `ix_runs_target_created (target_id, created_at desc)`, `ix_runs_status (status)`.

### test_plans

| Column | Type | Notes |
| --- | --- | --- |
| id | varchar(36) | PK |
| run_id | varchar(36) | FK runs |
| version | integer | unique with run_id (a rejected plan makes version + 1) |
| risk_summary | text | plain-language reasoning |
| content | json | the whole `TestPlan`: test cases and `selected_testers` |
| status | varchar(16) | `draft`, then `approved` or `rejected` (an edit request is stored as `rejected` with feedback) |
| decided_by, decided_at, feedback | text, timestamptz, text | filled on approve or reject |

> Test cases are stored inside `content`, not as rows (see section 5).

### evidence (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| id | varchar(36) | PK |
| run_id | varchar(36) | FK runs; index `ix_evidence_run` |
| kind | text (enum) | `request, response, log, screenshot, metric, code_excerpt` |
| summary | text | what this proves, already redacted |
| storage_uri | text | object store key |
| sha256 | varchar(64) | re-checked on every read; mismatch gives HTTP 500 |
| redacted | boolean | default true |

### findings

| Column | Type | Notes |
| --- | --- | --- |
| id | varchar(36) | PK |
| run_id | varchar(36) | FK runs |
| public_key | varchar(16) | `QA-007`; unique with run_id |
| severity | varchar(16) | `critical, high, medium, low` |
| priority | integer | 1 is highest |
| confidence | varchar(16) | `verified` or `suspected` |
| title, area | text | |
| evidence_ids | json | list of evidence ids (replaces a `finding_id` on evidence, which would need an UPDATE) |
| content | json | the full `Finding` (plain explanation, steps, expected/actual, developer notes) |

Index: `ix_findings_order (run_id, severity, priority)`. Rule enforced in code: a Verified finding needs at least one evidence id.

### reports

| Column | Type | Notes |
| --- | --- | --- |
| id | varchar(36) | PK |
| run_id | varchar(36) | FK runs |
| version | integer | unique with run_id |
| verdict | text (enum) | |
| summary_text | text | the plain-English first page |
| content | json | the full `Report` object |
| html_uri | text | object store key of the exported HTML |
| created_by | text | default `agent` |

### agent_events (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| id | integer | PK, autoincrement; used as the SSE cursor |
| run_id | varchar(36) | FK runs; index `ix_events_run_created (run_id, created_at)` |
| agent | varchar(32) | `recon`, `planner`, `api`, `security`, ... |
| event_type | varchar(32) | `tool_call`, `error`, `test_result`, `node_start`, `node_end`, `site_map`, `code_map` |
| tool_name | varchar(64) | |
| input, output | json | redacted before storage |
| latency_ms, error | integer, text | |

## 4. Stored JSON shapes

```mermaid
classDiagram
    class TestPlan {
        risk_summary: str
        selected_testers: list~TestType~
    }
    class TestCase {
        id: TC-001
        test_type
        area
        title
        steps: list~str~
        expected_result
        risk_level: Severity
        status: TestStatus
    }
    class Finding {
        public_key: QA-007
        title
        plain_explanation
        business_impact
        severity
        priority
        confidence
        area
        reproduction_steps
        expected_result
        actual_result
        evidence_ids
        test_ids
    }
    class DeveloperNotes {
        likely_cause
        suggested_fix
        how_to_verify
    }
    class Report {
        verdict
        summary
        scoreboard
        notices
        next_steps
        coverage
        working_well
        recommendations
        glossary
        test_log
        unresolved_issues
    }
    TestPlan "1" *-- "1..*" TestCase
    Finding "1" *-- "1" DeveloperNotes
    Report "1" *-- "0..*" Finding
```

Key validators (all in `models/`):

- `TestPlan`: every case's `test_type` must be in `selected_testers`.
- `TestResult`: `not_tested` needs `not_tested_reason`; `passed/failed/flaky` need an evidence id.
- `Finding`: `verified` needs `evidence_ids`.
- `TestRequest`: `environment` cannot be `production`; `repo_url` must match `https://github.com/<owner>/<repo>`.

## 5. Differences from the original PostgreSQL design

| Original design | Release 1 | Why |
| --- | --- | --- |
| 12 tables | 7 tables (`targets, runs, test_plans, evidence, findings, reports, agent_events`) | Enough to run, resume and read back a run. |
| `users` table, `requested_by` as FK | `requested_by` is the token's name (text) | Auth is static bearer tokens for now. |
| `test_cases` table | Cases live in `test_plans.content` | Rows are needed only once compare-runs is built. |
| `finding_tests` link table | `findings.content.test_ids` | Same reason. |
| `evidence.finding_id` | `findings.evidence_ids` | Evidence is append-only; linking later would be an UPDATE. |
| `metrics` table | Timings are stored as `metric` evidence | Not queried yet. |
| `report_reviews` table | Review result lives in graph state; open issues are copied to `report.unresolved_issues` | |
| Native PG enums, `jsonb`, `uuid` | Text with CHECK, `JSON`, `varchar(36)` | SQLite portability. |
| Alembic migrations | `create_all` + `add_missing_columns` | A stop-gap before production. |

## 6. Data lifecycle

```mermaid
flowchart LR
    A["POST /runs"] --> B["runs row (queued)"]
    B --> C["planner saves test_plans v1 (draft)"]
    C --> D{"decision"}
    D -- reject --> C2["test_plans v+1 (draft)"]
    D -- approve --> E["testers: evidence rows<br/>+ agent_events"]
    E --> F["analyst: findings rows<br/>(replaced as a set per run)"]
    F --> G["writer / reviewer rounds<br/>(state only)"]
    G --> H["finalise: reports v1<br/>+ HTML in object store<br/>+ runs.verdict"]
```
