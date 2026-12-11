"""Recon: the planner plans from what the site really shows."""

import json

import httpx

from qa_agent.analysis.recon import parse_page
from qa_agent.models.enums import TestStatus
from tests.harness import case

HOME = """<html><head><title>Corner Bakery</title><style>.x{}</style></head><body>
<h1>Fresh bread daily</h1><h2>Today's menu</h2>
<a href="/menu">Our menu</a> <a href="/contact">Contact us</a>
<a href="https://other.example/ads">Sponsor</a> <a href="/logo.png">logo</a>
<a href="/logout">Log out</a> <a href="/cart/checkout">Checkout</a> <a href="/menu">Menu again</a>
<form action="/subscribe"><label for="em">Your email</label><input id="em" name="email">
<input name="city" placeholder="City"><input type="hidden" name="csrf" value="x">
<button>Subscribe</button></form>
<script>var secret = "<a href='/hidden'>no</a>";</script></body></html>"""


def test_parse_page_extracts_title_headings_links_forms_buttons():
    page = parse_page(HOME, path="/", status=200, base_url="https://bakery.test")
    assert page.title == "Corner Bakery"
    assert page.headings == ["Fresh bread daily", "Today's menu"]
    assert [link.path for link in page.links] == ["/menu", "/contact"]  # same host, safe, deduped
    (form,) = page.forms
    assert form.fields == ["Your email", "City"]  # label wins; hidden fields are ignored
    assert form.submit == "Subscribe" and page.buttons == ["Subscribe"]


def test_parse_page_never_lists_risky_or_off_site_links_or_script_content():
    page = parse_page(HOME, path="/", status=200, base_url="https://bakery.test")
    paths = {link.path for link in page.links}
    assert not paths & {"/logout", "/cart/checkout", "/logo.png", "/hidden", "/ads"}


def bakery(request: httpx.Request) -> httpx.Response:
    pages = {
        "/": HOME,
        "/menu": "<html><title>Menu</title><h1>Breads</h1><a href='/'>Home</a></html>",
        "/contact": "<html><title>Contact</title><form><input placeholder='Message'>"
        "<button>Send</button></form></html>",
    }
    body = pages.get(request.url.path)
    return httpx.Response(200 if body else 404, text=body or "nope")


def plan(*cases_):
    return {
        "risk_summary": "x",
        "test_cases": list(cases_),
        "selected_testers": sorted({c["test_type"] for c in cases_}),
    }


def test_planner_receives_the_real_pages_and_forms(make_harness):
    seen = {}

    def plan_handler(user):
        seen.update(json.loads(user))
        return plan(case("TC-1", "api", "low"))

    h = make_harness(server=bakery, recon=True, plan_handler=plan_handler)
    _, _, result = h.start(scope=("api",))
    site = seen["site"]
    assert [p["path"] for p in site["pages"]] == ["/", "/menu", "/contact"]
    assert site["pages"][2]["forms"][0]["submit"] == "Send"
    assert result["site_snapshot"].pages[0].title == "Corner Bakery"
    # recon only ever reads: GET requests to the target itself
    assert {r.method for r in h.seen_requests} == {"GET"}


def test_an_unreadable_site_does_not_stop_the_run(make_harness):
    def down(request):
        raise httpx.ConnectError("refused")

    h = make_harness(
        server=down, recon=True, plan_handler=lambda u: plan(case("TC-1", "api", "low"))
    )
    _, _, result = h.start(scope=("api",))
    assert result["site_snapshot"] is None
    assert any(e.agent == "recon" for e in result["errors"])
    assert result["plan"] is not None  # the planner still planned, just without a map


def test_a_script_built_site_is_flagged_for_the_planner(make_harness):
    def spa(request):
        return httpx.Response(200, text="<html><body><div id='root'></div></body></html>")

    h = make_harness(
        server=spa, recon=True, plan_handler=lambda u: plan(case("TC-1", "api", "low"))
    )
    _, _, result = h.start(scope=("api",))
    assert "JavaScript" in result["site_snapshot"].notes[0]


def test_plan_size_is_capped_and_the_riskiest_cases_are_kept(make_harness):
    many = [case(f"TC-{i:03}", "api", "low") for i in range(1, 25)]
    many.append(case("TC-999", "api", "critical"))
    h = make_harness(plan_handler=lambda u: plan(*many))
    _, _, result = h.start(scope=("api",))
    ids = [c.id for c in result["plan"].test_cases]
    assert len(ids) == 15 and ids[0] == "TC-999"  # critical first, survives the cap


def test_recon_uses_the_budget_and_all_requests_are_allowlisted(make_harness):
    h = make_harness(
        server=bakery, recon=True, plan_handler=lambda u: plan(case("TC-1", "api", "low"))
    )
    _, _, result = h.start(scope=("api",))
    assert result["budget_used"]["tool_calls"] >= 3  # recon's page fetches are counted
    assert {r.url.host for r in h.seen_requests} == {"shop.test"}
    assert all(r.status == TestStatus.NOT_TESTED or r.evidence_ids for r in result["test_results"])
