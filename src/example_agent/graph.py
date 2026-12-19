"""Graph entrypoint: ``agent.yaml: entrypoint: example_agent.graph:build``.

``build()`` returns an UNCOMPILED StateGraph. The platform Runtime compiles it with its own
Postgres checkpointer. Never call ``.compile()`` here and never export a compiled graph.
"""

from typing import Literal

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from .config import get_settings
from .nodes import approve, classify, respond
from .state import State


def route_after_classify(state: State, config: RunnableConfig) -> Literal["approve", "respond"]:
    return "approve" if get_settings(config).require_approval else "respond"


def build() -> StateGraph:
    g = StateGraph(State)
    g.add_node("classify", classify)
    g.add_node("approve", approve)
    g.add_node("respond", respond)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", route_after_classify, ["approve", "respond"])
    g.add_edge("approve", "respond")
    g.add_edge("respond", END)
    return g  # NOT compiled
