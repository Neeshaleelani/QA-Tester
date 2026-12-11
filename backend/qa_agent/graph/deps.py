"""Dependencies injected into the graph.

Nodes receive their collaborators (LLM, safety wrapper, tool) from here instead of
creating them. That keeps nodes testable and keeps secrets and threads out of the
checkpointed state, which must stay plain data.
"""

from dataclasses import dataclass, field

from qa_agent.llm import LLM
from qa_agent.models.request import TestRequest
from qa_agent.reports.store import InMemoryReportStore, ReportStore
from qa_agent.tools.safety import RunBudget, RunContext, SafetyWrapper
from qa_agent.tools.safety.policy import check_host_allowed
from qa_agent.tools.safety.wrapper import EventSink, ToolFn


@dataclass
class GraphDeps:
    llm: LLM
    wrapper: SafetyWrapper
    events: EventSink
    http_tool: ToolFn
    recon: bool = True  # look at the site before planning
    browser_tool: ToolFn | None = None  # None -> functional tests are reported as not tested
    repo_tool: ToolFn | None = None  # None -> code scanning is unavailable
    contexts: dict[str, RunContext] = field(default_factory=dict)
    report_store: ReportStore = field(default_factory=InMemoryReportStore)

    def register_run(
        self,
        run_id: str,
        request: TestRequest,
        allowed_hosts: frozenset[str],
        *,
        allow_destructive: bool = False,
        repo_hosts: frozenset[str] = frozenset(),
    ) -> RunContext:
        """Create the guard for a run. Refuses a target that is not allowlisted (TR-05).

        ``allowed_hosts`` comes from admin-managed configuration, never from the
        request itself, otherwise a request could allowlist its own target.
        """
        check_host_allowed(str(request.target_url), allowed_hosts)
        ctx = RunContext(
            run_id=run_id,
            allowed_hosts=allowed_hosts,
            budget=RunBudget(
                token_budget=request.budgets.token_budget,
                tool_call_budget=request.budgets.tool_call_budget,
            ),
            allow_destructive=allow_destructive,
            repo_hosts=repo_hosts,
        )
        self.contexts[run_id] = ctx
        return ctx

    def ctx_for(self, run_id: str) -> RunContext:
        return self.contexts[run_id]
