# example-agent

A LangGraph agent for the agent platform, and the **starter template** that use-case teams copy.
It is a working agent, so CI can test it as-is. To make it yours:

```
python scripts/rename.py <graph-id> --owner <team> [--package <py_name>]
uv lock && make dev-install lint test check
```

The full specification is in [`docs/TEMPLATE_GUIDE.md`](docs/TEMPLATE_GUIDE.md). Rules for coding
agents are in [`AGENTS.md`](AGENTS.md). Places where this repo differs from the guide are listed in
[`docs/DEVIATIONS.md`](docs/DEVIATIONS.md).

## What this agent does

A triage agent. For each user message it:

1. **classify**: labels the latest message `incident`, `request` or `question`. It asks the LLM
   when one is configured, and otherwise uses keyword rules (`down` / `error` / `outage` →
   incident; `please` / `need` / `request` → request; anything else → question).
2. **approve** (only with `require_approval`): pauses for a human decision.
3. **respond**: appends a reply, or `"Okay, I won't send a reply."` if the human said no.

Progress events `{"stage": "classify"}` and `{"stage": "respond"}` are emitted on the `custom`
stream mode.

The LLM is configured only through env vars, which are read lazily at the first call:

| env var | meaning |
|---|---|
| `OPENAI_BASE_URL` | internal OpenAI-compatible gateway URL. Unset = offline mode |
| `LLM_MODEL` | model name on that gateway. Unset = offline mode |
| `OPENAI_API_KEY` | gateway key, injected from a Kubernetes Secret via `deploy/values.yaml: secretEnv` |

## Configurable keys

Pass them in `config.configurable` of a run, or set them on the assistant.

| key | type | default | meaning |
|---|---|---|---|
| `require_approval` | bool | `false` | insert the human approval step before replying |
| `reply_style` | str | `"concise"` | `concise` or `detailed` |

Unknown keys are ignored.

## Interrupt payload and resume shape

With `require_approval: true` the run stops at the `approve` node and the thread becomes
`interrupted`, with this interrupt payload:

```json
{"category": "incident", "question": "Send reply?"}
```

Resume the run with:

```json
{"command": {"resume": {"approved": true}}}
```

`{"approved": false}` appends `"Okay, I won't send a reply."`. Any other resume value is treated
as `false`.

## Local development

You need the platform repo checked out next to this one (`../agent-platform`), plus `uv`. Docker,
kind and helm are needed only for L2.

### L0: pure Python, seconds per loop

```
make dev-install           # uv sync: runtime + dev deps
make lint test check
make run                   # one-shot run of tests/fixtures/sample_input.json
make chat                  # interactive REPL, incl. interrupts
make chat-approval         # same, with {"require_approval": true}
```

Everything at L0 runs offline: no LLM, no database.

### L1: real platform, Runtime on your laptop

Use this to debug the Runtime integration with breakpoints.

1. Start the platform on kind (`make up` in `agent-platform`).
2. `kubectl -n agent-platform port-forward svc/postgres 5432:5432`
3. Temporarily set a **dev version** in `agent.yaml`, so your laptop worker does not compete with
   the in-cluster pods (`version: 0.1.0-dev.<yourname>`), then run:

   ```
   DATABASE_URL=postgresql://agents:agents@localhost:5432/agents?sslmode=disable \
   PROMOTE_ON_START=true uv run agent-runtime serve
   ```

4. Chat through the gateway at `http://localhost:8000`. New threads bind to the promoted dev
   version.
5. Afterwards, revert the version and re-promote the real one with
   `POST /admin/graphs/<id>/promote`, or redeploy with `promoteOnStart: true`.

### L2: fully in cluster

```
make local                 # image -> kind load -> helm upgrade -> smoke
make logs
make undeploy-local
```

`make image` builds `FROM $(BASE_IMAGE)` (default `agent-runtime-base:dev`) and loads the image
into kind. Set `KIND_LOAD=` to skip the load.

## Release process

1. Bump `version` in `agent.yaml` **and** `pyproject.toml`, and update `CHANGELOG.md`. Say whether
   the state change is breaking; a breaking change needs at least a minor bump.
2. CI runs `ci/pipeline.sh` stages in order:

   | stage | does | required env |
   |---|---|---|
   | `lint` | `uv sync --frozen && make lint` | none |
   | `test` | `make test` | none |
   | `check` | `make check` | none |
   | `image` | build and push `$REGISTRY/$IMAGE_REPO:<version>`; refuses to overwrite a tag (`SKIP_PUSH=1` builds only) | `REGISTRY`, `IMAGE_REPO`, `BASE_IMAGE` |
   | `deploy` | new Helm release `<graph_id>-<version_slug>`; the previous one stays | `ENV`, `KUBE_CONTEXT`, `PLATFORM_CHART` (path or OCI ref; optional `PLATFORM_CHART_VERSION`) |
   | `smoke` | `scripts/smoke.py --approval` (`SMOKE_APPROVAL=0` skips the approval flow) | `GATEWAY_URL`, `GATEWAY_API_KEY` |
   | `promote` | `POST /admin/graphs/<graph_id>/promote` | `ADMIN_TOKEN` |

   `deploy` layers `deploy/values.yaml` with `deploy/values-$ENV.yaml`, so add one values file per
   environment (for example `values-dev.yaml` and `values-prod.yaml`) with that environment's
   database, secrets and egress settings.
3. After promotion, set the previous version to `draining`.
4. When `GET /admin/agents` shows no active runs on the old version, set it to `retired` and
   `helm uninstall` the old release.

**Smoke test before promotion.** A thread binds to the *active* version, so testing a version that
is not yet promoted needs an assistant pinned to it, which is a platform v2 feature. In v1, run
smoke after promote in non-prod environments, and keep prod promotion manual.

## Dependency source

`pyproject.toml` takes the platform dev packages from a sibling checkout:

```toml
[tool.uv.sources]
agent-runtime   = { path = "../agent-platform/packages/runtime",   editable = true }
agent-contracts = { path = "../agent-platform/packages/contracts", editable = true }
```

To use the company's internal package index instead (CI, or no platform checkout), replace that
block with an index and pin the runtime to the version of your base image:

```toml
[[tool.uv.index]]
name = "internal"
url = "https://<internal-index>/simple"

[tool.uv.sources]
agent-runtime   = { index = "internal" }
agent-contracts = { index = "internal" }
```

Then pin them in the `dev` group, for example `"agent-runtime==1.4.2"`, and run `uv lock`.

**The `agent-runtime` dev version must match the `BASE_IMAGE` tag**, because `make test` and
`make check` must exercise the same Runtime that serves the image. Do not pin `langgraph`,
`langchain-core`, `pydantic`, `psycopg` or `orjson`: they come from the base image's
constraints file.

## Troubleshooting

- **`check` fails at build** (`docker build` or `make check`): usually an import side effect,
  such as a client created or an env var read at module import, or `build()` returning a compiled
  graph. Reproduce with `make check` and an empty environment.
- **Pod CrashLoop with "owner mismatch"**: the graph id is already taken by another team. Pick
  another id with `scripts/rename.py`, or ask the platform team.
- **Run stays `pending`**: no pod serves that version, or the version is retired. Check
  `kubectl -n agents-<graph_id> get pods` and `GET /admin/agents`.
