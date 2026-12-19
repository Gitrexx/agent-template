# Agent Template — Implementation Guide

> Audience: a coding agent implementing the `agent-template` repository: the starter repo that use-case teams copy to build and deploy a LangGraph agent on the agent platform.
> Prerequisite reading: `AGENT_PLATFORM_GUIDE.md`. This template depends on three platform artifacts: the `agent-runtime-base` image, the `charts/agent` Helm chart, and the `agent-runtime` Python package (dev dependency).
> Implement milestone by milestone (§11).

---

## 0. How to use this guide

- Put this file at `docs/TEMPLATE_GUIDE.md` in the template repo.
- The template repo is itself a **working agent** named `example-agent`. It is not a cookiecutter with `{{placeholders}}`, so it can be tested in CI as-is. Teams run `scripts/rename.py` to turn it into their own agent.
- When a LangGraph API named here differs from the version installed in the base image, the installed version wins. Adapt the code and note it in `docs/DEVIATIONS.md`.

---

## 1. What a use-case repo is responsible for (and what it is not)

**The use-case repo owns:**

- The graph: state, nodes and edges.
- Business dependencies.
- `agent.yaml`: identity, version and runtime knobs.
- Deployment values: resources, scaling and secrets references.
- Tests.

**The platform owns, so the repo must not reimplement it:**

- The HTTP API and SSE.
- Persistence: checkpointer, DB connections and the run queue.
- Retries, cancel, timeouts and heartbeats.
- Serialization to JSON.
- Health endpoints and metrics.
- The Kubernetes manifests (the shared `charts/agent`).

### 1.1 The graph contract (hard rules)

These rules are copied into the repo's `AGENTS.md` (§3.12) so that coding agents working on a use case follow them.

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

---

## 2. Repository layout

```
agent-template/
├── agent.yaml
├── pyproject.toml
├── uv.lock
├── Dockerfile
├── .dockerignore
├── Makefile
├── README.md                 # for humans on the use-case team
├── AGENTS.md                 # rules for coding agents (from §1.1) + workflow
├── src/example_agent/
│   ├── __init__.py
│   ├── graph.py              # build() -> StateGraph
│   ├── state.py
│   ├── nodes.py
│   ├── config.py             # typed accessors for configurable keys
│   └── llm.py                # lazy chat model factory (OpenAI-compatible) + offline fallback
├── tests/
│   ├── conftest.py
│   ├── fixtures/sample_input.json
│   ├── test_graph.py
│   ├── test_hitl.py
│   └── test_contract.py
├── deploy/
│   ├── values.yaml           # shared across envs
│   └── values-local.yaml     # kind overrides
├── scripts/
│   ├── rename.py             # turn example-agent into <graph-id>
│   ├── spec.py               # print a field from agent.yaml (used by Makefile/CI)
│   └── smoke.py              # e2e against the gateway via langgraph_sdk
└── ci/
    └── pipeline.sh           # CI-agnostic stages, called by the company CI
```

---

## 3. File specifications

### 3.1 `agent.yaml`

```yaml
graph_id: example-agent            # ^[a-z][a-z0-9-]{1,38}[a-z0-9]$ ; unique across the platform
version: 0.1.0                     # semver; immutable per image
owner: platform-team               # team name; a different owner cannot reuse this graph_id
entrypoint: example_agent.graph:build
description: Example triage agent — classifies a request and replies, optional approval step.
concurrency: 4                     # max in-flight runs per pod
run_timeout_seconds: 300
max_attempts: 3
default_stream_mode: [values]
```

This file is the **single source of truth** for `graph_id` and `version`. The Makefile and CI read both through `scripts/spec.py` and pass them to Helm. `deploy/values.yaml` must not repeat them.

### 3.2 `pyproject.toml`

