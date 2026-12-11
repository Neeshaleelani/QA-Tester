"""Reviewer: a second check that catches unsupported claims and unclear wording.

Cheap deterministic rules run first. The LLM reviewer is consulted only when they
pass, for subtle problems rules cannot see. A report that fails goes back to the
writer, up to three rounds (see ``route_after_review``).
"""

import json
from typing import Any

from qa_agent.analysis.review_rules import check_report
from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import NodeFailed, Tally, call_llm, traced
from qa_agent.graph.state import RunState
from qa_agent.models.report import Review, ReviewIssue
from qa_agent.models.results import AgentError
from qa_agent.prompts import load_prompt
from qa_agent.tools.safety import BudgetExceeded


def make_reviewer(deps: GraphDeps):
    system = load_prompt("reviewer").text

    def reviewer(state: RunState) -> dict[str, Any]:
        ctx = deps.ctx_for(state["run_id"])
        tally = Tally()
        errors: list[AgentError] = []
        report = state["report_draft"]

        issues = check_report(report)
        if not issues:
            user = json.dumps(
                {
                    # Ground truth computed by code from saved results. The reviewer must
                    # treat these as verified, not ask for evidence for them.
                    "verified_facts": {
                        "verdict": report.verdict.value,
                        "scoreboard": report.scoreboard.model_dump(),
                        "coverage": [c.model_dump(mode="json") for c in report.coverage],
                    },
                    "glossary": report.glossary,  # terms listed here ARE explained
                    "summary": report.summary,
                    "next_steps": [s.model_dump() for s in report.next_steps],
                    "recommendations": report.recommendations,
                    "findings": [
                        {"key": f.public_key, "title": f.title, "evidence": f.evidence_ids}
                        for f in report.findings
                    ],
                }
            )
            try:
                verdict = call_llm(
                    deps, ctx, tally, agent="reviewer", system=system, user=user, schema=Review
                )
                issues = list(verdict.issues)
                if not verdict.passed and not issues:
                    issues = [
                        ReviewIssue(kind="unclear_wording", detail="Reviewer rejected the report.")
                    ]
            except (NodeFailed, BudgetExceeded) as exc:
                errors.append(
                    AgentError(
                        agent="reviewer",
                        message=f"Only the automatic checks could review this report: {exc}",
                    )
                )

        return {
            "review": Review(passed=not issues, issues=issues),
            "review_round": state.get("review_round", 0) + 1,
            "errors": errors,
            "budget_used": tally.as_usage(),
        }

    return traced(deps, "reviewer", reviewer)
