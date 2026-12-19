#!/usr/bin/env python3
"""End-to-end smoke test against the platform gateway, using langgraph_sdk.

    python scripts/smoke.py --url http://localhost:8000 --api-key dev-key --approval

Exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from langgraph_sdk import get_client

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_INPUT = ROOT / "tests" / "fixtures" / "sample_input.json"
REFUSAL = "Okay, I won't send a reply."
STREAM_MODE = ["values", "custom"]


class SmokeFailure(Exception):
    pass


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)
    print(f"  ok: {message}")


def last_ai_message(values: dict[str, Any] | None) -> dict[str, Any]:
    messages = (values or {}).get("messages") or []
    expect(bool(messages) and messages[-1].get("type") == "ai", "final message is an AI message")
    return messages[-1]


async def stream(client, thread_id: str, assistant: str, **kwargs: Any) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    async for part in client.runs.stream(thread_id, assistant, stream_mode=STREAM_MODE, **kwargs):
        print(f"  event {part.event}: {json.dumps(part.data, default=str)[:300]}")
        if part.event == "error":
            raise SmokeFailure(f"run failed: {part.data}")
        events.append((part.event, part.data))
    return events


def last_values(events: list[tuple[str, Any]]) -> dict[str, Any] | None:
    values = [data for event, data in events if event == "values"]
    return values[-1] if values else None


def interrupts_of(state: dict[str, Any]) -> list[Any]:
    found = list(state.get("interrupts") or [])
    for task in state.get("tasks") or []:
        found += task.get("interrupts") or []
    return found


async def smoke(url: str, api_key: str, assistant: str, approval: bool) -> None:
    client = get_client(url=url, api_key=api_key)
    sample = json.loads(SAMPLE_INPUT.read_text())

    print("1. assistants.search")
    assistants = await client.assistants.search(limit=100)
    ids = {a.get("assistant_id") for a in assistants} | {a.get("graph_id") for a in assistants}
    expect(assistant in ids, f"assistant {assistant!r} is registered")

    print("2. threads.create")
    thread = await client.threads.create()
    thread_id = thread["thread_id"]
    expect(bool(thread_id), f"thread created: {thread_id}")

    print("3. runs.stream")
    events = await stream(client, thread_id, assistant, input=sample)
    kinds = {event for event, _ in events}
    expect("values" in kinds, "received a values event")
    expect("custom" in kinds, "received a custom event")
    final = last_values(events)
    last_ai_message(final)

    print("4. threads.get_state")
    state = await client.threads.get_state(thread_id)
    expect(state["values"] == final, "thread state equals the last values event")

    if not approval:
        return

    print("5. approval flow")
    thread_id = (await client.threads.create())["thread_id"]
    await stream(
        client,
        thread_id,
        assistant,
        input=sample,
        config={"configurable": {"require_approval": True}},
    )
    status = (await client.threads.get(thread_id))["status"]
    expect(status == "interrupted", f"thread status is interrupted (got {status!r})")
    state = await client.threads.get_state(thread_id)
    interrupts = interrupts_of(state)
    expect(bool(interrupts), "thread state has an interrupt")
    payload = interrupts[0].get("value", {}) if isinstance(interrupts[0], dict) else {}
    expect("category" in payload, f"interrupt payload has a category: {payload}")

    events = await stream(client, thread_id, assistant, command={"resume": {"approved": True}})
    reply = last_ai_message(
        last_values(events) or (await client.threads.get_state(thread_id))["values"]
    )
    expect(reply.get("content") != REFUSAL, "approved run sent the reply")


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test an agent through the gateway.")
    parser.add_argument("--url", default=os.environ.get("GATEWAY_URL", "http://localhost:8000"))
    parser.add_argument("--api-key", default=os.environ.get("GATEWAY_API_KEY"))
    parser.add_argument("--assistant", help="assistant / graph id (default: agent.yaml graph_id)")
    parser.add_argument("--approval", action="store_true", help="also test the approval interrupt")
    args = parser.parse_args()

    assistant = args.assistant or yaml.safe_load((ROOT / "agent.yaml").read_text())["graph_id"]
    print(f"smoke: {assistant} @ {args.url}")
    try:
        asyncio.run(smoke(args.url, args.api_key, assistant, args.approval))
    except SmokeFailure as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # network errors, HTTP errors, unexpected payloads
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("smoke: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
