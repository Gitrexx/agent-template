"""Lazy chat model factory.

Nothing here runs at import time: env vars are read and the client is created on the first
call, from inside a node. When the LLM is not configured, ``get_chat_model()`` returns None and
nodes fall back to deterministic rules (offline mode), so tests, ``agent-runtime check`` and
local kind runs need no LLM.
"""

from __future__ import annotations

import functools
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel


@functools.cache
def get_chat_model() -> BaseChatModel | None:
    """Return ChatOpenAI against the internal OpenAI-compatible gateway when
    OPENAI_BASE_URL and LLM_MODEL are set; otherwise None (offline mode)."""
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    if not base_url or not model:
        return None

    from langchain_openai import ChatOpenAI  # imported lazily: keeps package import cheap

    return ChatOpenAI(
        base_url=base_url,
        model=model,
        # The gateway may not need a key; ChatOpenAI requires a non-empty value.
        api_key=os.environ.get("OPENAI_API_KEY") or "unused",
        temperature=0,
        max_retries=2,
    )
