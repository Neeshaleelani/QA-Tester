"""The browser tool: a real Chromium (Playwright) driven through ``SafetyWrapper``.

Like the HTTP tool, it is only ever called through the wrapper, so the run's allowlist,
budget, timeout and evidence rules apply. Extra protections specific to a browser:

* every request the page makes is checked against the allowlist, and anything else
  (ads, trackers, CDNs, a link to another site) is aborted and reported;
* each call uses a fresh, isolated browser context (no cookies carried between tests);
* the steps are a small fixed vocabulary (click, fill, expect_*), not free scripting.

Light on resources (so it runs on a busy laptop): ONE Chromium process is shared by all
tests of the app and lives on one dedicated thread (Playwright objects must stay on the
thread that made them). Tests run one at a time. After ``idle_s`` seconds without work the
browser is closed to give its memory back, and it is started again on demand. In light mode
images, video and fonts are not downloaded: they do not change what a test checks.
"""

import contextlib
import json
import os
import queue
import threading
import time
from concurrent.futures import Future
from typing import Any
from urllib.parse import urlsplit

from qa_agent.models.enums import EvidenceKind
from qa_agent.tools.frames import FRAMES, FrameStore
from qa_agent.tools.safety import ToolRaw, ToolRequest, TransientToolError

PAGE_TIMEOUT_MS = 8_000
STEP_TIMEOUT_MS = 4_000
TEXT_SAMPLE_CHARS = 1_500
_LOCAL_SCHEMES = {"about", "data", "blob"}
_LIGHT_SKIPPED = {"image", "media", "font"}
FRAME_QUALITY = 55  # JPEG quality: small files, still readable
HIGHLIGHT = "e => { e.style.outline = '3px solid #d946ef'; e.style.outlineOffset = '2px'; }"
CHROMIUM_ARGS = [
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-dev-shm-usage",
    "--mute-audio",
    "--no-first-run",
]


def browser_available() -> bool:
    """True when Playwright and its Chromium are installed (uv run playwright install chromium)."""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            return os.path.exists(p.chromium.executable_path)
    except Exception:
        return False


def encode_payload(
    steps: list[dict[str, Any]], allowed_hosts: frozenset[str], meta: dict[str, Any] | None = None
) -> str:
    """The node packs the steps and the allowlist into the request body for the tool.
    ``meta`` (run_id, test id, title) only labels the live screenshots."""
    return json.dumps({"steps": steps, "allowed_hosts": sorted(allowed_hosts), "meta": meta or {}})


def step_label(step: dict[str, Any]) -> str:
    action, target, value = step["action"], step.get("target"), step.get("value")
    return {
        "click": f"Click \u201c{target}\u201d",
        "fill": f"Type into \u201c{target}\u201d",
        "expect_text": f"Check the page shows \u201c{value}\u201d",
        "expect_url_contains": f"Check the address contains \u201c{value}\u201d",
        "expect_title_contains": f"Check the title contains \u201c{value}\u201d",
    }.get(action, action)


def _locate(page, target: str, roles: tuple[str, ...]):
    for role in roles:
        loc = page.get_by_role(role, name=target)
        if loc.count():
            return loc.first
    loc = page.get_by_text(target, exact=False)
    return loc.first


def _mark(loc, before=None) -> None:
    """Scroll to the element and outline it, so a screenshot shows what the test is touching."""
    with contextlib.suppress(Exception):
        if not loc.count():
            return  # nothing to outline: let the step itself report the missing element
        loc.scroll_into_view_if_needed(timeout=1_500)
        loc.evaluate(HIGHLIGHT, timeout=1_000)
        if before:
            before()


def _run_step(page, step: dict[str, Any], before=None) -> None:
    """Run one step. ``before`` takes a screenshot of the highlighted element first."""
    action, target, value = step["action"], step.get("target"), step.get("value")
    if action == "click":
        loc = _locate(page, target, ("button", "link"))
        _mark(loc, before)
        loc.click(timeout=STEP_TIMEOUT_MS)
        with contextlib.suppress(Exception):  # a click that does not navigate is normal
            page.wait_for_load_state("load", timeout=2_000)
    elif action == "fill":
        loc = page.get_by_label(target)
        if not loc.count():
            loc = page.get_by_placeholder(target)
        _mark(loc.first, before)
        loc.first.fill(value, timeout=STEP_TIMEOUT_MS)
    elif action == "expect_text":
        found = page.get_by_text(value, exact=False).first
        found.wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
        _mark(found)
    elif action == "expect_url_contains":
        page.wait_for_url(lambda url: value in url, timeout=STEP_TIMEOUT_MS)
    elif action == "expect_title_contains":
        deadline = time.monotonic() + STEP_TIMEOUT_MS / 1000
        while value.lower() not in page.title().lower():
            if time.monotonic() > deadline:
                raise AssertionError(f"title is '{page.title()}', not containing '{value}'")
            page.wait_for_timeout(150)


