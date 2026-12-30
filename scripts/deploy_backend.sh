#!/usr/bin/env bash
# Runs on the existing self-hosted Linux runner; never recreate volumes.
set -euo pipefail

: "${GITHUB_SHA:?Missing checkout revision}"
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]]
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
config=${DEPLOY_CONFIG_DIR:-/home/mai-van-nam/app-config}
token_file="$config/.env.local-ai"
if [ ! -s "$token_file" ]; then
  umask 077
  tmp=$(mktemp "$config/.local-ai-token.XXXXXX")
  trap 'rm -f "$tmp"' EXIT
  printf 'LOCAL_AI_SERVICE_TOKEN=%s\n' "$(openssl rand -hex 32)" > "$tmp"
  ln "$tmp" "$token_file" || test -s "$token_file"
  rm -f "$tmp"
  trap - EXIT
fi

export APP_BUILD_COMMIT="$GITHUB_SHA"
export PYTHON_IMAGE_TAG="$GITHUB_SHA"
export LOCAL_AI_IMAGE_TAG="$GITHUB_SHA"
compose=(docker compose --env-file "$config/.env" --env-file "$token_file" --profile local-ai)
python_service=financial-data-python
ai_service=local-ai-service
python_image=financial-data-python-financial-data-python
ai_image=financial-data-python-local-ai-service

# This runner is Linux/amd64. New Docker engines may expose an OCI index
# ID for a tagged image, a manifest ID for the selected platform, and a
# different config ID on the container. Never infer identity from a tag.
platform=${DEPLOY_PLATFORM:-linux/amd64}
container_identity() {
  local id manifest
  id=$(docker inspect --format '{{.Image}}' "$1") || return 1
  test -n "$id" || return 1
  manifest=$(docker inspect --format '{{if .ImageManifestDescriptor}}{{.ImageManifestDescriptor.digest}}{{end}}' "$1" 2>/dev/null) || manifest=
  [[ "$manifest" =~ ^sha256:[0-9a-f]{64}$ ]] || manifest=
  printf '%s|%s\n' "$id" "$manifest"
}

image_identity() {
  local id manifest
  id=$(docker image inspect --format '{{.Id}}' "$1") || return 1
  test -n "$id" || return 1
  manifest=$(docker image inspect --platform "$platform" --format '{{.Id}}' "$1" 2>/dev/null) || manifest=
  [[ "$manifest" =~ ^sha256:[0-9a-f]{64}$ ]] || manifest=
  printf '%s|%s\n' "$id" "$manifest"
}

manifests_match() {
  test -n "${1#*|}" && test "${1#*|}" = "${2#*|}"
}

identities_match() {
  local running="$1" expected="$2"
  test -n "${running%%|*}" && test -n "${expected%%|*}" || return 1
  # A reported platform manifest takes precedence over index/config ID.
  if [ -n "${running#*|}" ] && [ -n "${expected#*|}" ]; then
    manifests_match "$running" "$expected"
  else
    test "${running%%|*}" = "${expected%%|*}"
  fi
}

preserve_previous() {
  local container running source expected saved
  container=$("${compose[@]}" ps --all --quiet "$1") || return 1
  if [ -z "$container" ]; then return 0; fi
  running=$(container_identity "$container") || return 1
  source=${running%%|*}
  if expected=$(image_identity "$source" 2>/dev/null) && identities_match "$running" "$expected"; then
    :
  else
    # A config ID may not be inspectable on an OCI-index daemon. The
    # configured reference is safe ONLY after matching the exact manifest.
    source=$(docker inspect --format '{{.Config.Image}}' "$container") || return 1
    expected=$(image_identity "$source") || return 1
    if ! manifests_match "$running" "$expected"; then
      echo "Cannot prove rollback image identity for $1; deployment stopped." >&2
      return 1
    fi
  fi
  docker image tag "$source" "$2:rollback" || return 1
  saved=$(image_identity "$2:rollback") || return 1
  identities_match "$running" "$saved" || return 1
  printf '%s\n' "$saved"
}