```toml
[project]
name = "example-agent"
version = "0.1.0"                  # keep equal to agent.yaml (test_contract checks)
requires-python = ">=3.12"
dependencies = [
  "langgraph>=1.0",                # provided by base image; lower bound only
  "langchain-openai>=0.3",         # OpenAI-compatible internal LLM gateway
]

[dependency-groups]
dev = ["agent-runtime", "agent-contracts", "pytest", "pytest-asyncio", "ruff", "langgraph-sdk", "httpx"]

[tool.uv.sources]
# Local dev: sibling checkout of the platform repo. In CI / company setup, switch to the internal index.
agent-runtime   = { path = "../agent-platform/packages/runtime",   editable = true }
agent-contracts = { path = "../agent-platform/packages/contracts", editable = true }

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/example_agent"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
```

`README.md` must explain how to switch `tool.uv.sources` to the internal package index, and that the `agent-runtime` dev version must match the `BASE_IMAGE` tag.

### 3.3 `Dockerfile`

```dockerfile
ARG BASE_IMAGE=agent-runtime-base:dev
FROM ${BASE_IMAGE}
USER 0
COPY --chown=1001:0 pyproject.toml agent.yaml /app/
COPY --chown=1001:0 src /app/src
RUN pip install --no-cache-dir --constraint /opt/agent-runtime/constraints.txt /app \
 && agent-runtime check --config /app/agent.yaml \
 && chmod -R g=u /app
USER 1001
ENV AGENT_CONFIG_PATH=/app/agent.yaml
# ENTRYPOINT/CMD inherited from base: agent-runtime serve
```

- `agent-runtime check` at build time means a graph that fails to import or compile never becomes an image.
- Do not copy `tests/`, `deploy/` or `.venv` into the image. `.dockerignore` covers `.venv`, `.git`, `tests`, `deploy`, `ci`, `__pycache__`, `*.pyc` and `.env*`.

### 3.4 `src/example_agent/state.py`

```python
from typing import Annotated, NotRequired, TypedDict
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    category: NotRequired[str]          # "incident" | "request" | "question"
    approved: NotRequired[bool]
```

### 3.5 `src/example_agent/config.py`

These are typed accessors over `config["configurable"]`, with defaults:

| key | type | default | meaning |
|---|---|---|---|
| `require_approval` | bool | `false` | insert the human approval step before replying |
| `reply_style` | str | `"concise"` | `concise` or `detailed` |

```python
def get_settings(config: RunnableConfig) -> AgentSettings: ...   # pydantic model, ignores unknown keys
```

### 3.6 `src/example_agent/llm.py`

```python
@functools.cache
def get_chat_model() -> BaseChatModel | None:
    """Return ChatOpenAI against the internal OpenAI-compatible gateway when
    OPENAI_BASE_URL and LLM_MODEL are set; otherwise None (offline mode)."""
```

- Read `OPENAI_BASE_URL`, `OPENAI_API_KEY` and `LLM_MODEL` lazily, at call time and never at import.
- Nodes must work in offline mode (`None`) with deterministic rule-based logic, so tests, `agent-runtime check` and local kind runs need no LLM.

### 3.7 `src/example_agent/nodes.py`

| node | behavior |
|---|---|
| `classify` | Emit `get_stream_writer()({"stage": "classify"})`. With an LLM, ask it to return one of the three categories. Offline: keyword rules (`down`, `error`, `outage` → incident; `please`, `need`, `request` → request; otherwise question). Return `{"category": ...}`. |
| `approve` | Only reached when `require_approval` is true. `decision = interrupt({"category": state["category"], "question": "Send reply?"})`; expects `{"approved": bool}`. Return `{"approved": decision["approved"]}`. |
| `respond` | Emit `{"stage": "respond"}`. If `approved is False`, append `AIMessage("Okay, I won't send a reply.")`. Otherwise build a reply (LLM or template string by category and `reply_style`). Return `{"messages": [AIMessage(...)]}`. |

