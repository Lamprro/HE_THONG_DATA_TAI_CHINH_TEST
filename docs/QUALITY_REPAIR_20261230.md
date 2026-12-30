# Python provider current-system repair handoff — 2026-12-30

Baseline: clean main 71881323ca4a8878fea2e62d8b2b4d97b491f47d. Python source service is stateless; Java owns durable refresh, quality gates, canonical data persistence, audit. Local AI serves packaged research models separately. No business DB mutations or actual third-party/paid API requests were made.

## Scoped fixes

- `app/api/v1/proxy.py`: use resolved normalized provider code for official IR GET/HEAD-only check and EIB TLS context. Reject case/space variants of write methods before opening upstream transport. Request and response connection-token filtering handles repeated Connection headers; responses strip sensitive Authorization, Cookie and Set-Cookie and all Connection-nominated/hop-by-hop names. Preserve actual byte content, 206 Content-Range, Content-Type, valid Content-Length and ETag. No general provider routing or payload changes.
- `app/core/market_normalization.py` and normalized equity routers `app/api/v1/{cafef,vndirect,vnstock}.py`: historical daily responses reject missing/malformed canonical day, out-of-request-window day and duplicate day. Keep empty histories empty (no fabricated data). Keep existing quote missing-trading-date warning semantics. Negative optional adjusted/reference/ceiling/floor prices, foreign and put-through volumes/values rejected along with existing invalid OHLC checks. Raw source_record and established scaling units preserved.
- `app/providers/vndirect_provider.py` / `cafef_provider.py`: fail on advertised incomplete or inconsistent pagination instead of returning partial success, validate integer metadata and bounded pages. CafeF validates declared row count, no longer silently drops duplicate observations before daily contract validation. VNDirect continues accepting page-count metadata only on first page, and bounded fallback if omitted. Actual vendor source coverage/count conventions need separate live acceptance.

## Isolated checks

- At baseline: 74 provider unittests passed with external socket connections blocked (Windows asyncio loopback socketpair allowed). First stricter harness blocked Windows internal socketpair and was corrected; not counted as code failure.
- After repair: 81 provider unittests passed (1.272s), same guards and existing Python 3.13 user venv. Added regressions: raw normalized IR case/whitespace methods and mocked no-upstream proof, EIB normalized TLS and sanitized response headers/206 PDF preservation, three normalized equity route positive/negative date cases, negative adjusted/put-through/foreign values, VNDirect/CafeF incomplete and valid multi-page and malformed count transport mocks. All tests use mocked external providers; this is not proof of production provider availability. Windows has only Python 3.13; Docker/runtime is pinned to 3.12, not validated here.
- Local AI: 33 passed of 34 selected non-heavy tests (1 conditional report-script skip), three heavy rank-v3 evidence training tests explicitly excluded. Used existing Local AI venv, temporary SQLite store, unavailable DB properties path, explicit psycopg2 connect block and external socket guard. Actual frozen package FPT inference exercised all nine task outputs and artifact hashes; no new model training, live DB or live provider. No Local AI code edits.
- Existing warnings: FastAPI duplicate OpenAPI operation ID on multimethod proxy; Starlette TestClient deprecation. Neither fails suite. Independent QA should reproduce with its own environment and production-equivalent Python 3.12 before release.

## Other observations (not changed)

- Model artifact output, API response and version lineage do not establish forecast accuracy. Checked-in rank/market packages are research-only; prior forward log has no clean realized periods, and source historical publication/revision availability, survivorship and corporate-action treatment remain limitations. Do not advertise verified predictive returns or accuracy from unit tests.
- Auto-provider source configuration, credentials, quotas, source availability, actual Java/FastAPI/Local AI integration and deployment health require separate acceptance. No credentials read or changed, no external request, commit/push or deployment.

## Follow-up independent QA replay

VNDirect later-page explicit totalPages contradictions (2→3, 2→1, noninteger and boolean) are now rejected instead of truncating; a missing later-page totalPages remains accepted. Fresh guarded provider run: 82/82 passed, 0.981 s, Python 3.13.15 local. Dev evidence only; independent QA replay pending.
