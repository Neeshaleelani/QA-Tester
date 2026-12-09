import httpx
import pytest

from qa_agent.tools.http_client import make_http_client
from qa_agent.tools.safety import ToolRequest, TransientToolError


def run(handler, **kw):
    tool = make_http_client(transport=httpx.MockTransport(handler))
    return tool(ToolRequest(tool="http_client", url="https://shop.test/x", **kw), None)


def test_reports_status_as_a_fact():
    raw = run(lambda r: httpx.Response(201, json={"ok": True}))
    assert raw.facts["status"] == 201
    assert "201" in raw.summary


def test_redirects_are_not_followed():
    """A redirect to another host would bypass the allowlist check."""
    hits = []

    def handler(request):
        hits.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.com/steal"})

    raw = run(handler)
    assert raw.facts["status"] == 302
    assert hits == ["https://shop.test/x"]  # evil.com was never contacted


def test_credential_sent_as_header_but_kept_out_of_evidence():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200)

    tool = make_http_client(transport=httpx.MockTransport(handler))
    raw = tool(ToolRequest(tool="http_client", url="https://shop.test/x"), "tok-123456789")
    assert seen["auth"] == "Bearer tok-123456789"
    assert "tok-123456789" not in raw.content


def test_network_error_is_transient_so_the_wrapper_retries_it():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(TransientToolError):
        run(handler)