Nodes take `(state: State, config: RunnableConfig)`. Use `async def` for nodes that do I/O.

### 3.8 `src/example_agent/graph.py`

```python
def build() -> StateGraph:
    g = StateGraph(State)
    g.add_node("classify", classify)
    g.add_node("approve", approve)
    g.add_node("respond", respond)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", route_after_classify, ["approve", "respond"])
    g.add_edge("approve", "respond")
    g.add_edge("respond", END)
    return g          # NOT compiled
```

`route_after_classify(state, config)` returns `"approve"` when `get_settings(config).require_approval` is true, and `"respond"` otherwise.

### 3.9 Tests

- **`tests/conftest.py`**: a fixture `graph` = `build().compile(checkpointer=InMemorySaver())` and a helper `cfg(thread_id, **configurable)`. Ensure `OPENAI_BASE_URL` is unset (offline mode) with `monkeypatch`.
- **`tests/test_graph.py`**:
  - For each category keyword, invoke and assert `category` and that the last message is an `AIMessage`.
  - `reply_style=detailed` produces a longer reply.
  - Invoking twice on the same thread keeps the message history (4 messages).
- **`tests/test_hitl.py`**:
  - With `require_approval=True`, the first invoke stops at `approve`: `graph.get_state(cfg).next == ("approve",)` and the interrupt value has `category`.
  - Resume with `Command(resume={"approved": True})`: the final reply is sent.
  - Resume on a fresh thread with `{"approved": False}`: the refusal message is appended.
- **`tests/test_contract.py`**:
  - `subprocess.run(["agent-runtime", "check", "--config", "agent.yaml", "--sample-input", "tests/fixtures/sample_input.json"])` exits 0.
  - `agent.yaml` validates with `agent_contracts.spec.load_spec`.
  - `pyproject.toml` version equals `agent.yaml` version.
  - `build()` returns a `StateGraph`, not a compiled graph.
  - Every value in a full run's final state passes `agent_runtime.serialization.to_jsonable` without the `__type__` fallback.
- **`tests/fixtures/sample_input.json`**: `{"messages": [{"type": "human", "content": "the payment service is down"}]}`

### 3.10 `deploy/values.yaml` and `deploy/values-local.yaml`

These follow the platform's `charts/agent` values contract (platform guide §11.4). `graphId`, `version`, `image.tag` and `concurrency` are set by the Makefile/CI from `agent.yaml`.

```yaml
# deploy/values.yaml
image:
  repository: example-agent          # CI overrides with <registry>/<team>/example-agent
runTimeoutSeconds: 300
resources:
  requests: {cpu: 250m, memory: 512Mi}
  limits:   {cpu: "1",  memory: 1Gi}
env:
  LLM_MODEL: ""                       # e.g. the internal gateway's model name
  OPENAI_BASE_URL: ""
secretEnv: []                         # e.g. [llm-credentials] -> provides OPENAI_API_KEY
keda:
  enabled: true
  minReplicas: 1
  maxReplicas: 5
networkPolicy:
  enabled: true
  extraEgress: []                     # add LLM gateway / data source egress here
```

```yaml
# deploy/values-local.yaml
image:
  pullPolicy: IfNotPresent
promoteOnStart: true
logLevel: DEBUG
database:
  create: true
  url: postgresql://agents:agents@postgres.agent-platform.svc.cluster.local:5432/agents?sslmode=disable
keda:
  minReplicas: 1
  maxReplicas: 3
```

### 3.11 `scripts/`

- **`spec.py <field>`** prints one field of `agent.yaml` (`graph_id`, `version`, `concurrency`, `owner`) using PyYAML. Exit 1 if the field is missing.
- **`rename.py <graph-id> [--package <py_name>] [--owner <team>]`**:
  - Validates `graph-id` against the platform regex.
  - Rewrites `agent.yaml` (`graph_id`, `owner`, `entrypoint`, `version: 0.1.0`), `pyproject.toml` (name, package path), the `src/example_agent` directory name and every import, `deploy/values.yaml` `image.repository`, and the README title.
  - Idempotent: refuses to run if the target package already exists.
  - Prints the next steps.
