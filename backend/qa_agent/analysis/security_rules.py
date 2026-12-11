"""Safe, read-only security checks. Pure functions: observations in, verdict out.

Each check looks at facts the HTTP tool observed (headers, cookies, body, status). The
model never decides whether something is secure; it only picks which checks to run.
Nothing here sends attacks: these are the same things a browser's dev tools would show.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

Obs = dict  # facts returned by the http tool: status, headers, set_cookies, body

# Paths that must not be publicly readable, with a signature of the *real* file so a
# site that answers 200 to every URL (single-page apps) is not falsely accused.
EXPOSED_FILES: dict[str, re.Pattern[str]] = {
    "/.env": re.compile(r"(?m)^[A-Z][A-Z0-9_]{2,}\s*=\s*\S"),
    "/.git/config": re.compile(r"\[core\]"),
    "/.git/HEAD": re.compile(r"^ref:\s*refs/", re.M),
    "/server-status": re.compile(r"Apache Server Status", re.I),
    "/phpinfo.php": re.compile(r"phpinfo\(\)|PHP Version", re.I),
    "/wp-config.php.bak": re.compile(r"DB_PASSWORD|DB_NAME", re.I),
}
NOT_FOUND_PROBE = "/qa-agent-probe-not-found"

_STACK_TRACE = re.compile(
    r"Traceback \(most recent call last\)|at [\w.$]+\([\w.]+:\d+\)|SQLSTATE|"
    r"Exception in thread|Fatal error:|Warning: mysqli|stack trace:",
    re.I,
)
_VERSIONED = re.compile(r"\d+\.\d+")


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    ok: bool
    detail: str


def is_local(url: str) -> bool:
    return (urlsplit(url).hostname or "") in {"localhost", "127.0.0.1", "::1"}


def check_https(url: str) -> CheckResult:
    if is_local(url):
        return CheckResult("https", True, "local address: HTTPS is not applicable")
    ok = url.lower().startswith("https://")
    return CheckResult("https", ok, "uses HTTPS" if ok else "served over plain HTTP, not HTTPS")


def check_security_headers(obs: Obs, url: str) -> CheckResult:
    h = obs["headers"]
    missing: list[str] = []
    if h.get("x-content-type-options", "").lower() != "nosniff":
        missing.append("X-Content-Type-Options")
    csp = h.get("content-security-policy", "")
    if not csp:
        missing.append("Content-Security-Policy")
    if not h.get("x-frame-options") and "frame-ancestors" not in csp.lower():
        missing.append("X-Frame-Options")
    if not h.get("referrer-policy"):
        missing.append("Referrer-Policy")
    if url.lower().startswith("https://") and not h.get("strict-transport-security"):
        missing.append("Strict-Transport-Security")
    if missing:
        return CheckResult("security_headers", False, "missing headers: " + ", ".join(missing))
    return CheckResult("security_headers", True, "all key security headers present")


def check_server_banner(obs: Obs) -> CheckResult:
    h = obs["headers"]
    leaks = [f"{k}: {h[k]}" for k in ("server", "x-powered-by") if _VERSIONED.search(h.get(k, ""))]
    if leaks:
        return CheckResult(
            "server_banner", False, "reveals software versions (" + "; ".join(leaks) + ")"
        )
    return CheckResult("server_banner", True, "no software version revealed")


def check_cors(obs: Obs) -> CheckResult:
    h = obs["headers"]
    origin = h.get("access-control-allow-origin", "")
    creds = h.get("access-control-allow-credentials", "").lower() == "true"
    if (origin == "*" and creds) or origin == "null":
        return CheckResult(
            "cors",
            False,
            f"unsafe CORS: allow-origin '{origin}'" + (" with credentials" if creds else ""),
        )
    return CheckResult("cors", True, "no unsafe CORS setting seen")


def check_cookie_flags(obs: Obs, url: str) -> CheckResult:
    cookies = obs.get("set_cookies") or []
    if not cookies:
        return CheckResult("cookie_flags", True, "no cookies set on this page")
    https = url.lower().startswith("https://")
    problems: list[str] = []
    for raw in cookies:
        name = raw.split("=", 1)[0].strip()
        low = raw.lower()
        weak = []
        if "httponly" not in low:
            weak.append("HttpOnly")
        if "samesite" not in low:
            weak.append("SameSite")
        if https and "secure" not in low:
            weak.append("Secure")
        if weak:
            problems.append(f"cookie '{name}' lacks " + "/".join(weak))
    if problems:
        return CheckResult("cookie_flags", False, "; ".join(problems))
    return CheckResult("cookie_flags", True, "all cookies carry safe flags")


def check_directory_listing(obs: Obs) -> CheckResult:
    body = obs.get("body", "")
    if obs["status"] == 200 and re.search(
        r"<title>\s*Index of /|Directory listing for", body, re.I
    ):
        return CheckResult("directory_listing", False, "the folder contents are listed publicly")
    return CheckResult("directory_listing", True, "no directory listing")


def check_error_leak(obs: Obs) -> CheckResult:
    if _STACK_TRACE.search(obs.get("body", "")):
        return CheckResult("error_leak", False, "an error page exposes technical internals")
    return CheckResult("error_leak", True, "error page shows no technical internals")


def check_exposed(path: str, obs: Obs) -> bool:
    """True when ``path`` is publicly readable and looks like the real sensitive file."""
    return obs["status"] == 200 and bool(EXPOSED_FILES[path].search(obs.get("body", "")))


PAGE_CHECKS: dict[str, Callable[..., CheckResult]] = {
    "security_headers": check_security_headers,
    "server_banner": lambda obs, url: check_server_banner(obs),
    "cors": lambda obs, url: check_cors(obs),
    "cookie_flags": check_cookie_flags,
    "directory_listing": lambda obs, url: check_directory_listing(obs),
}
