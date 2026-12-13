# Tasks: Require authentication for /metrics (#1970)

## Phase 1 — Setup and tests first

- [x] T001 [AC-1, AC-12] apps/api/tests/test_observability.py — update the three existing unauthenticated scrapes (lines 37, 54, 68) to configure a token via `monkeypatch.setattr(settings_module.settings, "metrics_token", …)` and send `Authorization: Bearer <token>`; keep all existing series/label/content-type assertions so they prove the authorized output is unchanged (red until Phase 2)
- [x] T002 [AC-2] apps/api/tests/test_observability.py — token configured, no Authorization header → 401 with `code == "unauthorized"` and no `http_requests_total` in the body
- [x] T003 [AC-3] apps/api/tests/test_observability.py — wrong bearer token → 401; correct token in different case → 401; lowercase `bearer <correct>` scheme → 200
- [x] T004 [AC-4] apps/api/tests/test_observability.py — malformed Authorization (`Token <correct>`, `Basic …`, bare `Bearer`, `Bearer ` with empty token) → 401 with no series
- [x] T005 [AC-5] apps/api/tests/test_observability.py — valid user credential (`auth_headers(await register_user(...))`, `tests/conftest.py:194,227`) presented instead of the metrics token, with a metrics token configured → 401, no series
- [x] T006 [AC-6] apps/api/tests/test_observability.py — token configured and `environment` patched to `development`: no credential and wrong credential → 401
- [x] T007 [AC-7] apps/api/tests/test_observability.py — token patched to `""` and `environment` patched to `development`: no credential → 200 with metrics body
- [x] T008 [AC-8, AC-9] apps/api/tests/test_observability.py — token `""` and `environment` patched to `production`: no credential → 404 (`code == "not_found"`, no series), and presenting any bearer credential → still 404
- [x] T009 [AC-10] apps/api/tests/test_observability.py — explicit empty-string and whitespace-only tokens behave as unset in both environments (F2 amendment to AC-10; covers T007/T008 setup deterministically rather than relying on the default), and a space-padded token is used as-is (presenting the unpadded token → 401)
- [x] T010 [AC-11] apps/api/tests/test_observability.py — `environment="production"` with a token configured: `/api/v1/healthz` without a credential → 200; `/api/v1/readyz` without a credential → 200/503 existing semantics, never 401/404
- [x] T011 [AC-4] apps/api/tests/test_observability.py — edge inputs: over-long and non-ASCII Authorization values with a token configured → 401, not 500; plus F1 parser pins: `Bearer <token> extra` → 401, duplicate Authorization headers in either order → 401, tab and multiple-space separators → 200

## Phase 2 — Implementation

- [x] T012 [P] [AC-7, AC-10] apps/api/src/settings.py — add `metrics_token: str = ""` with a one-line comment in the Security section (maps to `METRICS_TOKEN`; empty or whitespace-only = unset, any other value used exactly as configured)
- [x] T013 [AC-1–AC-9] apps/api/src/api/routes/meta.py — guard `metrics()`: token unset (`None`/`""`/whitespace-only) → 200 only when `environment == "development"`, else `ApiError(404, code="not_found")`; token configured → grant only under the pinned F1 parser (exactly one raw Authorization header, whitespace-run split into exactly scheme + one token, case-insensitive `bearer` scheme) plus `hmac.compare_digest` on presented bytes vs the configured value UTF-8-encoded, else one uniform `ApiError(401, code="unauthorized")` (duplicates and extra trailing tokens refused); read `settings` at request time; `/healthz` and `/readyz` untouched
- [x] T014 [P] [AC-13] apps/api/.env.example — add commented `# METRICS_TOKEN=` with an explanatory comment in the Security section; no real value

## Phase 3 — Polish (docs, smoke test, quality gate)

- [x] T015 [AC-13] docs/OPERATIONS.md — rewrite the Metrics section: remove the "(no auth, same as `/healthz`)" claim, document set/unset behaviour by environment (including whitespace-only = unset and other values used exactly as configured), add Prometheus `authorization` and OpenTelemetry Collector `prometheus` receiver scrape examples, the upgrade warning that unauthenticated scrapes outside development stop working until both sides are configured (FR-013/FR-014), and the break-glass path (F4: unset token + `ENVIRONMENT=development` reopens; non-development unset → 404)
- [x] T016 [P] docs/API_VERSIONING.md — add one "Recorded corrections" bullet for the unauthenticated `/metrics` status change (polish purpose: CONV-API-07)
- [x] T017 [AC-1] apps/api/tests/test_observability.py — smoke run: targeted pytest for the observability file plus `cd apps/api && uv run python -c "from src.main import app"` import check
- [x] T018 [Polish] Makefile targets (no file edit) — quality gate: `make api-lint`, `make api-test`, the CONV-CFG-02 parity grep showing no `METRICS_TOKEN` gap, trailing-newline check on touched files; PR body carries the one release-note line telling adopters to set `METRICS_TOKEN` on API and scraper