- **`smoke.py --url --api-key [--assistant <graph_id>] [--approval]`** uses `langgraph_sdk.get_client`:
  1. `assistants.search()` contains the graph id.
  2. `threads.create()`.
  3. `runs.stream(thread_id, assistant_id=<graph_id>, input=sample, stream_mode=["values","custom"])`. Print each event. Assert at least one `values` and one `custom` event, and a final AI message.
  4. `threads.get_state()` equals the last values event.
  5. With `--approval`: run with `config={"configurable":{"require_approval": True}}`, assert the thread status is `interrupted` and the state has an interrupt, resume with `command={"resume":{"approved": True}}`, assert the reply.
  6. Exit non-zero on any failure.

### 3.12 `AGENTS.md`

Contents for coding agents working inside a use-case repo:

1. The 12 rules from §1.1, verbatim.
2. **Where to edit:** `src/`, `tests/`, `agent.yaml`, `deploy/values*.yaml`, and dependencies in `pyproject.toml`. Do not edit `Dockerfile`, `Makefile`, `ci/` or `scripts/` unless asked.
3. **Before every commit:** `make lint test check`.
4. **When adding a node:** add a unit test, make external side effects idempotent, and keep the state change JSON-friendly.
5. **When changing the state schema:** decide whether the change is breaking. If it is, bump the minor version and note it in `CHANGELOG.md`.
6. **Never** add code that compiles the graph in `build()`, opens DB connections, or reads secrets at import time.

### 3.13 `README.md` (human-facing)

Sections:

- What this agent does
- Configurable keys (table)
- Interrupt payload and resume shape
- Local development (§5)
- Release process (§6)
- How to switch the dependency source to the internal index
- Troubleshooting:
  - `check` fails at build: usually an import side effect or a compiled graph.
  - Pod CrashLoop with "owner mismatch": the graph id is taken by another team.
  - Run stays `pending`: no pod for that version, or the version is retired.

---

## 4. `Makefile`

```make
GRAPH_ID     := $(shell uv run --quiet python scripts/spec.py graph_id)
VERSION      := $(shell uv run --quiet python scripts/spec.py version)
CONCURRENCY  := $(shell uv run --quiet python scripts/spec.py concurrency)
VERSION_SLUG := $(subst .,-,$(VERSION))
RELEASE      := $(GRAPH_ID)-$(VERSION_SLUG)
NAMESPACE    ?= agents-$(GRAPH_ID)
IMAGE_REPO   ?= $(GRAPH_ID)
BASE_IMAGE   ?= agent-runtime-base:dev
CLUSTER      ?= agents
KIND_LOAD    ?= kind load docker-image --name $(CLUSTER)
PLATFORM_CHART ?= ../agent-platform/charts/agent
GATEWAY_URL  ?= http://localhost:8000
API_KEY      ?= dev-key

dev-install:  ## venv with runtime + dev deps
	uv sync
lint:
	uv run ruff check . && uv run ruff format --check .
test:
	uv run pytest -q
check:        ## platform contract check, no DB needed
	uv run agent-runtime check --config agent.yaml --sample-input tests/fixtures/sample_input.json
run:          ## one local run, in-memory checkpointer
	uv run agent-runtime invoke --input "$$(cat tests/fixtures/sample_input.json)" --stream-mode values
chat:         ## interactive REPL incl. interrupts
	uv run agent-runtime chat
image:
	docker build --build-arg BASE_IMAGE=$(BASE_IMAGE) -t $(IMAGE_REPO):$(VERSION) .
	$(if $(KIND_LOAD),$(KIND_LOAD) $(IMAGE_REPO):$(VERSION))
deploy-local:
	helm upgrade --install $(RELEASE) $(PLATFORM_CHART) -n $(NAMESPACE) --create-namespace \
	  -f deploy/values.yaml -f deploy/values-local.yaml \
	  --set graphId=$(GRAPH_ID) --set version=$(VERSION) --set concurrency=$(CONCURRENCY) \
	  --set image.repository=$(IMAGE_REPO) --set image.tag=$(VERSION) --wait
smoke:
	uv run python scripts/smoke.py --url $(GATEWAY_URL) --api-key $(API_KEY) --assistant $(GRAPH_ID) --approval
logs:
	kubectl -n $(NAMESPACE) logs -l agent-platform/graph-id=$(GRAPH_ID) -f --max-log-requests 10
undeploy-local:
	helm uninstall $(RELEASE) -n $(NAMESPACE)
local: image deploy-local smoke   ## full loop on kind
```

