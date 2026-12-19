# AGENTS.md — rules for coding agents working in this repo

This repo is a LangGraph agent deployed on the agent platform. The platform provides the HTTP API,
persistence, retries, serialization, health/metrics and the Kubernetes manifests. This repo
provides only the graph, its dependencies, `agent.yaml`, deployment values and tests.

## 1. The graph contract (hard rules)

1. **Entrypoint returns an uncompiled `StateGraph`.** `agent.yaml: entrypoint: "<package>.graph:build"`, and `build()` returns `StateGraph`. Never call `.compile()`, and never pass a checkpointer or store. The Runtime compiles the graph with its own Postgres checkpointer.
2. **Imports are side-effect free.** Importing the package must not open network connections, read secrets, or create LLM/DB/HTTP clients. Create clients lazily inside nodes, e.g. through an `@functools.cache` factory. `agent-runtime check` imports the graph at Docker build time with no secrets present.
3. **State must be JSON-friendly.** Use `TypedDict` or pydantic models containing primitives, lists, dicts, LangChain messages, pydantic models, dataclasses, enums or datetimes. Never put clients, file handles, DataFrames or other arbitrary objects in state. `make check` enforces this with the platform serializer.
4. **No direct persistence.** Do not create a checkpointer, a store, or connections to the platform database. A use case's own data sources (Elasticsearch, Trino, internal APIs) are fine; reach them via env-configured clients.
5. **Assume retries.** If a pod dies mid-run, the run resumes from its last checkpoint, so the node that was executing runs again. Nodes with external side effects (creating a ticket, sending an email) must be idempotent. Use `config["metadata"]["run_id"]` plus the node name as an idempotency key.
6. **Per-run configuration** comes from `config["configurable"]`, which is the assistant config merged with the request config. Nodes read it by accepting `config: RunnableConfig`. Document every configurable key in `README.md`.
7. **Secrets come only from env vars**, which the chart injects from Kubernetes Secrets listed in `deploy/values.yaml: secretEnv`. Never commit secrets and never put them in state.
8. **Human-in-the-loop** uses `langgraph.types.interrupt(payload)`. The payload and the resume value must be JSON. Document both shapes in `README.md`. The frontend resumes with `command: {"resume": <value>}`.
9. **Progress events** go through `langgraph.config.get_stream_writer()` and reach clients as the `custom` stream mode. Payloads must be small JSON dicts.
10. **No token streaming.** The platform v1 streams `values`, `updates` and `custom` only. Do not design UX that depends on token-by-token output.
11. **Version discipline.** Bump `agent.yaml: version` for every deployment that changes behavior. If the state schema changes in a breaking way (a key renamed or removed, a type changed), bump at least the minor version, because existing threads stay pinned to the old version's deployment.
12. **Do not pin platform-provided packages.** `langgraph`, `langchain-core`, `pydantic`, `psycopg` and `orjson` come from the base image's constraints file. List only the use case's own dependencies. `langchain-openai` is allowed, unpinned or with a lower bound only.

## 2. Where to edit

- Edit: `src/`, `tests/`, `agent.yaml`, `deploy/values*.yaml`, and dependencies in `pyproject.toml`.
- Do **not** edit `Dockerfile`, `Makefile`, `ci/` or `scripts/` unless asked.

## 3. Before every commit

```
make lint test check
```

## 4. When adding a node

- Add a unit test for it (`tests/`).
- Make external side effects idempotent: key them on `config["metadata"]["run_id"]` + the node name.
- Keep its state update JSON-friendly (`tests/test_contract.py` checks the final state).

## 5. When changing the state schema

Decide whether the change is breaking (a key renamed or removed, a type changed). If it is, bump at
least the minor version in `agent.yaml` **and** `pyproject.toml`, and note it in `CHANGELOG.md`.

## 6. Never

- Add code that compiles the graph in `build()` (or export a module-level compiled `graph`).
- Open DB connections, or create a checkpointer or store.
- Read secrets or create LLM/HTTP/DB clients at import time (use a lazy `@functools.cache` factory,
  see `src/example_agent/llm.py`).
- Add FastAPI routes, health servers or Kubernetes manifests: the platform provides them.
- Use stream mode `messages` or rely on token streaming.

## Layout

| path | what |
|---|---|
| `src/example_agent/graph.py` | `build() -> StateGraph` (uncompiled) |
| `src/example_agent/state.py` | `State` TypedDict |
| `src/example_agent/nodes.py` | `classify`, `approve` (interrupt), `respond` |
| `src/example_agent/config.py` | typed accessors for `config["configurable"]` |
| `src/example_agent/llm.py` | lazy chat model factory; `None` = offline rule-based mode |
| `tests/` | `test_graph`, `test_hitl`, `test_contract` (all offline) |
| `docs/TEMPLATE_GUIDE.md` | the full template specification |
