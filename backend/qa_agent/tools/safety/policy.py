"""Allowlist and action-policy checks (wrapper steps 2 and 3)."""

import re
from urllib.parse import urlsplit

from qa_agent.tools.safety.errors import ActionBlocked, HostNotAllowed

_ALWAYS_BLOCKED_METHODS = frozenset({"CONNECT", "TRACE"})
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_KNOWN_METHODS = _READ_METHODS | {"POST", "PUT", "PATCH", "DELETE"}

# Paths and bodies that suggest bulk or destructive writes.
_DESTRUCTIVE_PATH = re.compile(
    r"/(bulk|batch|purge|truncate|drop|wipe|destroy|delete-all)(/|\?|$)", re.IGNORECASE
)
_DESTRUCTIVE_BODY = re.compile(r"\b(drop\s+table|truncate\s+table|delete\s+from)\b", re.IGNORECASE)


def host_of(url: str) -> str:
    """Return the lower-cased hostname of ``url`` or raise ``HostNotAllowed``.

    ``urlsplit`` resolves tricks such as ``https://allowed.com@evil.com`` to the
    real host (``evil.com``). URLs that carry credentials are refused outright.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise HostNotAllowed(f"unsupported scheme: {parts.scheme or 'none'}")
    if parts.username or parts.password:
        raise HostNotAllowed("URLs containing credentials are not allowed")
    if not parts.hostname:
        raise HostNotAllowed("URL has no host")
    return parts.hostname.lower()


def check_host_allowed(url: str, allowed_hosts: frozenset[str]) -> str:
    """Step 2. Exact hostname match only: ``shop.test`` does not allow ``evil.shop.test``."""
    host = host_of(url)
    if host not in allowed_hosts:
        raise HostNotAllowed(f"host '{host}' is not on the allowlist")
    return host


def check_action_allowed(method: str, url: str, body: str | None, allow_destructive: bool) -> None:
    """Step 3. Block destructive actions unless the target explicitly allows them."""
    method = method.upper()
    if method in _ALWAYS_BLOCKED_METHODS or method not in _KNOWN_METHODS:
        raise ActionBlocked(f"method {method} is not permitted")
    if allow_destructive:
        return
    if method == "DELETE":
        raise ActionBlocked("DELETE is blocked unless the target allows destructive actions")
    if method not in _READ_METHODS:
        path = urlsplit(url).path
        if _DESTRUCTIVE_PATH.search(path):
            raise ActionBlocked(f"bulk/destructive endpoint blocked: {path}")
        if body and _DESTRUCTIVE_BODY.search(body):
            raise ActionBlocked("destructive statement in request body blocked")


# Buttons/links a browser test must not press: they change or destroy real data or spend money.
_DESTRUCTIVE_UI = re.compile(
    r"\b(delete|remove|destroy|purge|wipe|drop|deactivate|close account|unsubscribe|"
    r"pay|buy|purchase|place order|confirm order|checkout)\b",
    re.IGNORECASE,
)


def check_ui_step_allowed(action: str, target: str | None, allow_destructive: bool) -> None:
    """Block browser clicks on destructive or paying controls unless the target allows them."""
    if allow_destructive or action != "click" or not target:
        return
    if _DESTRUCTIVE_UI.search(target):
        raise ActionBlocked(f"clicking '{target}' is blocked: it looks destructive or spends money")
