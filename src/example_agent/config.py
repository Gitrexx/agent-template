"""Typed accessors for per-run configuration (``config["configurable"]``).

Every key here must also be documented in README.md ("Configurable keys").
"""

from typing import Literal

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict


class AgentSettings(BaseModel):
    # `configurable` also carries platform keys (thread_id, checkpoint ids, ...): ignore them.
    model_config = ConfigDict(extra="ignore", frozen=True)

    require_approval: bool = False
    """Insert the human approval step before replying."""

    reply_style: Literal["concise", "detailed"] = "concise"
    """Length and tone of the reply."""


def get_settings(config: RunnableConfig | None) -> AgentSettings:
    configurable = (config or {}).get("configurable") or {}
    return AgentSettings.model_validate(configurable)
