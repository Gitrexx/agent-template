# Deviations from `TEMPLATE_GUIDE.md`

## Verification status

The template was first written (2026-12-19) while `agent-platform` was still empty. It was then
re-checked against the platform at commit `17d74db`.

**Verified against the real platform:**

- `make dev-install lint test check run`: all green. All 27 tests pass; none skip.
- `agent-runtime invoke --configurable '{"require_approval": true}' --resume ...` and
  `agent-runtime chat --configurable ...`: the interrupt and resume flow works.
- Returning a compiled graph from `build()` fails `make check`.
- `helm lint` and `helm template` of `charts/agent` with `deploy/values.yaml` and
  `deploy/values-local.yaml` both succeed.
- The guessed APIs match the platform code: `agent_contracts.spec.load_spec(path)`, the
  `{"__type__": ...}` fallback of `agent_runtime.serialization.to_jsonable`, and the CLI flags.
- `uv.lock` is committed. It was generated against the sibling `../agent-platform` checkout.

**Earlier checks:**

- `scripts/rename.py ticket-helper --owner team-a`: lint and tests pass under the new name, and a
  second run is refused.
- `scripts/smoke.py --approval` passes against `langgraph dev` (langgraph-api 0.20.4), which was
  used in place of the gateway.
- `ci/pipeline.sh` stages validate their env, mask secrets, and fail non-zero.

**Still not verified** (needs Docker, kind and a running platform): the Docker build, and
milestones T3 and T4 (`make image deploy-local smoke`, or `make local`), including the smoke test
through the real gateway.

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
