# UI/UX Brief: QA Testing Agent

Updated to match the **built React UI** (`frontend/src`). It keeps the principles and palette of the original brief
([PDF](UI%20UX%20Brief%20-%20QA%20Testing%20Agent.pdf)) and marks what is built and what is still planned.

Legend: ✅ built · 🟡 partly built · ⏳ planned

## 1. Design principles

1. **Plain first.** Every screen leads with the answer in plain language; technical detail is one click away.
2. **Severity at a glance.** A reader sees what is serious within five seconds, without relying on colour alone.
3. **Evidence on show.** Every claim links to its proof.
4. **Honest about gaps.** What was not tested is as visible as what failed.
5. **Calm and clear.** Generous spacing, few colours, nothing decorative that carries no meaning.

## 2. Brand palette

| Name | Hex | Role | CSS variable |
| --- | --- | --- | --- |
| Maroon | `#450C3F` | Primary: headings, main buttons, links, text on light backgrounds | `--maroon` |
| Sage | `#B9D175` | Accent: highlights, selected states, positive status. **Fill only**, never text | `--sage` |
| Mint | `#D9EFBD` | Surface: plain-language blocks, selected cards | `--mint` |
| Cream | `#F5FBDA` | Background: page, report paper | `--cream` |

Rules: page is Cream; text and primary actions Maroon; Sage only as a fill with Maroon text on top (Sage on Cream is about 1.6:1).
Target share of colour: about 60% Cream, 25% Mint, 10% Maroon, 5% Sage.

**Status colours** (outside the brand palette; always paired with a word and an icon):

| Meaning | Colour |
| --- | --- |
| Critical, Not ready | Red `#B42318` (UI uses `--bad #B3261E`) |
| High | Orange `#C2570C` |
| Medium, Almost ready | Amber `#B7791F` (UI `--warn #8A5A0A` for text) |
| Low | Maroon outline on Mint |
| Passed, Ready | Sage fill, Maroon text (UI `--good #3C8D40` for ticks) |

Typography: Inter, then Segoe UI, then system sans-serif; 16px body, line height 1.5; monospace only for code, logs and evidence. Corners 16px on cards (the original brief said 8px; the built UI uses a softer 16px).

## 3. Screen map

```mermaid
flowchart LR
    L["<b>Login</b><br/>paste access token"] --> H["<b>Home</b><br/>new analysis + recent analyses"]
    H --> R["<b>Run (live)</b><br/>#/run/id"]
    R -->|"awaiting approval"| AP["Approve / reject plan<br/>(inside Run)"]
    AP --> R
    R -->|"complete: opens automatically"| RP["<b>Report</b><br/>#/report/id"]
    H -->|"click a past run"| RP
    H -->|"unfinished run"| R
    RP --> EV["Evidence drawer<br/>(per finding)"]
    RP --> EX["Export HTML"]
    RP --> H

    classDef built fill:#450C3F,stroke:#450C3F,color:#F5FBDA;
    class L,H,R,AP,RP,EV,EX built;
```

Routing is a tiny hash router in `App.jsx`: `#/` (Home), `#/run/<id>`, `#/report/<id>`. A 401 from any call signs the user out.

| Screen | Purpose | Main elements | Main user | State |
| --- | --- | --- | --- | --- |
| Login | Enter an access token | Token field, health pill (AI connected or not) | Everyone | ✅ |
| Home | Start an analysis; reopen past ones | Target picker or new URL, "I own this site" check, repo URL, scope tiles (Browser, API, Security, Speed, Code), approval toggle, Recent analyses list with verdict and age | QA lead | ✅ |
| Run (live) | Watch and control a run | Header with status, elapsed time and gauges (tokens, tool calls); animated agent pipeline; approve/reject card; test board; site map; request-speed chart; activity log; live browser view; Stop button | QA lead | ✅ |
| Report | Read the result | Verdict banner with Export button, severity bars, working well, then tabs: Findings, Next steps, All tests, Coverage, Glossary; evidence opens in a drawer | Manager, developer | ✅ |
| Finding detail | Reproduce and fix | Inline in Report: What goes wrong, Why it matters, How to see it, For developers, Evidence | Developer | ✅ (inline, not a separate page) |
| Runs list with search and filters | Find past runs | Search, status chips, compare button | QA lead | 🟡 recent list only |
| Compare runs | See change over time | Two runs side by side | QA lead | ⏳ Release 2 |
| Settings | Allowed environments, budgets, branding | | Admin | ⏳ (targets are managed through the API and Home) |

## 4. Main user flow

```mermaid
flowchart TD
    A["Open Home"] --> B["Choose a site (or paste a new URL and tick 'I own this site')"]
    B --> C{"Add a GitHub repo?"}
    C -- "yes" --> C1["Code tile unlocks"]
    C -- "no" --> D
    C1 --> D["Pick what to test<br/>(Browser, API, Security, Speed, Code)"]
    D --> E["Approval on?"]
    E -- "yes (default)" --> F["Start analysis"]
    E -- "no" --> F
    F --> G["Run page: agents light up one by one<br/>(Recon, Code scan, Planner)"]
    G --> H{"Plan ready"}
    H -- "approval on" --> I["Read the risk-ordered plan:<br/>Approve, or Reject with feedback"]
    I -- "reject" --> G
    I -- "approve" --> J
    H -- "approval off" --> J["Testers run: tests flip to pass or fail live,<br/>speed chart fills, live browser shows the page"]
    J --> K["Analyst, Writer, Reviewer"]
    K --> L["Report opens automatically"]
    L --> M["Read verdict first, then findings"]
    M --> N["Open evidence / Export HTML"]
```

