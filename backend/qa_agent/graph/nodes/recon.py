"""Recon: look at the site before planning, so the plan is about pages that really exist.

It fetches the home page and a few of its same-site links with ordinary read-only GETs
(through the safety wrapper, so allowlist, budget and rate limit all apply), and keeps a
short factual map. If the site cannot be read, the planner simply plans without it.
Script-rendered sites (single-page apps) show little HTML; the snapshot says so.
"""

from typing import Any

from qa_agent.analysis.recon import parse_page
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import Tally, traced
from qa_agent.graph.state import RunState
from qa_agent.models.enums import TestType
from qa_agent.models.results import AgentError
from qa_agent.models.site import PageInfo, SiteSnapshot
from qa_agent.tools.safety import (
    AgentEvent,
    BudgetExceeded,
    SafetyViolation,
    ToolFailed,
    ToolRequest,
)

MAX_EXTRA_PAGES = 4


def make_recon(deps: GraphDeps):
    def fetch(ctx, tally: Tally, base: str, path: str) -> tuple[int, str]:
        outcome = deps.wrapper.call(
            ctx, "recon", ToolRequest(tool="http_client", url=base + path, method="GET"),
            deps.http_tool,
        )  # fmt: skip
        tally.tool_calls += outcome.attempts
        return outcome.facts["status"], outcome.facts.get("body", "")

    def recon(state: RunState) -> dict[str, Any]:
        if all(t == TestType.CODE for t in state["request"].scope):
            return {"site_snapshot": None}  # only the source code was asked for
        ctx = deps.ctx_for(state["run_id"])
        base = str(state["request"].target_url).rstrip("/")
        tally = Tally()
        pages: list[PageInfo] = []
        notes: list[str] = []
        errors: list[AgentError] = []
        try:
            status, html = fetch(ctx, tally, base, "/")
            home = parse_page(html, path="/", status=status, base_url=base)
            pages.append(home)
            if status >= 400:
                notes.append(f"the home page answered HTTP {status}")
            elif not home.links and not home.forms and not home.buttons:
                notes.append(
                    "the home page has almost no HTML content: it is probably built by "
                    "JavaScript, so the real pages may not be listed here"
                )
            for link in home.links[:MAX_EXTRA_PAGES]:
                try:
                    status, html = fetch(ctx, tally, base, link.path)
                except ToolFailed as exc:
                    tally.tool_calls += exc.attempts
                    continue
                pages.append(parse_page(html, path=link.path, status=status, base_url=base))
        except BudgetExceeded:
            notes.append("recon stopped early: the run budget was reached")
        except (SafetyViolation, ToolFailed) as exc:
            if isinstance(exc, ToolFailed):
                tally.tool_calls += exc.attempts
            errors.append(AgentError(agent="recon", message=f"could not read the site: {exc}"))
            return {"site_snapshot": None, "errors": errors, "budget_used": tally.as_usage()}

        deps.events.record(
            AgentEvent(
                run_id=state["run_id"],
                agent="recon",
                event_type="site_map",
                output={
                    "notes": notes,
                    "pages": [
                        {
                            "path": p.path,
                            "status": p.status,
                            "title": p.title,
                            "links": len(p.links),
                            "forms": len(p.forms),
                            "buttons": len(p.buttons),
                        }
                        for p in pages
                    ],
                },
            )
        )
        return {
            "site_snapshot": SiteSnapshot(pages=pages, notes=notes),
            "errors": errors,
            "budget_used": tally.as_usage(),
        }

    return traced(deps, "recon", recon)
