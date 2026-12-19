# Deviations from `TEMPLATE_GUIDE.md`

## Not yet verified against the platform

When this template was implemented (2026-12-19), the `agent-platform` repository was still empty:
there was no `agent-runtime` or `agent-contracts` package, no `agent-runtime-base` image and no
`charts/agent` chart. As a result:

- **`uv.lock` is not committed.** uv cannot lock while the `tool.uv.sources` path dependencies
  (`../agent-platform/packages/*`) are missing. Once the platform checkout exists next to this
  repo, run `uv lock` and commit `uv.lock`. `ci/pipeline.sh lint` uses `uv sync --frozen`, which
  needs the lockfile.
- **Not run yet:** `make check`, `make run`, `make chat` / `make chat-approval`, the Docker build,
  and milestones T3 and T4 on kind (`make image deploy-local smoke`).
- **Assumed platform APIs.** Check these once the platform exists:
  - `agent_contracts.spec.load_spec(path)` takes the path of `agent.yaml`.
  - `agent_runtime.serialization.to_jsonable(state)`: "no `__type__` fallback" is taken to mean
    that no dict in the output has a `__type__` key.
  - `agent-runtime chat --configurable '<json>'`, used by `make chat-approval`.
  - `agent-runtime check --sample-input` and `agent-runtime invoke --input --stream-mode`, as
    written in the guide.
- **Contract tests that need the platform are skipped when it is missing**
  (`test_agent_yaml_validates_with_platform_spec`,
  `test_final_state_serializes_with_platform_serializer`, `test_agent_runtime_check`).
  `make check` and the Docker build call `agent-runtime check` unconditionally, so CI still fails
  if the platform tooling is absent.

What *was* verified, with langgraph 1.3.5, langchain-core 1.9.5, langchain-openai 1.8.11 and
langgraph-sdk 0.4.17 (no LangGraph API changes were needed):

- `make dev-install lint test` passes, using empty stand-in packages for the two path
  dependencies.
- The three "breaking the contract is caught" cases in §9 make `make test` fail.
- `scripts/rename.py ticket-helper --owner team-a`: lint and tests pass under the new name, and a
  second run is refused.
- `scripts/smoke.py --approval` passes against `langgraph dev` (langgraph-api 0.20.4), which
  serves the same API as the gateway, used here in its place.
- `ci/pipeline.sh` stages validate their env, mask secrets in the printed commands, and fail
  non-zero.

## Intentional changes

- **`State.approved` is `bool | None`, and `classify` resets it to `None` on every turn.** With a
  plain `bool` (§3.4), a refusal on one turn would persist in the thread's state, so every later
  turn on that thread would also answer "Okay, I won't send a reply.". `State.category` is a
  `Literal` of the three categories instead of `str`. Neither change is breaking for new threads.
- **The approval step fails closed.** A resume value other than `{"approved": <bool>}` (or a bare
  bool) is treated as `approved: false`.
- **Offline keyword rules match whole words**, so `download` is not an incident.
- **Extra tests:**
  - A local JSON-friendliness check of the final state, for every graph path. It runs without the
    platform, so a non-serializable value in state still fails `make test`.
  - Importing the entrypoint succeeds with no `OPENAI_*`/`LLM_*`/`DATABASE_*` env and does not
    import `langchain_openai`.
  - The LLM path, using a fake chat model.
  - `custom` progress events.
  - A refusal does not leak into the next turn.
- **`pyproject.toml`:**
  - `pyyaml` added to the dev group (used by `scripts/` and the tests).
  - ruff configuration added; `docs/` is excluded so this guide stays verbatim.
  - `asyncio_default_fixture_loop_scope` set.
- **`Makefile`:** extra `help`, `format` and `chat-approval` targets, and a `SAMPLE_INPUT`
  variable. The default goal is `help`.
- **`ci/pipeline.sh` options:**
  - `PYTHON` overrides the Python launcher (default `uv run --quiet python`).
  - `SKIP_PUSH=1` builds the image without pushing it.
  - `SMOKE_APPROVAL=0` skips the approval flow.
  - `PLATFORM_CHART_VERSION` is used for an OCI chart.
  - `HELM_TIMEOUT` sets the Helm timeout.
  - `deploy` also requires `REGISTRY` and `IMAGE_REPO`, which it needs for `image.repository`.
- **`scripts/rename.py`:**
  - Reads the current names from `agent.yaml`, so it also works on a repo that was already
    renamed.
  - Also rewrites `AGENTS.md`, resets `CHANGELOG.md` and the `pyproject.toml` version, and
    removes `__pycache__` before moving the package.
- **`.dockerignore`** also excludes `docs` and the tool caches.
