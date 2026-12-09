"""Writer: composes the plain-English layer of the report.

Facts (verdict, counts, coverage, findings) are assembled by code. The model writes
only the narrative: summary, next steps, recommendations, glossary. If it is
unavailable, a templated narrative is used so the report still gets written.
"""

import json
from typing import Any

from qa_agent.analysis.report_builder import (
    VERDICT_PHRASE,
    assemble_report,
    build_coverage,
    build_scoreboard,
    compute_verdict,
    fallback_narrative,
)
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm, traced
from qa_agent.graph.routing import budget_exhausted
from qa_agent.graph.state import RunState
from qa_agent.models.enums import RunStatus
from qa_agent.models.report import ReportNarrative
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import BudgetExceeded

_NOTICE_AGENTS = {"analyst", "writer", "reviewer"}


def make_writer(deps: GraphDeps):
    system = load_prompt("writer").text

    def writer(state: RunState) -> dict[str, Any]:
        ctx = deps.ctx_for(state["run_id"])
        tally = Tally()
        findings = state.get("findings", [])
        results = state.get("test_results", [])
        cases = state["plan"].test_cases if state.get("plan") else []

        verdict = compute_verdict(findings, results)
        board = build_scoreboard(findings, results)
        coverage = build_coverage(cases, results)

        notices: list[str] = []
        if budget_exhausted(state):
            notices.append(
                "The run stopped because its budget was reached. "
                "Anything that did not run is listed as not tested."
            )
        notices += [e.message for e in state.get("errors", []) if e.agent in _NOTICE_AGENTS]

        review = state.get("review")
        user = json.dumps(
            {
                "verdict": VERDICT_PHRASE[verdict],
                "scoreboard": board.model_dump(),
                "findings": [
                    {
                        "key": f.public_key,
                        "title": f.title,
                        "severity": f.severity.value,
                        "confidence": f.confidence.value,
                        "business_impact": f.business_impact,
                    }
                    for f in findings
                ],
                "gaps": [c.model_dump(mode="json") for c in coverage if c.coverage != "tested"],
                # On a rewrite, the reviewer's issues are fed back to the writer.
                "reviewer_issues": [i.model_dump() for i in review.issues]
                if review and not review.passed
                else [],
            }
        )
        try:
            narrative = call_llm(
                deps,
                ctx,
                tally,
                agent="writer",
                system=system,
                user=user,
                schema=ReportNarrative,
            )
        except (NodeFailed, BudgetExceeded):
            narrative = fallback_narrative(verdict, board, findings)
            notices.append("The summary was generated from a template, not written by the model.")

        report = assemble_report(
            verdict=verdict,
            narrative=narrative,
            findings=findings,
            cases=cases,
            results=results,
            notices=list(dict.fromkeys(notices)),
        )
        return {
            "report_draft": report,
            "status": RunStatus.REVIEWING,
            "budget_used": tally.as_usage(),
        }

    return traced(deps, "writer", writer)
