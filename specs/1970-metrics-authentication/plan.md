# Plan: Require authentication for /metrics (#1970)

Spec: `specs/1970-metrics-authentication/spec.md` (Status: Clarified). Areas: `area:api-http`, `area:docs-agents`.

CONV IDs touched: **CONV-CFG-02** (new setting = field in `settings.py` + entry in `.env.example` with comment, no committed secret), **CONV-DATA-06** (route reads `settings.metrics_token`, never `os.environ`), **CONV-DATA-07** (`settings.py` is high-impact — importer check and adopter effect below), **CONV-API-04** (refusals are `ApiError` with the existing documented codes `unauthorized`/`not_found`; no new code, so `docs/API_ERRORS.md` needs no edit), **CONV-API-07** (status change for unauthenticated callers recorded in `docs/API_VERSIONING.md`, "Recorded corrections", plus the PR release-note line). CONV-AUTH-01 does not apply (the metrics route declares no `get_current_workspace_id` dependency; its guard is the token check, not a workspace permission). No CONV deviation is introduced.

## Approach

Guard only the `GET /metrics` handler; leave `/healthz`, `/readyz`, rendering, counting, and routing untouched.

- In `metrics()` (`apps/api/src/api/routes/meta.py:26-28`, today a bare `render_prometheus()` return), read `settings.metrics_token` and `settings.environment` at request time (the file already imports `settings` and reads `settings.app_name` per request; request-time reads also let tests patch the singleton, the pattern `tests/test_observability.py:124` already uses).
- Decision order (spec FR-001–FR-009):
  1. Token unset (`""` or whitespace-only, plan-check F2): if `environment == "development"`, serve as today; otherwise raise `ApiError(404, …, code="not_found")` — whatever credential was presented.
  2. Token configured: parse the `Authorization` header under the pinned F1 parser — exactly one raw `Authorization` header value, split on a whitespace run into exactly two parts, scheme `bearer` case-insensitive, exactly one credential token (duplicates and extra trailing tokens refused). Grant only when the presented token equals the configured token under `hmac.compare_digest` on bytes (presented raw bytes against the configured value encoded as UTF-8 — `compare_digest` on `str` rejects non-ASCII, and a weird header must be a 401, never a 500; the precedent is `core/security/totp.py:75` and `services/webhooks.py:72`). Manual parse rather than the house `HTTPBearer(auto_error=False)` (`api/deps.py:28`): that dependency reads `headers.get` (first duplicate only) and partitions on a single space, leaving trailing words inside the credential. Everything else (missing or duplicate header, wrong scheme, empty bearer token, extra tokens, wrong token, user access token) raises one uniform `ApiError(401, …, code="unauthorized")` so missing and wrong credentials are indistinguishable.
- Request counting is unchanged: `RequestIdMiddleware` (`src/core/request_id.py:66-83`) counts every response after `call_next`, so 401/404 refusals are counted with their status exactly as other responses are. Do not add a pre-routing guard that would change this.
- Add `metrics_token: str = ""` to the Security block of `Settings` (`apps/api/src/settings.py:43-62`); pydantic-settings maps it to `METRICS_TOKEN` like every other field there. Unset means `None`, `""`, or whitespace-only (`value.strip() == ""`, spec AC-10 as amended by F2); the strip check only selects the unset branch — a configured value with other characters is used exactly as configured and the presented credential must match it exactly, with no stripping of either side beyond the header separator rule.

CONV-DATA-07 importer check: `grep -rln "from src.settings import" apps/api/src` lists 29 files (including `main.py`, `container.py`, `api/routes/meta.py`, `db/session.py`, factories, jobs, and services). The change is one additive field with a default; no importer changes, and no import-time caching of the token (read per request). Adopter effect: no migration (no model change); `.env` gains one optional commented variable; behaviour outside development changes until the operator sets the token (see Risks).

## Files to change

