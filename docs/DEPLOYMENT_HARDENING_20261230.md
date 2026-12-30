# Python deployment hardening (2026-12-30)

Scope: existing self-hosted Linux runner and Docker Compose project `financial-data-python`. No server workflow was run as part of this change.

## Workflow and verification

- `.github/workflows/deploy-backend.yml` still requires reusable tests and runs only for main; job group `python-deploy` serializes deploy jobs without cancelling an active deployment. A 30-minute job timeout bounds execution.
- `scripts/deploy_backend.sh` validates the checked-out SHA, uses the existing /home/mai-van-nam/app-config env files, preserves the Local AI token generation mechanism without printing the token, and records the deployed containers' actual image IDs. Both previous images are tagged `:rollback` before building. Only the two existing Compose services are built; SHA-specific tags avoid replacing a mutable latest tag during a stale build.
- Remote main is checked **after** build, immediately before the deployment command. A superseded run exits without recreating containers; a failed remote lookup is a failed workflow. A push can still occur during deployment; the check is not a distributed lock against external pushes or manual Docker operations.
- Candidate startup uses `up -d --no-build --pull never --wait --wait-timeout 180`. The script confirms candidate image IDs on both service containers. Python local HTTP health must return `status=ok` and the externally passed expected SHA in `build_commit`. Local AI checks `status=UP` and the existing read-only database `select 1`. Local AI health does not expose a commit; image ID is verified instead.
- Both earlier images are restored automatically on startup/verification failure if both existed; their IDs and health are verified. The original deploy still exits unsuccessfully. With no complete previous image pair, or failed rollback, the workflow reports operator intervention required. Rollback is an **image** rollback, not a schema, environment, or data rollback. Existing persistent volumes and the current environment configuration are retained; no volume deletion or DB restore is performed.
- Existing manual Compose use remains compatible via the default `:latest` tags. SHA-tagged images and rollback tags are retained; no indiscriminate image pruning is done. Operators must monitor disk capacity, retain at least the running and known-good image IDs, and separately authorize cleanup of unused images.
- A deployment runner should allow the normal git checkout origin lookup and protect its configuration files and Docker access. This job does not alter production credentials, provider configuration, or database data.

## Reproducible local offline check

```sh
bash -n scripts/deploy_backend.sh
bash -n scripts/test_deploy_backend.sh
bash scripts/test_deploy_backend.sh
```

The last command uses temporary synthetic configuration and fake Git/Docker executables on PATH, checks that build precedes latest-main check and start, checks recovery/error decisions, and executes eight scenarios: successful deployment, stale SHA, unavailable remote, failed build, wrong revision, failed start, failed rollback and first deployment without a prior pair. It is called from the reusable Python tests job, not from deployment.

Results recorded on Windows Git Bash: 8/8 scenarios passed and both scripts syntax checked. Compose/workflow YAML parse and static structure checking are separately documented by the agent. This is not Docker engine execution; no real image build, external provider request, database mutation, runner invocation or server deployment was attempted. Production validation must still be performed by authorized deployment on the server with its real configuration, GitHub Actions logs and running container health/commit evidence.

## OCI image identity follow-up

On Docker 29.7.2 the image ID in the Local AI container can refer to an uninspectable config ID, while the named OCI index still contains its image manifest. The deploy script first tries the exact image ID. If that fails, it only preserves the container's configured image reference when the container's manifest digest exactly matches the image inspected for the runner platform (default linux/amd64). It checks the preserved rollback tag before building and before rollback; candidate verification uses the captured image identity and manifest, with manifest equality taking precedence where both are available. A missing or mismatched manifest cannot authorize fallback to a mutable tag. A classic daemon with exact inspectable image ID remains supported. The deployment halts before build/start if a previous image cannot be proven and preserved.

Four additional synthetic offline cases cover matching OCI manifests, different old manifest, missing descriptor, and wrong candidate manifest with rollback. No real Docker engine was run locally.

## Runtime revision metadata follow-up (run 16)

Server deployment run 16 reached the health gate, which correctly rejected a
candidate whose API reported self-hosted instead of the expected SHA; rollback
succeeded. The cause was a runtime APP_BUILD_COMMIT value taking precedence
over the Dockerfile ENV. The Docker build now writes a root-owned, read-only
/app/.build-commit marker before switching to appuser. Both health and
capabilities report its valid full lowercase SHA in preference to runtime
variables. A missing file preserves the original Vercel/local fallback; an
invalid or unreadable marker reports unknown, never a forged environment SHA.

Candidate deployment still checks the exact externally supplied SHA. For
rollback, the prior immutable image identity/manifest and endpoint health are
checked without comparing against a mutable runtime variable. The script does
not change server env files. No local Docker engine or server deployment was run
for this follow-up by the development agent.