class BrowserTool:
    """The browser ``ToolFn``: callable like any tool, plus ``close()`` to free memory."""

    def __init__(
        self, *, light: bool = True, idle_s: float = 45.0, frames: FrameStore | None = FRAMES
    ) -> None:
        self._light = light
        self._frames = frames
        self._idle_s = idle_s
        self._jobs: queue.Queue[tuple[ToolRequest, Future] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.launches = 0  # how many times Chromium was started (1 means it was reused)
        self.is_open = False

    def __call__(self, request: ToolRequest, secret: str | None) -> ToolRaw:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="browser", daemon=True)
                self._thread.start()
        done: Future = Future()
        self._jobs.put((request, done))
        return done.result()

    def close(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._jobs.put(None)
            thread.join(timeout=10)

    # -- the worker thread: the only place Playwright objects are touched -----------------
    def _loop(self) -> None:
        from playwright.sync_api import sync_playwright

        playwright = browser = None

        def shut() -> None:
            nonlocal playwright, browser
            with contextlib.suppress(Exception):
                if browser is not None:
                    browser.close()
            with contextlib.suppress(Exception):
                if playwright is not None:
                    playwright.stop()
            playwright = browser = None
            self.is_open = False

        try:
            while True:
                try:
                    job = self._jobs.get(timeout=self._idle_s)
                except queue.Empty:
                    shut()  # idle: give the memory back
                    continue
                if job is None:
                    return
                request, done = job
                if not done.set_running_or_notify_cancel():
                    continue
                try:
                    if browser is None or not browser.is_connected():
                        shut()
                        try:
                            playwright = sync_playwright().start()
                            browser = playwright.chromium.launch(args=CHROMIUM_ARGS)
                            self.launches += 1
                            self.is_open = True
                        except Exception as exc:
                            shut()
                            raise TransientToolError(f"browser could not start: {exc}") from exc
                    done.set_result(self._execute(browser, request))
                except BaseException as exc:
                    done.set_exception(exc)
        finally:
            shut()

    def _execute(self, browser, request: ToolRequest) -> ToolRaw:
        from playwright.sync_api import Error as PlaywrightError

        payload = json.loads(request.body or "{}")
        steps: list[dict[str, Any]] = payload.get("steps", [])
        allowed = {h.lower() for h in payload.get("allowed_hosts", [])}

        blocked: list[str] = []
        console_errors: list[str] = []
        page_errors: list[str] = []
        failed_requests: list[str] = []
        step_log: list[dict[str, Any]] = []
        light = self._light
        meta = payload.get("meta") or {}
        frames = self._frames if meta.get("run_id") else None

        started = time.perf_counter()
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        try:

            def gate(route):  # every request the page makes passes the allowlist
                parts = urlsplit(route.request.url)
                host = (parts.hostname or "").lower()
                if parts.scheme not in _LOCAL_SCHEMES and host not in allowed:
                    blocked.append(parts.hostname or route.request.url)
                    route.abort()
                elif light and route.request.resource_type in _LIGHT_SKIPPED:
                    route.abort()  # not needed to check behaviour, and heavy to download
                else:
                    route.continue_()

            context.route("**/*", gate)
            page = context.new_page()
            page.set_default_timeout(PAGE_TIMEOUT_MS)
            page.on("console", lambda m: m.type == "error" and console_errors.append(m.text[:200]))
            page.on("pageerror", lambda e: page_errors.append(str(e)[:200]))
            page.on(
                "requestfailed",
                lambda r: (
                    urlsplit(r.url).hostname in allowed
                    and r.resource_type not in _LIGHT_SKIPPED
                    and failed_requests.append(f"{r.method} {r.url}")
                ),
            )

            try:
                response = page.goto(request.url, wait_until="load")
            except PlaywrightError as exc:  # unreachable, DNS, timeout: worth a retry
                raise TransientToolError(f"browser could not open the page: {exc}") from exc
            status = response.status if response else 0

            def shot(label: str, ok: bool | None = None) -> None:
                """A screenshot for the live view. Never allowed to break the test."""
                if frames is None:
                    return
                with contextlib.suppress(Exception):
                    jpeg = page.screenshot(type="jpeg", quality=FRAME_QUALITY)
                    frames.add(
                        meta["run_id"], jpeg, label=label, ok=ok, url=page.url,
                        title=page.title()[:80], test_id=meta.get("test_id"),
                        test_title=meta.get("title"), attempt=meta.get("attempt", 1),
                        status=status, step=len(step_log),
                    )  # fmt: skip

            shot("Opened the page", ok=status < 400)
            for step in steps:
                label = step_label(step)
                try:
                    _run_step(page, step, before=lambda label=label: shot(label, None))
                    step_log.append({**step, "ok": True})
                    shot(label, True)
                except (PlaywrightError, AssertionError) as exc:
                    first_line = str(exc).strip().splitlines()[0][:200]
                    step_log.append({**step, "ok": False, "error": first_line})
                    shot(f"{label}: {first_line}", False)
                    break  # later steps depend on this one

            title = page.title()
            final_url = page.url
            has_body = page.locator("body").count()
            text = page.inner_text("body")[:TEXT_SAMPLE_CHARS] if has_body else ""
        finally:
            context.close()
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        steps_ok = sum(1 for s in step_log if s["ok"])
        facts = {
            "status": status,
            "title": title,
            "final_url": final_url,
            "steps_total": len(steps),
            "steps_ok": steps_ok,
            "failed_step": next((s for s in step_log if not s["ok"]), None),
            "page_errors": page_errors,
            "console_errors": len(console_errors),
            "failed_requests": failed_requests,
            "blocked_hosts": sorted(set(blocked)),
            "elapsed_ms": elapsed_ms,
        }
        evidence = {
            "request": {"url": request.url, "steps": steps},
            "result": facts,
            "step_log": step_log,
            "console_errors": console_errors,
            "text_sample": text,
        }
        return ToolRaw(
            kind=EvidenceKind.LOG,
            content=json.dumps(evidence, indent=2),
            summary=(
                f"browser {request.url} -> {status}, "
                f"steps {steps_ok}/{len(steps)} in {elapsed_ms}ms"
            ),
            facts=facts,
        )


def make_browser_tool(
    *, light: bool = True, idle_s: float = 45.0, frames: FrameStore | None = FRAMES
) -> BrowserTool:
    return BrowserTool(light=light, idle_s=idle_s, frames=frames)
