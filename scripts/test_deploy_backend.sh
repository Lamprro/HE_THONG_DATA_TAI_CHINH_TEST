#!/usr/bin/env bash
# Offline test: all git/docker commands are fake and no server is contacted.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin" "$scratch/config"
touch "$scratch/config/.env"
printf 'LOCAL_AI_SERVICE_TOKEN=fixture\n' > "$scratch/config/.env.local-ai"
export GITHUB_SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export DEPLOY_CONFIG_DIR="$scratch/config"
export PATH="$scratch/bin:$PATH"
export STATE="$scratch/state"
export LOG="$scratch/log"
cat > "$scratch/bin/git" <<'GIT'
#!/usr/bin/env bash
case "$1" in
  rev-parse) printf '%s\n' "$GITHUB_SHA";;
  ls-remote)
    echo remote >> "$LOG"
    if [ "$CASE" = remote_fail ]; then exit 2; fi
    if [ "$CASE" = stale ]; then
      printf '%s\trefs/heads/main\n' bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    else
      printf '%s\trefs/heads/main\n' "$GITHUB_SHA"
    fi;;
  *) exit 99;;
esac
GIT
cat > "$scratch/bin/docker" <<'DOCKER'
#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  compose)
    shift
    while [[ "$1" = --* ]]; do shift 2; done
    case "$1" in
      ps)
        service="${@: -1}"
        if [ "$CASE" = first ] && [ "$(cat "$STATE")" = old ]; then exit 0; fi
        printf '%s\n' "$service";;
      build)
        echo build >> "$LOG"
        test "$CASE" != build_fail;;
      up)
        echo "up:$PYTHON_IMAGE_TAG:$LOCAL_AI_IMAGE_TAG" >> "$LOG"
        if [ "$PYTHON_IMAGE_TAG" = rollback ]; then
          test "$CASE" != rollback_fail
          echo old > "$STATE"
        else
          echo new > "$STATE"
          test "$CASE" != up_fail
        fi;;
      exec)
        service="$3"
        if [ "$service" = financial-data-python ] && [ "$PYTHON_IMAGE_TAG" != rollback ] &&
           [[ "$CASE" = revision_bad || "$CASE" = rollback_fail || "$CASE" = first ]]; then
          exit 1
        fi
        echo "exec:$service:$PYTHON_IMAGE_TAG" >> "$LOG";;
      *) exit 99;;
    esac;;
  inspect)
    service="${@: -1}"
    format="$3"
    state=$(cat "$STATE")
    if [[ "$CASE" == oci* && "$service" == local-ai-service ]]; then
      case "$format" in
        '{{.Image}}') printf 'config:%s:%s\n' "$state" "$service";;
        *ImageManifestDescriptor*)
          if [ "$CASE" = oci_missing ]; then exit 1; fi
          if [ "$state" = old ]; then
            printf 'sha256:%064d\n' 1
          elif [ "$CASE" = oci_candidate_wrong ]; then
            printf 'sha256:%064d\n' 9
          else
            printf 'sha256:%064d\n' 2
          fi;;
        '{{.Config.Image}}') printf 'financial-data-python-local-ai-service:latest\n';;
        *) exit 99;;
      esac
    else
      case "$format" in
        '{{.Image}}') printf '%s:%s\n' "$state" "$service";;
        *ImageManifestDescriptor*) exit 1;;
        *) exit 99;;
      esac
    fi;;
  image)
    case "$2" in
      tag) echo "tag:$3:$4" >> "$LOG";;
      inspect)
        ref="${@: -1}"
        if [[ "$3" == --platform ]]; then
          if [[ "$CASE" == oci* && "$ref" == financial-data-python-local-ai-service:* ]]; then
            case "$ref" in
              *:latest)
                if [ "$CASE" = oci_wrong ]; then printf 'sha256:%064d\n' 9
                else printf 'sha256:%064d\n' 1; fi;;
              *:rollback) printf 'sha256:%064d\n' 1;;
              *) printf 'sha256:%064d\n' 2;;
            esac
          else exit 1; fi
        else
          case "$ref" in
            config:*) exit 1;;
            old:*) printf '%s\n' "$ref";;
            financial-data-python-financial-data-python:rollback) printf 'old:financial-data-python\n';;
            financial-data-python-financial-data-python:*) printf 'new:financial-data-python\n';;
            financial-data-python-local-ai-service:rollback|financial-data-python-local-ai-service:latest)
              if [[ "$CASE" == oci* ]]; then printf 'index:old:local-ai-service\n'
              else printf 'old:local-ai-service\n'; fi;;
            financial-data-python-local-ai-service:*)
              if [[ "$CASE" == oci* ]]; then printf 'index:new:local-ai-service\n'
              else printf 'new:local-ai-service\n'; fi;;
            *) exit 99;;
          esac
        fi;;
      *) exit 99;;
    esac;;
  *) exit 99;;
esac
DOCKER
chmod +x "$scratch/bin/git" "$scratch/bin/docker"
test "$(command -v git)" = "$scratch/bin/git"
test "$(command -v docker)" = "$scratch/bin/docker"

run_case() {
  export CASE="$1"
  expected=$2
  echo old > "$STATE"
  : > "$LOG"
  status=0
  bash "$root/scripts/deploy_backend.sh" > "$scratch/output" 2>&1 || status=$?
  if [ "$status" != "$expected" ]; then cat "$scratch/output"; exit 1; fi
  case "$CASE" in
    success)
      test "$(cat "$STATE")" = new
      test "$(grep -c '^up:' "$LOG")" = 1
      grep -q '^exec:local-ai-service:' "$LOG"
      grep -q '^tag:old:financial-data-python:' "$LOG"
      grep -q '^tag:old:local-ai-service:' "$LOG";;
    oci_success)
      test "$(cat "$STATE")" = new
      grep -q '^tag:financial-data-python-local-ai-service:latest:financial-data-python-local-ai-service:rollback$' "$LOG"
      grep -q '^exec:local-ai-service:' "$LOG";;
    oci_wrong|oci_missing)
      test "$(cat "$STATE")" = old
      ! grep -q '^up:' "$LOG"
      ! grep -q '^build$' "$LOG"
      grep -q 'Cannot preserve the previous Local AI image' "$scratch/output";;
    stale|remote_fail|build_fail)
      test "$(cat "$STATE")" = old
      ! grep -q '^up:' "$LOG";;
    revision_bad|up_fail|oci_candidate_wrong)
      test "$(cat "$STATE")" = old
      grep -q '^up:rollback:rollback$' "$LOG"
      grep -q 'Previous container images restored and checked' "$scratch/output";;
    rollback_fail)
      grep -q 'Rollback failed; operator intervention required' "$scratch/output";;
    first)
      ! grep -q '^up:rollback:rollback$' "$LOG"
      grep -q 'No complete previous image pair' "$scratch/output";;
  esac
  if grep -q '^up:' "$LOG"; then
    test "$(sed -n '/^build$/=' "$LOG")" -lt "$(sed -n '/^remote$/=' "$LOG")"
    test "$(sed -n '/^remote$/=' "$LOG")" -lt "$(sed -n '/^up:/=' "$LOG" | head -1)"
  fi
  echo "PASS: $CASE"
}
run_case success 0
run_case stale 0
run_case remote_fail 2
run_case build_fail 1
run_case revision_bad 1
run_case up_fail 1
run_case rollback_fail 1
run_case first 1
run_case oci_success 0
run_case oci_wrong 1
run_case oci_missing 1
run_case oci_candidate_wrong 1
