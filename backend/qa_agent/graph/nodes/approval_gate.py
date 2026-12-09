"""Approval gate: pauses the run until a person approves, edits or rejects the plan.

``interrupt()`` saves a checkpoint and stops the graph. Later the API resumes it with
``Command(resume={...})`` using the run's thread id, and that value becomes the return
value of ``interrupt()``. Because the node re-runs from its top on resume, nothing
with side effects may come before the ``interrupt`` call.
"""

from typing import Any

from langgraph.types import interrupt

from qa_agent.graph.state import RunState
from qa_agent.models.enums import RunStatus


def approval_gate(state: RunState) -> dict[str, Any]:
    decision = interrupt(
        {
            "type": "plan_approval",
            "run_id": state["run_id"],
            "plan": state["plan"].model_dump(mode="json"),
        }
    )
    action = (decision or {}).get("action")
    if action == "approve":
        return {"plan_approved": "yes", "plan_feedback": None, "status": RunStatus.RUNNING}
    # "edit" and "reject" both send the feedback back to the planner (LLD routing table).
    # Anything unrecognised is treated as a rejection: fail safe, never run an unapproved plan.
    return {
        "plan_approved": "edited" if action == "edit" else "no",
        "plan_feedback": (decision or {}).get("feedback") or "Plan was not approved.",
        "status": RunStatus.PLANNING,
    }
