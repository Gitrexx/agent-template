import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from example_agent.graph import build
from example_agent.llm import get_chat_model

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch):
    """Force offline mode: no LLM, deterministic rule-based nodes."""
    for var in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(var, raising=False)
    get_chat_model.cache_clear()
    yield
    get_chat_model.cache_clear()


@pytest.fixture
def graph():
    return build().compile(checkpointer=InMemorySaver())


@pytest.fixture
def sample_input() -> dict[str, Any]:
    return json.loads((FIXTURES / "sample_input.json").read_text())


def cfg(thread_id: str | None = None, **configurable: Any) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id or str(uuid.uuid4()), **configurable}}


def human(text: str) -> dict[str, Any]:
    return {"messages": [{"type": "human", "content": text}]}
