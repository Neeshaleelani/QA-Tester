"""The functional tester with a REAL Chromium against a tiny local website.

Skipped automatically when Chromium is not installed (uv run playwright install chromium).
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from qa_agent.models.enums import TestStatus
from qa_agent.tools.browser import browser_available, encode_payload, make_browser_tool
from qa_agent.tools.safety import ToolRequest
from tests.harness import case

pytestmark = pytest.mark.skipif(not browser_available(), reason="Chromium is not installed")

HOME = """<html><head><title>Demo Shop</title></head><body>
<h1>Demo Shop</h1><a href="/about">About</a>
<label for="e">Email</label><input id="e" name="e">
<button onclick="document.getElementById('out').textContent='Thanks, '+document.getElementById('e').value">Subscribe</button>
<p id="out"></p>
<img src="http://tracker.example.invalid/pixel.png">
</body></html>"""
ABOUT = "<html><head><title>About us</title></head><body><h1>We sell shoes</h1></body></html>"
BROKEN = "<html><head><title>Broken</title></head><body>hi<script>throw new Error('boom')</script></body></html>"
PIC = '<html><title>Pic</title><body><img src="/photo.png"></body></html>'
PAGES = {"/": HOME, "/about": ABOUT, "/broken": BROKEN, "/pic": PIC}
hits: list[str] = []  # image requests the server received


class Shop(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/photo.png":
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(b"\x89PNG\r\n\x1a\n")
            return
        body = PAGES.get(self.path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((body or "not found").encode())

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def shop_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def run(make_harness, shop_url, path, steps):
    h = make_harness(
        browser_tool=make_browser_tool(),
        timeout_s=20,
        plan_handler=lambda u: {
            "risk_summary": "x",
            "test_cases": [case("TC-F1", "functional", "high", "Scenario")],
            "selected_testers": ["functional"],
        },
        functional_handler=lambda u: {"path": path, "steps": steps},
    )
    _, _, result = h.start(scope=("functional",), target=shop_url, host="127.0.0.1")
    (r,) = [x for x in result["test_results"] if x.test_id == "TC-F1"]
    return h, r


def test_a_real_user_journey_passes(make_harness, shop_url):
    steps = [
        {"action": "expect_title_contains", "value": "Demo Shop"},
        {"action": "fill", "target": "Email", "value": "ana@example.org"},
        {"action": "click", "target": "Subscribe"},
        {"action": "expect_text", "value": "Thanks, ana"},
        {"action": "click", "target": "About"},
        {"action": "expect_url_contains", "value": "/about"},
        {"action": "expect_text", "value": "We sell shoes"},
    ]
    h, r = run(make_harness, shop_url, "/", steps)
    assert r.status == TestStatus.PASSED, r.actual_result
    assert "steps passed 7/7" in r.actual_result
    assert r.evidence_ids


def test_third_party_requests_are_blocked_and_reported(make_harness, shop_url):
    _, r = run(make_harness, shop_url, "/", [{"action": "expect_text", "value": "Demo Shop"}])
    assert r.status == TestStatus.PASSED
    assert "tracker.example.invalid" in r.actual_result  # the page tried; the browser refused


def test_a_missing_button_fails_and_names_the_step(make_harness, shop_url):
    _, r = run(make_harness, shop_url, "/", [{"action": "click", "target": "Unicorn mode"}])
    assert r.status == TestStatus.FAILED
    assert "click 'Unicorn mode'" in r.actual_result


def test_a_page_with_a_javascript_error_fails(make_harness, shop_url):
    _, r = run(make_harness, shop_url, "/broken", [{"action": "expect_text", "value": "hi"}])
    assert r.status == TestStatus.FAILED
    assert "JavaScript error" in r.actual_result and "boom" in r.actual_result


def test_a_missing_page_fails_on_the_status(make_harness, shop_url):
    _, r = run(make_harness, shop_url, "/nope", [])
    assert r.status == TestStatus.FAILED and "HTTP 404" in r.actual_result


def test_an_unreachable_site_is_a_gap_not_a_failure(make_harness):
    h = make_harness(
        browser_tool=make_browser_tool(),
        timeout_s=20,
        plan_handler=lambda u: {
            "risk_summary": "x",
            "test_cases": [case("TC-F1", "functional", "high", "Scenario")],
            "selected_testers": ["functional"],
        },
    )
    _, _, result = h.start(scope=("functional",), target="http://127.0.0.1:9", host="127.0.0.1")
    (r,) = result["test_results"]
    assert r.status == TestStatus.NOT_TESTED and "unreachable" in r.not_tested_reason


# --- light on resources -----------------------------------------------------------------------
def test_one_browser_is_reused_and_closed_when_idle(make_harness, shop_url):
    tool = make_browser_tool(idle_s=1.0)
    try:
        for _ in range(2):
            h = make_harness(
                browser_tool=tool,
                plan_handler=lambda u: {
                    "risk_summary": "x",
                    "test_cases": [case("TC-F1", "functional", "high", "Scenario")],
                    "selected_testers": ["functional"],
                },
                functional_handler=lambda u: {
                    "path": "/",
                    "steps": [{"action": "expect_text", "value": "Demo Shop"}],
                },
            )
            _, _, result = h.start(scope=("functional",), target=shop_url, host="127.0.0.1")
            assert result["test_results"][0].status == TestStatus.PASSED
        assert tool.launches == 1 and tool.is_open  # two tests, one Chromium process

        deadline = time.time() + 6
        while tool.is_open and time.time() < deadline:
            time.sleep(0.2)
        assert not tool.is_open  # idle: memory handed back

        tool(  # the next test starts it again on demand
            ToolRequest(
                tool="browser",
                url=shop_url + "/",
                body=encode_payload([], frozenset({"127.0.0.1"})),
            ),
            None,
        )
        assert tool.launches == 2
    finally:
        tool.close()


def test_light_mode_skips_images_but_full_mode_loads_them(shop_url):
    hits.clear()
    for light in (True, False):
        tool = make_browser_tool(light=light)
        try:
            before = len(hits)
            tool(
                ToolRequest(
                    tool="browser",
                    url=shop_url + "/pic",
                    body=encode_payload([], frozenset({"127.0.0.1"})),
                ),
                None,
            )
            loaded = len(hits) - before
        finally:
            tool.close()
        assert (loaded == 0) if light else (loaded >= 1)


def test_live_screenshots_are_captured_for_each_step_and_never_change_the_result(shop_url):
    from qa_agent.tools.frames import FrameStore

    store = FrameStore()
    tool = make_browser_tool(frames=store)
    steps = [
        {"action": "fill", "target": "Email", "value": "a@b.c"},
        {"action": "click", "target": "Subscribe"},
        {"action": "expect_text", "value": "Thanks, a@b.c"},
        {"action": "click", "target": "Nonexistent button"},
    ]
    meta = {"run_id": "run-live", "test_id": "TC-1", "title": "Subscribe"}
    try:
        raw = tool(
            ToolRequest(
                tool="browser",
                url=shop_url + "/",
                body=encode_payload(steps, frozenset({"127.0.0.1"}), meta),
            ),
            None,
        )
    finally:
        tool.close()
    frames = store.since("run-live")
    labels = [f["label"] for f in frames]
    assert labels[0] == "Opened the page"
    assert any(label.startswith("Type into") for label in labels)
    assert frames[-1]["ok"] is False  # the failed step is the last frame
    assert all(f["test_id"] == "TC-1" and f["url"].startswith(shop_url) for f in frames)
    import base64

    assert base64.b64decode(frames[0]["image"])[:2] == b"\xff\xd8"  # a real JPEG
    assert raw.facts["steps_ok"] == 3 and raw.facts["failed_step"]["target"] == "Nonexistent button"
    assert [f["seq"] for f in store.since("run-live", after=2)][0] == 3  # polling by sequence


def test_no_run_id_means_no_screenshots(shop_url):
    from qa_agent.tools.frames import FrameStore

    store = FrameStore()
    tool = make_browser_tool(frames=store)
    try:
        tool(
            ToolRequest(
                tool="browser",
                url=shop_url + "/",
                body=encode_payload([], frozenset({"127.0.0.1"})),
            ),
            None,
        )
    finally:
        tool.close()
    assert store.since("") == [] and store._runs == {}
