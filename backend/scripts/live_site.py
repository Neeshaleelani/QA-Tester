"""ALL FOUR testers on a real (local) website, with the real model and a real browser.

    cd backend
    uv run python -m scripts.live_site

A tiny demo site starts on 127.0.0.1 with deliberate weaknesses (no security headers, a
version-leaking Server header, an unsafe cookie, an exposed .env, a slow page, a page with a
JavaScript error). The agent plans, tests and reports; the weaknesses should show up as
findings. Nothing outside your own computer is touched. Costs real model tokens.
"""

import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from qa_agent.app import create_app
from qa_agent.config.settings import ApiToken, Settings
from qa_agent.tools.browser import browser_available, make_browser_tool

HOME = """<html><head><title>Demo Shop</title></head><body>
<h1>Demo Shop</h1><p>Shoes, boots and sandals.</p>
<a href="/about">About us</a><br>
<label for="q">Search</label><input id="q" name="q" placeholder="Search products">
<button onclick="document.getElementById('r').textContent='Results for '+document.getElementById('q').value">Go</button>
<p id="r"></p></body></html>"""
PAGES = {
    "/": HOME,
    "/about": "<html><head><title>About us</title></head><body><h1>About our shop</h1></body></html>",
    "/promo": "<html><head><title>Promo</title></head><body>Sale!<script>nope.missing()</script></body></html>",
    "/api/items": '[{"id":1,"name":"Shoe"},{"id":2,"name":"Boot"}]',
    "/.env": "APP_KEY=base64:abc123\nDB_PASSWORD=hunter2\n",
}


class Shop(BaseHTTPRequestHandler):
    server_version = "DemoShop/1.4.2"  # leaks a version on purpose

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/slow":
            time.sleep(0.6)
            body = '{"ok":true}'
        else:
            body = PAGES.get(path)
        self.send_response(200 if body else 404)
        self.send_header(
            "Content-Type", "application/json" if path.startswith("/api") else "text/html"
        )
        if path == "/":
            self.send_header("Set-Cookie", "session=abc123; Path=/")  # no HttpOnly/SameSite
        self.end_headers()
        self.wfile.write((body or "not found").encode())

    def log_message(self, *args):
        pass


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if not browser_available():
        print("Chromium is missing. Run: uv run playwright install chromium")
        return 1
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"

    data = Path("out/live_site_data")
    shutil.rmtree(data, ignore_errors=True)
    settings = Settings(
        data_dir=data,
        api_tokens={
            "t-admin": ApiToken(name="ada", role="admin"),
            "t-lead": ApiToken(name="lee", role="qa_lead"),
        },
        rate_limit_interval_s=0.05,
    )
    app = create_app(settings, browser_tool=make_browser_tool())
    admin, lead = {"Authorization": "Bearer t-admin"}, {"Authorization": "Bearer t-lead"}
    with TestClient(app) as client:
        if not client.get("/health").json()["llm_configured"]:
            print("No model key in .env. Stopping.")
            return 1
        target = client.post(
            "/targets",
            json={"name": "Local demo shop", "base_url": url, "environment": "staging",
                  "is_allowlisted": True},
            headers=admin,
        ).json()["id"]  # fmt: skip
        r = client.post(
            "/runs",
            json={"target_id": target, "approval_required": False,
                  "scope": ["functional", "api", "security", "performance"]},
            headers=lead,
        )  # fmt: skip
        print("target:", url, "| start run:", r.status_code)
        run_id = r.json()["id"]

        started, last = time.time(), None
        while time.time() - started < 600:
            run = client.get(f"/runs/{run_id}", headers=lead).json()
            if run["status"] != last:
                print(f"  [{time.time() - started:5.1f}s] {run['status']}")
                last = run["status"]
            if run["status"] in ("complete", "failed", "stopped"):
                break
            time.sleep(1)

        report = client.get(f"/runs/{run_id}/report", headers=lead).json()["report"]
        print(f"\nVERDICT: {report['verdict']} | scoreboard: {report['scoreboard']}")
        print(f"notices: {report['notices']} | unresolved: {report['unresolved_issues']}\n")
        for row in report["test_log"]:
            detail = row["actual_result"] or row["not_tested_reason"] or ""
            print(
                f"[{row['status'].upper():10}] {row['test_type']:11} {row['test_id']} {row['title']}"
            )
            print(f"             {detail[:230]}")
        print("\nFINDINGS:")
        for f in report["findings"]:
            print(f"  {f['public_key']} [{f['severity']}/{f['confidence']}] {f['title']}")
        print("\nSUMMARY:", report["summary"])
        html = client.get(f"/runs/{run_id}/report/export?format=html", headers=lead)
        Path("out/live_site_report.html").write_bytes(html.content)
        print("\nsaved out/live_site_report.html")
        return 0 if run["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
