"""A full run with the REAL model (from .env) against a FAKE shop. No real website is hit.

    cd backend
    uv run python -m scripts.live_run

Uses whichever provider your .env selects (Groq or Claude). Costs real tokens.
Output: progress in the terminal and out/live_report.html.
"""

import shutil
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from qa_agent.app import create_app
from qa_agent.config.settings import ApiToken, Settings
from tests.harness import fake_http_tool

TERMINAL = {"complete", "failed", "stopped"}
HEADERS = {"Authorization": "Bearer live-lead"}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    data = Path("out/live_data")
    shutil.rmtree(data, ignore_errors=True)
    settings = Settings(
        data_dir=data,
        api_tokens={
            "live-admin": ApiToken(name="ada", role="admin"),
            "live-lead": ApiToken(name="lee", role="qa_lead"),
        },
        rate_limit_interval_s=0,
    )
    tool, seen = fake_http_tool()
    app = create_app(settings, http_tool=tool)  # llm=None -> built from .env
    with TestClient(app) as client:
        health = client.get("/health").json()
        print("model configured:", health["llm_configured"], "| provider:", settings.llm_provider)
        if not health["llm_configured"]:
            print("No model key found in .env. Stopping.")
            return 1

        admin = {"Authorization": "Bearer live-admin"}
        target = client.post(
            "/targets",
            json={
                "name": "Fake shop",
                "base_url": "https://shop.test",
                "environment": "staging",
                "is_allowlisted": True,
                "auth_secret_ref": None,
            },
            headers=admin,
        ).json()["id"]

        r = client.post(
            "/runs",
            json={"target_id": target, "scope": ["api"], "approval_required": False},
            headers=HEADERS,
        )
        print("start run:", r.status_code)
        if r.status_code != 201:
            print(r.text)
            return 1
        run_id = r.json()["id"]

        started, last = time.time(), None
        while time.time() - started < 300:
            run = client.get(f"/runs/{run_id}", headers=HEADERS).json()
            if run["status"] != last:
                print(f"  [{time.time() - started:5.1f}s] status -> {run['status']}")
                last = run["status"]
            if run["status"] in TERMINAL:
                break
            time.sleep(1)
        else:
            print("Timed out after 300s")
            return 1

        events = client.get(f"/runs/{run_id}", headers=HEADERS).json()
        print("final status:", events["status"], "| budget used:", events.get("budget_used"))
        print("HTTP requests sent to the fake shop:", len(seen))

        report = client.get(f"/runs/{run_id}/report", headers=HEADERS)
        if report.status_code == 200:
            body = report.json()
            print("verdict:", body.get("verdict"))
            print("headline:", (body.get("narrative") or {}).get("headline"))
            print("findings:", len(body.get("findings", [])), "| notices:", body.get("notices"))
            print("unresolved issues:", body.get("unresolved_issues"))
        html = client.get(f"/runs/{run_id}/report/export?format=html", headers=HEADERS)
        if html.status_code == 200:
            out = Path("out/live_report.html")
            out.parent.mkdir(exist_ok=True)
            out.write_bytes(html.content)
            print("saved", out)
        return 0 if events["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
