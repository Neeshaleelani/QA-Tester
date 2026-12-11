"""The shared state ("notebook") of one run, and its merge rules.

Each field has one writer, except the fields testers write IN PARALLEL. Those use a
reducer (``operator.add`` or ``add_budget``) so simultaneous results are combined
instead of one overwriting the other. This is the most important LangGraph idea to
understand: a node returns only the fields it changes, and LangGraph merges them
using each field's rule.
"""

import operator
from typing import Annotated, TypedDict

from qa_agent.models.code import CodeScan
from qa_agent.models.enums import RunStatus
from qa_agent.models.finding import Finding
from qa_agent.models.plan import TestPlan
from qa_agent.models.report import Report, Review
from qa_agent.models.request import TestRequest
from qa_agent.models.results import AgentError, TestResult
from qa_agent.models.site import SiteSnapshot


class BudgetUsed(TypedDict):
    tokens: int
    tool_calls: int


def usage(tokens: int = 0, tool_calls: int = 0) -> BudgetUsed:
    return {"tokens": tokens, "tool_calls": tool_calls}


def add_budget(a: BudgetUsed | None, b: BudgetUsed | None) -> BudgetUsed:
    """Reducer: budgets from parallel nodes are summed."""
    a, b = a or usage(), b or usage()
    return usage(a["tokens"] + b["tokens"], a["tool_calls"] + b["tool_calls"])


class RunState(TypedDict, total=False):
    # set once, by the API service
    run_id: str
    request: TestRequest
    # replace: last writer wins
    status: RunStatus
    site_snapshot: SiteSnapshot | None  # written only by recon
    code_scan: CodeScan | None  # written only by the code_scan node
    plan: TestPlan | None
    plan_approved: str | None  # "yes" | "edited" | "no"
    plan_feedback: str | None
    plan_round: int  # how many plans have been written (caps rejection loops)
    findings: list[Finding]  # written only by the analyst
    report_draft: Report | None  # written only by the writer
    review: Review | None  # written only by the reviewer
    review_round: int  # 0 to 3, written only by the reviewer
    report_uri: str | None  # where finalise saved the report
    # parallel-safe: merged, never overwritten
    test_results: Annotated[list[TestResult], operator.add]
    errors: Annotated[list[AgentError], operator.add]
    budget_used: Annotated[BudgetUsed, add_budget]


def initial_state(run_id: str, request: TestRequest) -> RunState:
    return {
        "run_id": run_id,
        "request": request,
        "status": RunStatus.QUEUED,
        "site_snapshot": None,
        "code_scan": None,
        "plan": None,
        "plan_approved": None,
        "plan_feedback": None,
        "plan_round": 0,
        "findings": [],
        "report_draft": None,
        "review": None,
        "review_round": 0,
        "report_uri": None,
        "test_results": [],
        "errors": [],
        "budget_used": usage(),
    }