previous_python=$(preserve_previous "$python_service" "$python_image") || {
  echo "Cannot preserve the previous Python image; no containers replaced." >&2
  exit 1
}
previous_ai=$(preserve_previous "$ai_service" "$ai_image") || {
  echo "Cannot preserve the previous Local AI image; no containers replaced." >&2
  exit 1
}

# Build both candidates while the deployed containers are still running.
"${compose[@]}" build
candidate_python=$(image_identity "$python_image:$PYTHON_IMAGE_TAG")
candidate_ai=$(image_identity "$ai_image:$LOCAL_AI_IMAGE_TAG")

# The queue may contain a superseded push or manual rerun. Fail closed if
# the remote lookup fails; skip without touching containers if main moved.
latest=$(git ls-remote --exit-code origin refs/heads/main | cut -f1)
[[ "$latest" =~ ^[0-9a-f]{40}$ ]]
if [ "$latest" != "$GITHUB_SHA" ]; then
  echo "Skipping superseded commit $GITHUB_SHA (main is $latest)."
  exit 0
fi

# Compose's healthchecks must pass and both containers must match the
# built image IDs. Local AI currently has no build_commit in its health API.
verify_service_image() {
  local container running
  container=$("${compose[@]}" ps --all --quiet "$1") || return 1
  test -n "$container" || return 1
  running=$(container_identity "$container") || return 1
  identities_match "$running" "$2"
}
verify_images() {
  verify_service_image "$python_service" "$1" &&
    verify_service_image "$ai_service" "$2"
}
# Rollback verifies the saved immutable image identity plus health, not a
# possibly stale runtime revision variable. Candidate verification below
# always compares the returned SHA with the workflow's expected revision.
verify_rollback_health() {
  "${compose[@]}" exec -T "$python_service" python -c 'import json, urllib.request; h=json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=5)); assert h.get("status") == "ok"'
}
# Expected commit supplied outside the container, to avoid trusting its env.
verify_expected_revision() {
  "${compose[@]}" exec -T "$python_service" python -c 'import json, sys, urllib.request; h=json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=5)); assert h.get("status") == "ok" and h.get("build_commit") == sys.argv[1]' "$GITHUB_SHA"
}
verify_ai() {
  "${compose[@]}" exec -T "$ai_service" python -c 'import json, urllib.request; h=json.load(urllib.request.urlopen("http://127.0.0.1:8765/api/health", timeout=5)); assert h.get("status") == "UP"; from lab.db import query; assert query("select 1 as ok")[0]["ok"] == 1'
}

if "${compose[@]}" up -d --no-build --pull never --wait --wait-timeout 180 &&
   verify_images "$candidate_python" "$candidate_ai" &&
   verify_expected_revision && verify_ai; then
  echo "Python and Local AI deployment verified: $GITHUB_SHA"
  exit 0
fi

# Do not claim a successful workflow after a failed rollout. Restore the
# exact earlier images when BOTH existed, using the same persistent volumes
# and current configuration; rollback cannot undo DB/data/config changes.
echo "Deployment verification failed." >&2
if [ -n "$previous_python" ] && [ -n "$previous_ai" ]; then
  export PYTHON_IMAGE_TAG=rollback LOCAL_AI_IMAGE_TAG=rollback
  if test "$(image_identity "$python_image:rollback")" = "$previous_python" &&
     test "$(image_identity "$ai_image:rollback")" = "$previous_ai" &&
     "${compose[@]}" up -d --no-build --pull never --wait --wait-timeout 180 &&
     verify_images "$previous_python" "$previous_ai" &&
     verify_rollback_health && verify_ai; then
    echo "Previous container images restored and checked." >&2
  else
    echo "Rollback failed; operator intervention required." >&2
  fi
else
  echo "No complete previous image pair is available; operator intervention required." >&2
fi
exit 1