- `apps/api/src/settings.py` — add `metrics_token: str = ""` with a one-line comment in the Security section.
- `apps/api/src/api/routes/meta.py` — add the guard described above to `metrics()` (new `Request` parameter, which the sibling `readyz` handler already takes); `/healthz` and `/readyz` unchanged.
- `apps/api/.env.example` — commented-out `METRICS_TOKEN=` entry with explanatory comment in the Security section (commented, like `AUTH_RATE_LIMIT_LOCKOUT_SECONDS` at line 20, so unset is the visible default; the CONV-CFG-02 parity grep accepts `#? *METRICS_TOKEN=`).
- `apps/api/tests/test_observability.py` — point the three existing unauthenticated `/metrics` calls (lines 37, 54, 68) at an authorized scrape (test environment is not development per spec, so unset would now 404), and add the per-AC tests in the Test plan. Patch via the existing pattern: `monkeypatch.setattr(settings_module.settings, "metrics_token", …)` / `"environment"` (`tests/test_observability.py:115,124`); environment in the suite is `ENVIRONMENT=test` (`tests/conftest.py:16`).
- `docs/OPERATIONS.md` — rewrite the Metrics section (lines 88–100: the "(no auth, same as `/healthz`)" sentence becomes false): token behaviour table (set/unset × development/other), Prometheus `authorization: {credentials: …}` example, OpenTelemetry Collector `prometheus` receiver `bearer_token`/`authorization` example, and the upgrade warning (FR-014).
- `docs/API_VERSIONING.md` — one "Recorded corrections" bullet: unauthenticated `GET /api/v1/metrics` outside development returns 401 (token configured, credential missing/wrong) or 404 (no token configured), not 200.

Confirmed no-change: `apps/api/src/core/metrics.py` (rendering/counting untouched, FR-012), `apps/api/src/main.py` (router mounted with `prefix=API` at line 224; middleware untouched), `docs/API_ERRORS.md` (both codes already listed, lines 41–43), `infra/helm/sproutkit/values.yaml` and `infra/docker/*` (probes hit only `/api/v1/healthz` and `/api/v1/readyz` — `values.yaml:29,31`, `Dockerfile.api:27` — and no shipped scrape config references `/metrics`), models/alembic (no schema change), web app/e2e (no `/metrics` reference under `apps/web/`).

## Data and contract changes

- **Config:** new optional env var `METRICS_TOKEN` (default unset/empty). No database, schema, migration, or dependency change. **Data changes: None.**
- **Public contract (breaking for unauthenticated scrapers):** `GET /api/v1/metrics` outside development: 200 → 401 when a token is configured and the credential is missing/wrong/malformed; 200 → 404 when no token is configured. Authorized response byte-for-byte unchanged for the same traffic (same series, content type `text/plain; version=0.0.4`, status 200). Refusal bodies use the standard `{"detail", "code"}` shape with the pre-existing codes `unauthorized` / `not_found`. `/healthz` and `/readyz` unchanged.
- **Adopter action (release-note line required in the PR):** set `METRICS_TOKEN` on the API and present it from the scraper; until then, scrapes outside development fail closed. This is intentional (spec FR-014).

## Test plan

Tests first (Phase 1 in `tasks.md`), all in `apps/api/tests/test_observability.py`, using `app_client` (real ASGI app via `LifespanManager`, `tests/conftest.py:183-191`) and `metrics.reset()` where series are asserted:

