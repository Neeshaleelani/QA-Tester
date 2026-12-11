"""code_scan: read the site's public source repository, before planning.

No model is used. One tool call (through the safety wrapper) makes a shallow read-only
copy, scans it with plain code and deletes the copy. The result goes into the state so the
planner can use the route list and the code tester can report the findings. If the repo
cannot be read, that becomes a visible gap in the report, not a silent skip.
"""

from typing import Any

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.common import Tally, traced
from qa_agent.graph.state import RunState
from qa_agent.models.code import CodeScan
from qa_agent.models.enums import TestType
from qa_agent.models.results import AgentError
from qa_agent.tools.safety import (
    AgentEvent,
    BudgetExceeded,
    SafetyViolation,
    ToolFailed,
    ToolRequest,
)


def wants_code(state: RunState) -> bool:
    request = state["request"]
    return bool(request.repo_url) and TestType.CODE in request.scope


def make_code_scan(deps: GraphDeps):
    def code_scan(state: RunState) -> dict[str, Any]:
        if not wants_code(state):
            return {"code_scan": None}
        if deps.repo_tool is None:
            return {
                "code_scan": None,
                "errors": [AgentError(agent="code_scan", message="code scanning is not available")],
            }
        ctx = deps.ctx_for(state["run_id"])
        tally = Tally()
        try:
            outcome = deps.wrapper.call(
                ctx, "code_scan",
                ToolRequest(tool="repo_scanner", url=state["request"].repo_url, timeout_s=150.0),
                deps.repo_tool,
            )  # fmt: skip
        except BudgetExceeded as exc:
            return {
                "code_scan": None,
                "errors": [AgentError(agent="code_scan", message=exc.message)],
            }
        except SafetyViolation as exc:
            msg = f"code scan refused: {exc.message}"
            return {"code_scan": None, "errors": [AgentError(agent="code_scan", message=msg)]}
        except ToolFailed as exc:
            tally.tool_calls += exc.attempts
            return {
                "code_scan": None,
                "errors": [AgentError(agent="code_scan", message=str(exc))],
                "budget_used": tally.as_usage(),
            }

        tally.tool_calls += outcome.attempts
        scan = CodeScan(**outcome.facts["scan"]).model_copy(
            update={"evidence_id": outcome.evidence_id}
        )
        deps.events.record(
            AgentEvent(
                run_id=state["run_id"],
                agent="code_scan",
                event_type="code_map",
                output={
                    "files": scan.files_scanned,
                    "python_files": scan.python_files,
                    "frameworks": scan.frameworks,
                    "routes": len(scan.routes),
                    "issues": len(scan.issues),
                    "notes": scan.notes,
                },
            )
        )
        return {"code_scan": scan, "budget_used": tally.as_usage()}

    return traced(deps, "code_scan", code_scan)
