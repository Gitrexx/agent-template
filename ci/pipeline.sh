#!/usr/bin/env bash
# CI-agnostic pipeline stages. Any CI (Jenkins, GitLab, Tekton, ...) calls them in order:
#
#   ci/pipeline.sh lint|test|check|image|deploy|smoke|promote
#
# graph_id and version always come from agent.yaml (via scripts/spec.py).
set -euo pipefail

cd "$(dirname "$0")/.."

# Python launcher; override (e.g. PYTHON=python3) where the CI image has no uv.
PYTHON="${PYTHON:-uv run --quiet python}"
SPEC="$PYTHON scripts/spec.py"
GRAPH_ID="$($SPEC graph_id)"
VERSION="$($SPEC version)"
CONCURRENCY="$($SPEC concurrency)"
VERSION_SLUG="${VERSION//./-}"
RELEASE="${GRAPH_ID}-${VERSION_SLUG}"
NAMESPACE="${NAMESPACE:-agents-${GRAPH_ID}}"
IMAGE_REPO="${IMAGE_REPO:-${GRAPH_ID}}"

log() { printf '\n==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
require() { for v in "$@"; do [[ -n "${!v:-}" ]] || die "$v must be set"; done; }

# Print each command (with known secrets masked), then run it.
run() {
  local printed="$*"
  local secret
  for secret in "${ADMIN_TOKEN:-}" "${GATEWAY_API_KEY:-}"; do
    [[ -n "$secret" ]] && printed="${printed//"$secret"/***}"
  done
  printf '+ %s\n' "$printed" >&2
  "$@"
}

stage_lint() {
  run uv sync --frozen
  run make lint
}

stage_test() {
  run make test
}

stage_check() {
  run make check
}

stage_image() {
  require REGISTRY IMAGE_REPO BASE_IMAGE
  local ref="${REGISTRY}/${IMAGE_REPO}:${VERSION}"
  if [[ "${SKIP_PUSH:-0}" != "1" ]] && docker manifest inspect "$ref" >/dev/null 2>&1; then
    die "$ref already exists; image tags are immutable, bump agent.yaml version"
  fi
  run docker build --build-arg "BASE_IMAGE=${BASE_IMAGE}" -t "$ref" .
  if [[ "${SKIP_PUSH:-0}" == "1" ]]; then
    log "SKIP_PUSH=1: not pushing $ref"
  else
    run docker push "$ref"
  fi
}

stage_deploy() {
  require ENV KUBE_CONTEXT PLATFORM_CHART REGISTRY IMAGE_REPO
  local env_values="deploy/values-${ENV}.yaml"
  [[ -f "$env_values" ]] || die "$env_values not found"
  local chart_version=()
  [[ -n "${PLATFORM_CHART_VERSION:-}" ]] && chart_version=(--version "$PLATFORM_CHART_VERSION")
  run helm upgrade --install "$RELEASE" "$PLATFORM_CHART" ${chart_version[@]+"${chart_version[@]}"} \
    --kube-context "$KUBE_CONTEXT" -n "$NAMESPACE" --create-namespace \
    -f deploy/values.yaml -f "$env_values" \
    --set "graphId=${GRAPH_ID}" --set "version=${VERSION}" --set "concurrency=${CONCURRENCY}" \
    --set "image.repository=${REGISTRY}/${IMAGE_REPO}" --set "image.tag=${VERSION}" \
    --wait --timeout "${HELM_TIMEOUT:-10m}"
}

stage_smoke() {
  require GATEWAY_URL GATEWAY_API_KEY
  local approval=()
  [[ "${SMOKE_APPROVAL:-1}" == "1" ]] && approval=(--approval)
  run $PYTHON scripts/smoke.py --url "$GATEWAY_URL" --api-key "$GATEWAY_API_KEY" \
    --assistant "$GRAPH_ID" ${approval[@]+"${approval[@]}"}
}

stage_promote() {
  require GATEWAY_URL ADMIN_TOKEN
  run curl -fsS -X POST \
    -H "Authorization: Bearer ${ADMIN_TOKEN}" -H "Content-Type: application/json" \
    "${GATEWAY_URL}/admin/graphs/${GRAPH_ID}/promote" \
    -d "{\"version\":\"${VERSION}\"}"
  echo
}

usage() {
  echo "usage: $0 {lint|test|check|image|deploy|smoke|promote}" >&2
  exit 2
}

[[ $# -eq 1 ]] || usage
case "$1" in
  lint | test | check | image | deploy | smoke | promote)
    log "stage $1: ${GRAPH_ID} ${VERSION}"
    "stage_$1"
    ;;
  *) usage ;;
esac
