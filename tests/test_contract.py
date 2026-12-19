"""Platform contract checks (see AGENTS.md).

Tests that need the platform packages (`agent-runtime`, `agent-contracts`) are skipped when they
are not installed; `make check` and the Docker build run `agent-runtime check` unconditionally,
so CI still fails if the platform tooling is missing.
"""

import dataclasses
import datetime as dt
import enum
import importlib
import os
import re
import shutil
import subprocess
import sys
import tomllib
import uuid
from typing import Any

import pytest
import yaml
from conftest import FIXTURES, ROOT, cfg, human
from langchain_core.messages import BaseMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pydantic import BaseModel

from example_agent.graph import build

GRAPH_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$")
SECRET_ENV_PREFIXES = ("OPENAI_", "LLM_", "DATABASE_")


def agent_spec() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "agent.yaml").read_text())


def scrubbed_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith(SECRET_ENV_PREFIXES)}


async def final_states() -> list[dict[str, Any]]:
    """Final state of a run through every path of the graph."""
    graph = build().compile(checkpointer=InMemorySaver())
    plain = await graph.ainvoke(human("the payment service is down"), cfg(reply_style="detailed"))
    states = [plain]
    for approved in (True, False):
        config = cfg(require_approval=True)
        await graph.ainvoke(human("please give me access"), config)
        states.append(await graph.ainvoke(Command(resume={"approved": approved}), config))
    return states


# --------------------------------------------------------------------------- agent.yaml / packaging


def test_agent_yaml_basics():
    spec = agent_spec()
    assert GRAPH_ID_RE.match(spec["graph_id"]), spec["graph_id"]
    module_name, _, attr = spec["entrypoint"].partition(":")
    assert getattr(importlib.import_module(module_name), attr) is build


def test_pyproject_version_matches_agent_yaml():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == str(agent_spec()["version"])


def test_agent_yaml_validates_with_platform_spec():
    contracts_spec = pytest.importorskip("agent_contracts.spec")
    contracts_spec.load_spec(ROOT / "agent.yaml")


# --------------------------------------------------------------------------- graph contract


def test_build_returns_uncompiled_state_graph():
    graph = build()
    assert isinstance(graph, StateGraph)
    assert not isinstance(graph, CompiledStateGraph)


def test_import_is_side_effect_free():
    """Importing the entrypoint with no secrets/LLM env must succeed (as in the Docker build)."""
    module_name = agent_spec()["entrypoint"].partition(":")[0]
    code = f"import {module_name}, sys; assert 'langchain_openai' not in sys.modules"
    proc = subprocess.run(
        [sys.executable, "-c", code], env=scrubbed_env(), capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr


def _json_friendly_violations(value: Any, path: str = "$") -> list[str]:
    if value is None or isinstance(value, bool | int | float | str):
        return []
    if isinstance(value, enum.Enum | dt.datetime | dt.date | dt.time | dt.timedelta | uuid.UUID):
        return []
    if isinstance(value, list | tuple):
        return [
            v
            for i, item in enumerate(value)
            for v in _json_friendly_violations(item, f"{path}[{i}]")
        ]
    if isinstance(value, dict):
        out = [f"{path}: non-string key {k!r}" for k in value if not isinstance(k, str)]
        for k, item in value.items():
            out += _json_friendly_violations(item, f"{path}.{k}")
        return out
    if isinstance(value, BaseMessage | BaseModel):
        return _json_friendly_violations(value.model_dump(), path)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _json_friendly_violations(dataclasses.asdict(value), path)
    return [f"{path}: {type(value).__module__}.{type(value).__qualname__} is not JSON-friendly"]


async def test_final_state_is_json_friendly():
    for state in await final_states():
        assert _json_friendly_violations(state) == []


async def test_final_state_serializes_with_platform_serializer():
    serialization = pytest.importorskip("agent_runtime.serialization")

    def fallbacks(value: Any, path: str = "$") -> list[str]:
        if isinstance(value, dict):
            found = [path] if "__type__" in value else []
            return found + [p for k, v in value.items() for p in fallbacks(v, f"{path}.{k}")]
        if isinstance(value, list):
            return [p for i, v in enumerate(value) for p in fallbacks(v, f"{path}[{i}]")]
        return []

    for state in await final_states():
        assert fallbacks(serialization.to_jsonable(state)) == []


# --------------------------------------------------------------------------- platform check


def test_agent_runtime_check():
    if shutil.which("agent-runtime") is None:
        pytest.skip("agent-runtime CLI not installed (platform dev dependency)")
    proc = subprocess.run(
        [
            "agent-runtime",
            "check",
            "--config",
            "agent.yaml",
            "--sample-input",
            str((FIXTURES / "sample_input.json").relative_to(ROOT)),
        ],
        cwd=ROOT,
        env=scrubbed_env(),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
