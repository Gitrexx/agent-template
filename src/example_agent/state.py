"""Graph state. Keep every value JSON-friendly (see AGENTS.md rule 3)."""

from typing import Annotated, Literal, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

Category = Literal["incident", "request", "question"]
CATEGORIES: tuple[Category, ...] = ("incident", "request", "question")


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    category: NotRequired[Category]
    # None = no decision this turn. `classify` resets it each turn so that a refusal on one
    # turn does not leak into the next turn of the same thread.
    approved: NotRequired[bool | None]