- **AC-1/AC-12:** configure a token; the three existing scrape tests (counts, route-template label, unmatched-route label) set the token and send `Authorization: Bearer <token>`; their existing body/content-type assertions prove the output is unchanged.
- **AC-2:** token configured, no header → 401, `code == "unauthorized"`, body contains no `http_requests_total`.
- **AC-3:** wrong token → 401; token differing only in case → 401; `bearer <correct>` (lowercase scheme) → 200.
- **AC-4:** `Authorization: Token <correct>`, `Basic …`, bare `Bearer`, and `Bearer ` (empty) → 401, no series.
- **AC-5:** `auth_headers(register_user(...))` (`tests/conftest.py:227-228`) as the only credential, with a different metrics token configured → 401.
- **AC-6:** token configured + `environment="development"` patched, no/wrong credential → 401.
- **AC-7:** token `""` + `environment="development"` patched, no credential → 200.
- **AC-8/AC-9:** token `""` + `environment="production"` patched → 404 with and without a presented bearer; `code == "not_found"`, no series.
- **AC-10:** covered by AC-7/AC-8 with the token patched to `""` explicitly (not just defaulted).
- **AC-11:** `environment="production"` + token configured: `/api/v1/healthz` → 200 without a credential; `/api/v1/readyz` → existing semantics (200/503, never 401/404 from this change).
- **Edge:** over-long and non-ASCII `Authorization` values → 401, not 500 (guards the bytes-encoding decision).
- **F1 parser:** `Bearer <token> extra` → 401; duplicate `Authorization` headers in either order → 401; `Bearer\t<token>` and `Bearer   <token>` (whitespace-run separators) → 200.
- **F2 whitespace token:** whitespace-only configured values behave as unset in both environments; a space-padded configured value is used as-is, so presenting the unpadded token → 401 (not 404).
- **AC-13:** no automated test; verified in Phase 3 by reading the diff plus the CONV-CFG-02 parity grep (below). FR-003 (constant-time) verified by inspection: the only comparison is `hmac.compare_digest` on encoded bytes.

**Smoke test:** the targeted suite above is the smallest real run (it boots the real app through lifespan); plus an import check of the built artifact: `cd apps/api && uv run python -c "from src.main import app"` (`app` confirmed at `src/main.py:115`; `make api` documents `src.main:app` as the entry point, `Makefile:193`).

**Quality gate** (sourced, not invented): `make api-lint` and `make api-test` (`Makefile:195-199`), mirroring CI jobs `api-lint`/`api-test` (`.github/workflows/ci.yml:19,32`) and the area checks in `.agents/areas/api-http.md:23-25`; plus the CONV-CFG-02 parity grep from `docs/architecture/CONVENTIONS.md:342` (must not print `METRICS_TOKEN`), `make db-check` is not needed (no model/migration change — CI still runs it), and tracked files must end with a newline (`trailing-newline` CI check).

## Risks

- **Upgrade breakage (intended, fail-closed):** every non-development deployment that scrapes without a token breaks on upgrade until both sides are configured. Mitigated by FR-014 docs and the release-note line; this is the security point of the change, not a defect.
- **Test-environment classification is a judgement call:** the spec exempts only `development`, so the suite (`ENVIRONMENT=test`) fails closed and the three existing scrape tests must be updated. If plan-check prefers exempting `test` too, only Phase 1 test setup changes (patch `environment="development"` instead), not the implementation shape.
- **404-vs-401 for the unset case** is likewise an agent choice from the issue's "(404 or 401)"; the tests pin 404, so plan-check should confirm this is the intended posture before build.
- **`compare_digest` on `str` raises for non-ASCII:** comparing on bytes is mandatory; covered by the edge test.
- **Duplicate `Authorization` headers (F1, pinned):** verified against Starlette 1.6 — `Headers.get` returns the first occurrence and drops the rest, while the raw header list delivers both. The guard counts the raw list and refuses any request with other than exactly one `Authorization` header, in either order; this is stricter than first-occurrence and fails closed.
- **`ENVIRONMENT=development` in a real deployment** reopens the endpoint when unset — a pre-existing footgun pattern (the default is development, `settings.py:19`); docs must say production deployments set the token regardless.
- **Milestone/Gate 0 basis (F3, confirmed by plan-check):** GitHub milestone number 3 carries the title "02 - Auth & Account Security" — one and the same milestone, not a mismatch (title prefix is not the GitHub number). Gate 0 passes via the maintainer-started milestone and, independently, as a security fix.

## Rollback

No data or schema state: rollback is reverting the implementation PR (single squash commit on `dev`), after which the endpoint is open again outside development — operators must understand the revert reopens the exposure, so prefer rolling configuration forward (set `METRICS_TOKEN` + scraper credential) over reverting. Emergency-only config rollback without a code revert: setting `ENVIRONMENT=development` with no token reopens `/metrics`; document it as break-glass, not the normal path.
