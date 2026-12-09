"""Assembles nodes and edges into the runnable graph.

START -> planner -> (approval_gate) -> [functional | api | security | performance]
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
from qa_agent.graph.nodes.collect import collect
from qa_agent.graph.nodes.finalise import make_finalise
from qa_agent.graph.nodes.planner import make_planner
from qa_agent.graph.nodes.reviewer import make_reviewer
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

_UNAVAILABLE = {
    TestType.FUNCTIONAL: "Browser (functional) tester is not built yet; planned with Playwright.",
    TestType.SECURITY: "Security tester is planned for Release 2.",
    TestType.PERFORMANCE: "Performance tester is planned for Release 2.",
}


def build_graph(deps: GraphDeps, checkpointer: BaseCheckpointSaver | None = None):
    graph = StateGraph(RunState)

    graph.add_node("planner", make_planner(deps))
    graph.add_node("approval_gate", approval_gate)
    graph.add_node(TESTER_NODES[TestType.API], make_api_tester(deps))
    for test_type, reason in _UNAVAILABLE.items():
        graph.add_node(TESTER_NODES[test_type], make_unavailable_tester(deps, test_type, reason))
    graph.add_node("collect", collect)
    graph.add_node("analyst", make_analyst(deps))
    graph.add_node("writer", make_writer(deps))
    graph.add_node("reviewer", make_reviewer(deps))
    graph.add_node("finalise", make_finalise(deps))

    graph.add_edge(START, "planner")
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
