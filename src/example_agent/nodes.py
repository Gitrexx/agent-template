"""Graph nodes.

Contract reminders (AGENTS.md):
- Nodes may run more than once for the same run (the platform resumes from the last checkpoint
  after a crash), so any external side effect must be idempotent. Derive an idempotency key from
  ``config["metadata"]["run_id"]`` plus the node name. The nodes below have no side effects.
- Return only JSON-friendly state updates.
- Progress events go through ``get_stream_writer()`` as small JSON dicts.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.types import interrupt

from .config import get_settings
from .llm import get_chat_model
from .state import CATEGORIES, Category, State

log = logging.getLogger(__name__)

REFUSAL = "Okay, I won't send a reply."

_INCIDENT_WORDS = {"down", "error", "errors", "outage", "outages"}
_REQUEST_WORDS = {"please", "need", "needs", "request", "requests"}

_CONCISE_REPLIES: dict[Category, str] = {
    "incident": "Thanks for reporting this incident. On-call has been notified.",
    "request": "Thanks, your request has been logged for the team.",
    "question": "Thanks for your question. The team will get back to you soon.",
}

_DETAILED_NEXT_STEPS: dict[Category, str] = {
    "incident": (
        "The on-call engineer will acknowledge the incident, assess its impact and post "
        "updates in the incident channel until it is resolved. If the impact grows, reply "
        "here with what you are seeing so it can be escalated."
    ),
    "request": (
        "The team triages new requests daily. You will be told who picked it up and when to "
        "expect it. Reply here if the request is time-sensitive or its scope changes."
    ),
    "question": (
        "Someone who knows the area will answer here. If the question blocks your work, say "
        "so and it will be prioritised."
    ),
}


# --------------------------------------------------------------------------- helpers


def message_text(message: AnyMessage) -> str:
    """Plain text of a message whose content is a string or a list of content blocks."""
    content = message.content
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def last_human_text(state: State) -> str:
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage):
            return message_text(message)
    return ""


def classify_by_rules(text: str) -> Category:
    words = set(re.findall(r"[a-z]+", text.lower()))
    if words & _INCIDENT_WORDS:
        return "incident"
    if words & _REQUEST_WORDS:
        return "request"
    return "question"


def template_reply(category: Category, style: str, text: str) -> str:
    reply = _CONCISE_REPLIES[category]
    if style == "detailed":
        reply = (
            f'{reply}\n\nI classified your message as a {category}: "{text.strip()}".\n\n'
            f"Next steps: {_DETAILED_NEXT_STEPS[category]}"
        )
    return reply


def _parse_category(answer: str) -> Category | None:
    for word in re.findall(r"[a-z]+", answer.lower()):
        if word in CATEGORIES:
            return word  # type: ignore[return-value]
    return None


# --------------------------------------------------------------------------- nodes


async def classify(state: State, config: RunnableConfig) -> dict[str, Any]:
    get_stream_writer()({"stage": "classify"})
    text = last_human_text(state)

    category: Category | None = None
    model = get_chat_model()
    if model is not None:
        answer = await model.ainvoke(
            [
                SystemMessage(
                    "Classify the user's message as exactly one of: incident, request, "
                    "question. Answer with that single word."
                ),
                HumanMessage(text),
            ],
            config,
        )
        category = _parse_category(message_text(answer))
        if category is None:
            log.warning("LLM returned no valid category, using rules: %r", answer.content)
    if category is None:
        category = classify_by_rules(text)

    # Reset the previous turn's approval decision.
    return {"category": category, "approved": None}


def approve(state: State, config: RunnableConfig) -> dict[str, Any]:
    """Human approval step. Interrupt payload and resume shape are documented in README.md."""
    decision = interrupt({"category": state["category"], "question": "Send reply?"})
    approved = decision.get("approved") if isinstance(decision, dict) else decision
    if not isinstance(approved, bool):
        # Fail closed: an unexpected resume value never sends a reply.
        log.warning("Unexpected resume value %r; treating it as not approved", decision)
        approved = False
    return {"approved": approved}


async def respond(state: State, config: RunnableConfig) -> dict[str, Any]:
    get_stream_writer()({"stage": "respond"})
    if state.get("approved") is False:
        return {"messages": [AIMessage(REFUSAL)]}

    settings = get_settings(config)
    category = state.get("category", "question")
    model = get_chat_model()
    if model is None:
        reply = template_reply(category, settings.reply_style, last_human_text(state))
    else:
        length = (
            "two or three sentences" if settings.reply_style == "concise" else "a few paragraphs"
        )
        answer = await model.ainvoke(
            [
                SystemMessage(
                    f"You are a support triage assistant. The user's latest message was "
                    f"classified as a {category}. Reply helpfully in {length}."
                ),
                *state["messages"],
            ],
            config,
        )
        reply = message_text(answer)
    return {"messages": [AIMessage(reply)]}
