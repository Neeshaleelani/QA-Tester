"""Assembles nodes and edges into the runnable graph.

START -> recon -> code_scan -> planner -> (approval_gate)
    -> [functional | api | security | performance | code]
                                                \\______ in parallel ______/
                                                           |
                                                        collect -> analyst -> writer <-> reviewer
                                                                              |  (max 3 rewrites)
                                                                           finalise -> END
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from qa_agent.graph.deps import GraphDeps
from qa_agent.graph.nodes.analyst import make_analyst
from qa_agent.graph.nodes.api_tester import make_api_tester
from qa_agent.graph.nodes.approval_gate import approval_gate
from qa_agent.graph.nodes.code_scan import make_code_scan
from qa_agent.graph.nodes.code_tester import make_code_tester
from qa_agent.graph.nodes.collect import collect
from qa_agent.graph.nodes.finalise import make_finalise
from qa_agent.graph.nodes.functional_tester import make_functional_tester
from qa_agent.graph.nodes.performance_tester import make_performance_tester
from qa_agent.graph.nodes.planner import make_planner
from qa_agent.graph.nodes.recon import make_recon
from qa_agent.graph.nodes.reviewer import make_reviewer
from qa_agent.graph.nodes.security_tester import make_security_tester
from qa_agent.graph.nodes.unavailable import make_unavailable_tester
from qa_agent.graph.nodes.writer import make_writer
from qa_agent.graph.routing import (
    TESTER_NODES,
    route_after_approval,
    route_after_planner,
    route_after_review,
)
from qa_agent.graph.state import RunState
from qa_agent.models.enums import TestType

NO_BROWSER = (
    "Browser tester unavailable: Chromium is not installed. Run: uv run playwright install chromium"
)


def build_graph(deps: GraphDeps, checkpointer: BaseCheckpointSaver | None = None):
    graph = StateGraph(RunState)

    graph.add_node("planner", make_planner(deps))
    graph.add_node("approval_gate", approval_gate)
    graph.add_node(TESTER_NODES[TestType.API], make_api_tester(deps))
    graph.add_node(TESTER_NODES[TestType.SECURITY], make_security_tester(deps))
    graph.add_node(TESTER_NODES[TestType.PERFORMANCE], make_performance_tester(deps))
    functional = (
        make_functional_tester(deps, deps.browser_tool)
        if deps.browser_tool
        else make_unavailable_tester(deps, TestType.FUNCTIONAL, NO_BROWSER)
    )
    graph.add_node(TESTER_NODES[TestType.FUNCTIONAL], functional)
    graph.add_node(TESTER_NODES[TestType.CODE], make_code_tester(deps))
    graph.add_node("code_scan", make_code_scan(deps))
    graph.add_node("collect", collect)
    graph.add_node("analyst", make_analyst(deps))
    graph.add_node("writer", make_writer(deps))
    graph.add_node("reviewer", make_reviewer(deps))
    graph.add_node("finalise", make_finalise(deps))

    if deps.recon:
        graph.add_node("recon", make_recon(deps))
        graph.add_edge(START, "recon")
        graph.add_edge("recon", "code_scan")
    else:
        graph.add_edge(START, "code_scan")
    graph.add_edge("code_scan", "planner")
    graph.add_conditional_edges("planner", route_after_planner)
    graph.add_conditional_edges("approval_gate", route_after_approval)
    for node_name in TESTER_NODES.values():
        graph.add_edge(node_name, "collect")  # barrier: waits for all parallel testers
    graph.add_edge("collect", "analyst")
    graph.add_edge("analyst", "writer")
    graph.add_edge("writer", "reviewer")
    graph.add_conditional_edges("reviewer", route_after_review)  # passed -> finalise, else writer
    graph.add_edge("finalise", END)

    return graph.compile(checkpointer=checkpointer)
