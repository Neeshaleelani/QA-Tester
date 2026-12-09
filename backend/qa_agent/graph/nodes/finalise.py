"""Finalise: save the final report version, export it, and mark the run complete.

If the reviewer still had issues after the last allowed rewrite, the report is
published anyway with those issues visible on its first page, never hidden.
"""

from typing import Any

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import traced
from qa_agent.graph.state import RunState
from qa_agent.models.enums import RunStatus
from qa_agent.reports.html import render_report


def make_finalise(deps: GraphDeps):
    def finalise(state: RunState) -> dict[str, Any]:
        report = state["report_draft"]
        review = state.get("review")
        if review is not None and not review.passed:
            report = report.model_copy(
                update={
                    "unresolved_issues": review.issues,
                    "notices": [
                        *report.notices,
                        "This report did not pass every review check. The open issues are listed.",
                    ],
                }
            )
        request = state["request"]
        html = render_report(
            report,
            run_id=state["run_id"],
            target_url=request.target_url,
            environment=request.environment.value,
        )
        uri = deps.report_store.save(state["run_id"], report, html)
        return {"report_draft": report, "report_uri": uri, "status": RunStatus.COMPLETE}

    return traced(deps, "writer", finalise)