When this template is vendored into `agent-platform/examples/`, the platform Makefile calls `make image deploy-local` with `BASE_IMAGE` and `KIND_LOAD` overridden. Keep those two variables overridable.

---

## 5. Local development workflow (three levels)

### L0 — pure Python, seconds per loop (no Docker, no k8s)

```
make dev-install
make test check
make run           # one-shot
make chat          # multi-turn + interrupts
```

### L1 — real platform, Runtime on the laptop

Use this to debug the Runtime integration with breakpoints.

1. The platform is running on kind (`make up` in `agent-platform`).
2. `kubectl -n agent-platform port-forward svc/postgres 5432:5432`
3. Use a **dev version** so the laptop worker does not compete with the in-cluster pods: set `agent.yaml: version: 0.1.0-dev.<yourname>` temporarily, then run

   ```
   DATABASE_URL=postgresql://agents:agents@localhost:5432/agents?sslmode=disable \
   PROMOTE_ON_START=true uv run agent-runtime serve
   ```

4. Chat through the gateway at `http://localhost:8000`. New threads bind to the promoted dev version.
5. Afterwards, revert the version and re-promote the real one: `POST /admin/graphs/<id>/promote`, or simply redeploy with `promoteOnStart: true`.

### L2 — fully in cluster

```
make local         # image -> kind load -> helm upgrade -> smoke
make logs
```

---

## 6. Release workflow (any environment)

1. Bump `version` in `agent.yaml` and `pyproject.toml`, and update `CHANGELOG.md`, noting whether the state change is breaking.
2. CI runs `lint` → `test` → `check` → `image` (build + push) → `deploy` (new Helm release `<graph_id>-<version_slug>`; the previous release stays) → `smoke` (pinned to the new version, see below) → `promote` (admin API, gated by manual approval in prod).
3. After promotion, set the previous version to `draining`.
4. When `GET /admin/agents` shows no active runs on the old version, set it to `retired` and `helm uninstall` the old release.

**Smoke test before promotion:** a thread binds to the *active* version, so test a non-promoted version through a dedicated assistant pinned to it — a platform v2 feature. In v1, run smoke after promote in non-prod environments, and keep prod promotion manual.

---

## 7. `ci/pipeline.sh`

A POSIX bash script with one function per stage, invoked as `ci/pipeline.sh <stage>`. Any CI (Jenkins, GitLab, Tekton) calls the stages in order.

| stage | does | required env |
|---|---|---|
| `lint` | `uv sync --frozen && make lint` | — |
| `test` | `make test` | — |
| `check` | `make check` | — |
| `image` | `docker build --build-arg BASE_IMAGE=$BASE_IMAGE -t $REGISTRY/$IMAGE_REPO:$VERSION . && docker push ...`. Refuse to overwrite an existing tag (immutability). | `REGISTRY`, `IMAGE_REPO`, `BASE_IMAGE` |
| `deploy` | `helm upgrade --install` as in `deploy-local`, but with `-f deploy/values.yaml -f deploy/values-$ENV.yaml` and `--set image.repository=$REGISTRY/$IMAGE_REPO` | `ENV`, `KUBE_CONTEXT`, `PLATFORM_CHART` (path or OCI ref) |
| `smoke` | `python scripts/smoke.py` | `GATEWAY_URL`, `GATEWAY_API_KEY` |
| `promote` | `curl -fsS -X POST -H "Authorization: Bearer $ADMIN_TOKEN" $GATEWAY_URL/admin/graphs/$GRAPH_ID/promote -d '{"version":"'$VERSION'"}'` | `ADMIN_TOKEN` |