## 5. Report design

The first screen must give the verdict, the size of the problem and the next action without scrolling.

| Element | Design | State |
| --- | --- | --- |
| Verdict banner | Full width, icon plus one sentence. Words **Ready to ship**, **Almost ready** or **Not ready** always shown (colour is never the only signal) | ✅ |
| Scoreboard | Counters for Critical, High, Medium, Low; tests run, passed, failed, not run | ✅ |
| Notices | Honest banners such as "run stopped at budget" or unresolved review issues | ✅ |
| Next steps | Groups *Fix now*, *Fix before release*, *Fix later* with effort tag (small, medium, large) | ✅ |
| Coverage | Area table with Tested, Partly, Not tested chips and a reason for each gap | ✅ |
| Finding card | Plain title, severity chip, **Verified** or **Suspected** chip, Mint "in plain words" block | ✅ |
| Developer panel | Steps to reproduce, expected vs actual, likely cause, suggested fix, how to verify | ✅ |
| Evidence | Opens stored evidence for a finding (hash-verified by the API) | ✅ |
| Test log | Every test with type, status and detail | ✅ |
| Glossary | Technical terms in plain words | ✅ |
| Export | Download HTML. PDF and Word buttons planned | 🟡 |
| Print stylesheet | Black on white, severity words kept | ⏳ |

Report text uses a short line length, short sentences and active voice. A technical term is explained in brackets the first time it appears (the reviewer rejects unexplained jargon).

## 6. Live run view

The run page is the most active screen. It is a thin layer over `GET /runs/{id}`, `GET /runs/{id}/events` (server-sent events) and `GET /runs/{id}/frames`.

```mermaid
flowchart TB
    subgraph HEAD["Header"]
        H1["Site name + status chip + elapsed"]
        H2["Gauges: tokens used / budget, tool calls used / budget"]
        H3["Stop button"]
    end
    subgraph PIPE["Pipeline strip"]
        P1["Recon"] --> P2["Code scan"] --> P3["Planner"] --> P4["Approval"] --> P5["Testers"] --> P6["Analyst"] --> P7["Writer"] --> P8["Reviewer"]
    end
    subgraph MAIN["Main area"]
        M1["Test board<br/>one row per test: waiting, testing, passed, failed, flaky, not tested"]
        M2["Insights pane<br/>request-speed chart, slowest page, site map from Recon,<br/>code map, notes"]
        M3["Live browser<br/>latest Chromium screenshot with the clicked element highlighted"]
        M4["Activity log<br/>one line per agent event"]
    end
    HEAD --> PIPE --> MAIN
```

Agent node states: **waiting, working, done, error** (icon plus text). When the plan is waiting, an **Approve** card appears with Approve and Reject (reject opens a feedback box). Users whose role cannot read events (developer, viewer) see status updates only, with a notice.

## 7. Components and states

| Component | States | State |
| --- | --- | --- |
| Primary / ghost button | default, hover, focus, disabled, busy | ✅ |
| Severity badge | critical, high, medium, low (word + colour) | ✅ |
| Confidence badge | Verified, Suspected | ✅ |
| Test status | Waiting, Testing, Passed, Failed, Flaky, Not tested (glyph + word) | ✅ |
| Run status | queued, planning, awaiting approval, running, analysing, writing, reviewing, complete, failed, stopped | ✅ |
| Agent pipeline node | waiting, working (animated ring), done (tick), error (!) | ✅ |
| Gauge | used / total with percentage | ✅ |
| Form fields | empty, filled, focus, error message | ✅ (repo URL validated; Code tile explains when no repo is set) |
| Empty states | no runs yet; no findings shown as a positive result ("No problems were found in what was tested") | ✅ |
| Error states | failed run shows the error; one tester failing shows a gap, not a crash | ✅ |

## 8. Accessibility and responsive behaviour

Target: WCAG 2.2 AA.

| Rule | State |
| --- | --- |
| Text contrast at least 4.5:1, interface 3:1 (Maroon on Cream about 14:1) | ✅ by palette |
| Colour never the only signal (word + icon on severity, status, verdict) | ✅ |
| Reduced-motion respected (`prefers-reduced-motion` disables animation) | ✅ |
| Decorative SVGs hidden from screen readers (`aria-hidden`) | ✅ logo; 🟡 elsewhere |
| Every action works by keyboard with a visible focus ring | 🟡 to audit |
| Heading order and landmarks for screen readers | 🟡 to audit |
| Text description for screenshots and evidence images | ⏳ (screenshots are live only) |

| Width | Layout (as built) |
| --- | --- |
| 1000px and wider (and 620px tall) | Run page fits the window; multi-column panes |
| up to 900px | Report and run columns collapse to one column |
| up to 800px | Two-column form areas collapse to one |
| phone | Single column; the report is readable on a phone for managers |

## 9. Tone of voice

- Short sentences, active voice.
- Say what happened and why it matters, then how to fix it.
- Explain a technical term in brackets the first time.
- Never blame a person or team; describe the behaviour of the system.
- Say "not tested" instead of hiding a gap.

## 10. Backlog for the UI

1. Runs list with search, filters and status chips.
2. Compare two runs (fixed, new, unchanged).
3. PDF and Word export buttons, print stylesheet.
4. Settings screen (environments, budgets, branding).
5. Save screenshots as evidence and show them with a text description.
6. Keyboard and screen-reader audit.
