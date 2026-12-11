"""The HTTP tool. Only ever called through ``SafetyWrapper``.

Redirects are NOT followed. A redirect could send a request to a host that is not on
the allowlist, bypassing the wrapper's check. A 3xx is simply reported as an
observation; a test that cares about it can request the new URL, which is then
checked like any other call.
"""

import json
import time

import httpx

from qa_agent.models.enums import EvidenceKind
from qa_agent.tools.safety import ToolRaw, ToolRequest, TransientToolError
from qa_agent.tools.safety.wrapper import ToolFn

MAX_BODY_CHARS = 5000  # stored as evidence
FACTS_BODY_CHARS = 60_000  # handed to code that parses the page (recon, security rules)


def make_http_client(
    *, transport: httpx.BaseTransport | None = None, timeout_s: float = 10.0
) -> ToolFn:
    """Build the ``http_client`` tool. ``transport`` lets tests swap in a fake server."""

    def http_client(request: ToolRequest, secret: str | None) -> ToolRaw:
        headers = {"User-Agent": "qa-agent/0.1"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        if request.body and request.body.lstrip()[:1] in "{[":
            headers["Content-Type"] = "application/json"

        started = time.perf_counter()
        try:
            with httpx.Client(
                transport=transport, follow_redirects=False, timeout=timeout_s
            ) as client:
                response = client.request(
                    request.method, request.url, content=request.body, headers=headers
                )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TransientToolError(f"{type(exc).__name__}: {exc}") from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        # Request headers are deliberately left out of the evidence: they carry the credential.
        evidence = {
            "request": {"method": request.method, "url": request.url, "body": request.body},
            "response": {
                "status": response.status_code,
                "headers": dict(response.headers),
                "body": response.text[:MAX_BODY_CHARS],
            },
            "elapsed_ms": elapsed_ms,
        }
        return ToolRaw(
            kind=EvidenceKind.RESPONSE,
            content=json.dumps(evidence, indent=2),
            summary=f"{request.method} {request.url} -> {response.status_code} in {elapsed_ms}ms",
            facts={
                "status": response.status_code,
                "elapsed_ms": elapsed_ms,
                # Observations the security tester judges in code (never by the model).
                "headers": {k.lower(): v for k, v in response.headers.items()},
                "set_cookies": response.headers.get_list("set-cookie"),
                "body": response.text[:FACTS_BODY_CHARS],
            },
        )

    return http_client
