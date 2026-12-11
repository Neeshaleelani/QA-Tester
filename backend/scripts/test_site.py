"""Test a real website with the whole agent, in one command. Light on resources.

    cd backend
    uv run python -m scripts.test_site https://your-small-site.example
    uv run python -m scripts.test_site http://127.0.0.1:5000 --approve     # you approve the plan
    uv run python -m scripts.test_site https://site.example --no-browser   # even lighter

Only test a site you own or are allowed to test (practice sites such as
https://www.saucedemo.com or https://the-internet.herokuapp.com exist for exactly this).
The URL you give here is the allowlist: the agent will touch no other host.
Needs a model key in backend/.env (QA_GROQ_API_KEY). Costs real model tokens.
"""

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from qa_agent.app import create_app
from qa_agent.config.settings import ApiToken, Settings
from qa_agent.tools.browser import browser_available, make_browser_tool

TYPES = ["functional", "api", "security", "performance"]
ICON = {"passed": "PASS", "failed": "FAIL", "flaky": "FLAKY", "not_tested": "SKIP"}
STAGES = {
    "queued": "starting",
    "planning": "looking at the site and writing a test plan",
    "awaiting_approval": "waiting for your approval",
    "running": "running the tests",
    "analysing": "analysing what failed",
    "writing": "writing the report",
    "reviewing": "checking the report",
    "complete": "done",
}


def say(text: str = "") -> None:
    print(text, flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Test a website with the QA agent")
    ap.add_argument("url", help="site to test, e.g. https://example.com")
    ap.add_argument("--scope", nargs="+", choices=TYPES, default=TYPES)
    ap.add_argument("--approve", action="store_true", help="show the plan and ask before testing")
    ap.add_argument("--no-browser", action="store_true", help="skip the browser (saves memory)")
    ap.add_argument("--yes", action="store_true", help="do not ask for the ownership confirmation")
    ap.add_argument("--no-open", action="store_true", help="do not open the report afterwards")
    ap.add_argument("--budget-tokens", type=int, default=120_000)
    ap.add_argument("--budget-calls", type=int, default=120)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    parts = urlsplit(args.url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        say("Please give a full address such as https://example.com")
        return 2
    scope = list(dict.fromkeys(args.scope))
    use_browser = "functional" in scope and not args.no_browser
    if use_browser and not browser_available():
        say("Chromium is not installed, so browser tests are skipped.")
        say("(Install it once with: uv run playwright install chromium)\n")
        use_browser = False

    say(
        f"Site: {args.url}\nTests: {', '.join(scope)}  |  browser: {'on' if use_browser else 'off'}"
    )
    if not args.yes:
        say("\nThe agent will send ordinary read-only requests to THIS site only.")
        if input("Do you own this site or have permission to test it? (yes/no) ").strip() != "yes":
            say("Stopped. Nothing was sent.")
            return 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    data = Path("out/sites") / f"{parts.hostname}-{stamp}"
    settings = Settings(
        data_dir=data,
        api_tokens={"t-admin": ApiToken(name="you", role="admin"),
                    "t-lead": ApiToken(name="you", role="qa_lead")},
        rate_limit_interval_s=0.4,  # polite: at most ~2 requests per second to the site
        worker_threads=1,
    )  # fmt: skip
    app = create_app(settings, browser_tool=make_browser_tool() if use_browser else None)
    admin, lead = {"Authorization": "Bearer t-admin"}, {"Authorization": "Bearer t-lead"}

    with TestClient(app) as client:
        if not client.get("/health").json()["llm_configured"]:
            say("No model key found. Put QA_GROQ_API_KEY=... in backend/.env and try again.")
            return 1
        base = f"{parts.scheme}://{parts.netloc}"
        target = client.post(
            "/targets",
            json={"name": parts.hostname, "base_url": base, "environment": "staging",
                  "is_allowlisted": True},
            headers=admin,
        ).json()["id"]  # fmt: skip
        r = client.post(
            "/runs",
            json={"target_id": target, "scope": scope, "approval_required": args.approve,
                  "budgets": {"token_budget": args.budget_tokens,
                              "tool_call_budget": args.budget_calls}},
            headers=lead,
        )  # fmt: skip
        if r.status_code != 201:
            say(f"Could not start: {r.status_code} {r.text}")
            return 1
        run_id = r.json()["id"]

        started, last = time.time(), None
        while time.time() - started < 900:
            run = client.get(f"/runs/{run_id}", headers=lead).json()
            status = run["status"]
            if status != last:
                say(f"[{time.time() - started:5.0f}s] {STAGES.get(status, status)}")
                last = status
            if status == "awaiting_approval" and run.get("plan"):
                plan = run["plan"]["content"]
                say(f"\nPlan ({len(plan['test_cases'])} tests): {plan['risk_summary']}")
                for tc in plan["test_cases"]:
                    say(f"  {tc['id']} [{tc['risk_level']:8}] {tc['test_type']:11} {tc['title']}")
                if input("\nApprove this plan? (yes/no) ").strip() == "yes":
                    client.post(f"/runs/{run_id}/plan/approve", headers=lead)
                else:
                    client.post(f"/runs/{run_id}/stop", headers=lead)
                    say("Stopped by you.")
                    return 1
            if status in ("complete", "failed", "stopped"):
                break
            time.sleep(1)

        if run["status"] != "complete":
            say(f"\nRun ended as '{run['status']}'. Check the data in {data}")
            return 1
        report = client.get(f"/runs/{run_id}/report", headers=lead).json()["report"]
        board = report["scoreboard"]
        say(f"\n=== VERDICT: {report['verdict'].replace('_', ' ').upper()} ===")
        say(report["summary"])
        say(f"\nTests: {board['passed']} passed, {board['failed']} failed, "
            f"{board['flaky']} flaky, {board['not_run']} not run "
            f"| findings: critical {board['critical']}, high {board['high']}, "
            f"medium {board['medium']}, low {board['low']}")  # fmt: skip
        for row in report["test_log"]:
            say(f"  [{ICON[row['status']]:5}] {row['test_type']:11} {row['title'][:70]}")
        say()
        for f in report["findings"]:
            say(f"  {f['public_key']} [{f['severity']}, {f['confidence']}] {f['title']}")
        for notice in report["notices"]:
            say(f"  note: {notice}")

        out = Path("out") / f"{parts.hostname}-{stamp}-report.html"
        html = client.get(f"/runs/{run_id}/report/export?format=html", headers=lead)
        out.write_bytes(html.content)
        say(f"\nFull report: {out.resolve()}")
        if not args.no_open and hasattr(os, "startfile"):
            os.startfile(out.resolve())  # opens in your browser (Windows)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
