# Local AI: credentials and market-suite operational checks

## Scope

The two different model flows must not be confused:

- Market-suite (current A06/A07): explicit bundled version `market-v2-20261023`, trained versions, nine research tasks, frozen snapshot inference and package publication. Training reads the canonical PostgreSQL snapshot through the read-only exporter. A selected package can be activated only by the administrator, and user-facing ticker visibility is a separate Java publication workflow. This does **not** depend on Local AI logging into Java as ADMIN. Models are research-only, not production eligible, and do not replace the LLM.
- Legacy cross-sectional rank pipeline: stored readiness, snapshots, rank datasets/experiments/models and `GET /api/public/rankings/active`. Zero public ranking items means no published active rank predictions; it does not establish whether the market-suite catalog or associated forecasts are available. Cached `last_readiness` is not a fresh canonical data audit.

The market-suite canonical scheduler observes the committed build watermark and may train if enabled. It does not perform manual fill or automatically publish.

## Optional manual fill

The manual fill path `POST /api/fill` with `apply=true` needs a Java ADMIN account authorized for ingestion, validation and exact-version canonical build. It logs into Java via `/api/auth/login`; data changes go through Java, not directly from Local AI. Dry-run `apply=false` requires no Java login.

Production Compose now passes these optional values from its existing private config env file:

```dotenv
LOCAL_AI_BACKEND_USERNAME=
LOCAL_AI_BACKEND_PASSWORD=
```

Leave both blank unless explicitly configuring authorized manual fill. Never commit credentials, publish expanded Compose output, place them in an image, or reuse a personal admin account without approval. Provision a dedicated authorized account only if manual fill is required. The existing `LOCAL_AI_SERVICE_TOKEN` is independent; it authenticates Java-to-LocalAI HTTP requests, not Java ADMIN login.

`GET /api/overview` now reports `backend.credentials_configured` only if both username and password are nonblank. `backend.manual_fill_status` is `DISABLED_MISSING_CREDENTIALS` or `CREDENTIALS_CONFIGURED_NOT_VERIFIED`; reachability status `UP` indicates the public Java health endpoint, not successful authentication. Applying manual fill with missing/blank credentials now returns HTTP 503 before any job is queued. If actual credentials are provided, only an authorized fill job attempts login; no secret is returned in overview. The pipeline's pre-existing optional-fill error handling remains unchanged.

## Read-only server verification endpoints

Use an existing authorized Local AI service token in the Authorization header without printing it, from the existing private service network:

- `GET /api/health` (no token needed)
- `GET /api/overview`
- `GET /api/market-suite` (catalog, version, cutoff, active flag, tasks, snapshot time)
- `GET /api/market-suite/training-history?page=0&size=10`
- `GET /api/market-suite/{version}/tasks/direction_h1` (report, feature contract, folds, eligible tickers)
- `GET /api/market-suite/{version}/events`
- `GET /api/market-suite/calls?page=0&size=10`
- `GET /api/jobs` or `GET /api/jobs/{id}`

Java admin equivalents use an already-authorized Java ADMIN session and prefix `/api/admin/local-ai` instead of `/api` for market-suite/catalog/task/history/jobs endpoints, plus `GET /api/admin/local-ai/publications?page=0&size=10` for saved ticker visibility records.

Do not mistake `GET /api/market-suite/{version}/prediction/{ticker}` for a pure read: inference writes a Local AI suite_calls audit row. Publishing, disabling, training, visibility changes and fill are mutating and are not part of this read-only check.

## Development verification

24/24 selected LocalAI tests passed (Python 3.13; existing local venv; 3.515s), including fake backend credential combinations, overview status, apply rejection before queue and dry-run acceptance. External sockets other than numeric loopback blocked, real psycopg2 connections blocked, temporary SQLite/data directory used, no real login, training, activation, provider calls or server configuration changes. Compose YAML checked statically; no Docker runtime was run locally. Independent QA/review and authorized server deployment are separate.