The script must `set -euo pipefail`, print each command, and read `GRAPH_ID` and `VERSION` via `scripts/spec.py`.

---

## 8. Platform touchpoints (summary of how this repo connects to the platform)

| Touchpoint | Mechanism |
|---|---|
| Build | `FROM agent-runtime-base:<tag>` and `pip install --constraint /opt/agent-runtime/constraints.txt` |
| Validate | `agent-runtime check` (in tests, `make check` and the Docker build) |
| Deploy | `helm upgrade --install <graph_id>-<version_slug> charts/agent` with values from §3.10 |
| Register | Automatic: the Runtime upserts `platform.graphs`, `platform.agents` and `platform.assistants` on startup |
| Serve | Automatic: the Runtime claims runs from `platform.runs` and writes `run_events` and `thread_state` |
| Call | Clients use the gateway with `assistant_id = <graph_id>` |
| Promote / retire | Gateway admin API |

The repo never talks to the Gateway at runtime, and the Gateway never imports this repo.

---

## 9. Template acceptance criteria

- `make dev-install lint test check run` passes on a fresh clone next to `agent-platform`, with no network access beyond package install and no LLM.
- `make chat` demonstrates the approval interrupt when started with `require_approval` (support `agent-runtime chat --configurable '{"require_approval": true}'`, or document the equivalent).
- `make local` on a kind cluster built with the platform's `make up` deploys `example-agent`, and `make smoke` passes, including `--approval`.
- `scripts/rename.py ticket-helper --owner team-a` produces a repo where every target above passes under the new name.
- Breaking the contract is caught:
  - Returning a compiled graph from `build()` fails `make check` and the Docker build.
  - Putting a non-serializable object in state fails `make test`.
  - Reading an env var at import time and raising when it is missing fails the Docker build.

---

## 10. Things to avoid (common mistakes the coding agent should not make)

- Calling `build().compile(...)` inside `graph.py`, or exporting a module-level compiled `graph`.
- Creating `ChatOpenAI(...)` at module import.
- Storing a client, cursor or DataFrame in state, or storing large blobs (more than a few hundred KB). Store a reference (id or URL) instead.
- Adding `langgraph==x.y.z` or other pins that conflict with the base image's constraints.
- Adding FastAPI routes, health servers or Kubernetes manifests to the use-case repo. The platform provides all of them.
- Using stream mode `messages` or relying on token streaming.

---

## 11. Milestones

| M | Scope | Acceptance |
|---|---|---|
| T1 | `agent.yaml`, `pyproject.toml`, the `src/example_agent` package, unit tests (`test_graph`, `test_hitl`) | `make test` green offline |
| T2 | `scripts/spec.py`, `test_contract.py`, `make check`, `make run`, `make chat` | all green against the local `agent-runtime` |
| T3 | `Dockerfile`, `.dockerignore`, `deploy/values*.yaml`, `make image deploy-local` | pod Ready on kind; `platform.agents` row present |
| T4 | `scripts/smoke.py`, `make smoke`, `make local` | smoke incl. `--approval` passes through the gateway |
| T5 | `scripts/rename.py`, `ci/pipeline.sh`, `AGENTS.md`, `README.md`, `CHANGELOG.md` | rename flow passes §9; pipeline stages runnable locally (with `REGISTRY` pointing to a local registry or skipped push) |
