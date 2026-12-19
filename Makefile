# agent.yaml is the single source of truth for graph_id / version / concurrency.
GRAPH_ID     := $(shell uv run --quiet python scripts/spec.py graph_id)
VERSION      := $(shell uv run --quiet python scripts/spec.py version)
CONCURRENCY  := $(shell uv run --quiet python scripts/spec.py concurrency)
VERSION_SLUG := $(subst .,-,$(VERSION))
RELEASE      := $(GRAPH_ID)-$(VERSION_SLUG)
NAMESPACE    ?= agents-$(GRAPH_ID)
IMAGE_REPO   ?= $(GRAPH_ID)
# BASE_IMAGE and KIND_LOAD are overridden when this repo is vendored into agent-platform/examples/.
BASE_IMAGE   ?= agent-runtime-base:dev
CLUSTER      ?= agents
KIND_LOAD    ?= kind load docker-image --name $(CLUSTER)
PLATFORM_CHART ?= ../agent-platform/charts/agent
GATEWAY_URL  ?= http://localhost:8000
API_KEY      ?= dev-key
SAMPLE_INPUT ?= tests/fixtures/sample_input.json

.DEFAULT_GOAL := help
.PHONY: help dev-install lint format test check run chat chat-approval image deploy-local \
        smoke logs undeploy-local local

help:         ## list targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

dev-install:  ## venv with runtime + dev deps
	uv sync

lint:         ## ruff lint + format check
	uv run ruff check . && uv run ruff format --check .

format:       ## apply ruff fixes and formatting
	uv run ruff check --fix . && uv run ruff format .

test:         ## unit + contract tests (offline)
	uv run pytest -q

check:        ## platform contract check, no DB needed
	uv run agent-runtime check --config agent.yaml --sample-input $(SAMPLE_INPUT)

run:          ## one local run, in-memory checkpointer
	uv run agent-runtime invoke --input "$$(cat $(SAMPLE_INPUT))" --stream-mode values

chat:         ## interactive REPL incl. interrupts
	uv run agent-runtime chat

chat-approval: ## REPL with the approval step enabled
	uv run agent-runtime chat --configurable '{"require_approval": true}'

image:        ## build the image (and load it into kind unless KIND_LOAD is empty)
	docker build --build-arg BASE_IMAGE=$(BASE_IMAGE) -t $(IMAGE_REPO):$(VERSION) .
	$(if $(KIND_LOAD),$(KIND_LOAD) $(IMAGE_REPO):$(VERSION))

deploy-local: ## helm install this version into the kind cluster
	helm upgrade --install $(RELEASE) $(PLATFORM_CHART) -n $(NAMESPACE) --create-namespace \
	  -f deploy/values.yaml -f deploy/values-local.yaml \
	  --set graphId=$(GRAPH_ID) --set version=$(VERSION) --set concurrency=$(CONCURRENCY) \
	  --set image.repository=$(IMAGE_REPO) --set image.tag=$(VERSION) --wait

smoke:        ## e2e through the gateway, incl. the approval flow
	uv run python scripts/smoke.py --url $(GATEWAY_URL) --api-key $(API_KEY) --assistant $(GRAPH_ID) --approval

logs:         ## follow the agent pods' logs
	kubectl -n $(NAMESPACE) logs -l agent-platform/graph-id=$(GRAPH_ID) -f --max-log-requests 10

undeploy-local: ## uninstall this version's release
	helm uninstall $(RELEASE) -n $(NAMESPACE)

local: image deploy-local smoke   ## full loop on kind
