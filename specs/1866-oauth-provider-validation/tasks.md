# Tasks: Validate OAuth provider configuration, advertise only valid, Helm OAUTH_PROVIDERS (#1866)

Spec: `specs/1866-oauth-provider-validation/spec.md` (AC-1..AC-4, FR-001..FR-009). Plan: `specs/1866-oauth-provider-validation/plan.md`.

## Phase A — Setup and tests first

- [x] T001 [AC-2, AC-4] apps/api/tests/test_oauth.py — failing tests: malformed JSON (secret sentinel in the raw text) yields no valid providers and one rejection; non-list JSON yields one rejection; empty/whitespace config yields no valid providers and zero rejections (M1: malformed must be distinguishable from empty — the helper parses raw `settings.oauth_providers`, never the lossy `oauth_provider_list`)
- [x] T002 [AC-1, AC-2, AC-4] apps/api/tests/test_oauth.py — failing tests on one mixed list (helper + `/auth/config` via `app_client`): missing `client_id`/`client_secret` rejected; dict missing `id`, empty `id`, non-string `id` rejected (L1), plus whitespace-only `id`/`client_id`/`client_secret`/endpoint fields rejected (PC2-M1); non-dict entry rejected; duplicate id rejected with first valid kept, and invalid-first-then-valid same id keeps the valid one; issuer-less OIDC and authorize-only entries rejected; explicit-pair, discovery-url-only, and issuer-only controls kept; secret-leak assertion (sentinel in no rejection, no `/auth/config` body, no rendered log line); all-invalid and empty config give `oauth_enabled: false` and `providers: []`; `get_provider` resolves kept ids and raises `oauth_provider_unknown` for rejected ids
- [x] T003 [P] [AC-3] infra/helm/sproutkit/templates/secret.yaml — baseline before template edits: `helm template` render showing `MICROSOFT_*`/`OKTA_*` present and `OAUTH_PROVIDERS` absent; if `helm` is unavailable in the builder environment, record the template read as baseline (reconstruction environment: `helm: not found`) and do not claim a render

## Phase B — Implementation

- [x] T004 [AC-1, AC-2, AC-4] apps/api/src/services/oauth.py — add `validated_oauth_providers()` parsing raw `settings.oauth_providers` (M1): blank = valid-empty, malformed/non-list = one secret-free rejection, per-entry predicate (dict, non-empty string id, client id+secret, endpoint-usable per `_discovery` branch, first-valid-wins dedupe) reusing `_provider_from`; rewire `get_provider` to the valid set
- [x] T005 [AC-1, AC-2, AC-4] apps/api/src/api/routes/auth.py — `auth_config` advertises only valid providers; `oauth_enabled` true only when a valid provider exists (response shape unchanged)
- [x] T006 [AC-1, AC-2] apps/api/src/main.py — `lifespan` logs one secret-free `logger.error` line per rejection beside the existing untrusted-emails boot report; service still starts
- [x] T007 [AC-3] infra/helm/sproutkit/values.yaml, infra/helm/sproutkit/templates/secret.yaml, infra/helm/sproutkit/templates/deployment-api.yaml — named key `api.oauthProviders` (L2, default `[]`) rendered as `OAUTH_PROVIDERS` via `toJson` in the chart-managed Secret; remove `api.oauth.*` per-vendor values, all `MICROSOFT_*`/`OKTA_*` secret keys and redirect-uri env entries; values comment lists `OAUTH_PROVIDERS` as a required `existingSecret` key and warns secrets are supplied privately, never committed

## Phase C — Polish

- [x] T008 [AC-3] infra/helm/sproutkit/ — smoke: `helm template` with defaults (`OAUTH_PROVIDERS: []`, no `MICROSOFT_`/`OKTA_` in render), with a populated `api.oauthProviders` (rendered JSON equals the value), and with `existingSecret` set (no Secret rendered, `envFrom` secretRef intact); if `helm` is unavailable, state the static-check fallback in the PR and run the render where `helm` exists before merge
- [x] T009 [Polish] Makefile — quality gate: targeted `cd apps/api && uv run --extra dev pytest tests/test_oauth.py tests/test_oauth_provider.py`, `make api-lint`, full `make api-test`, `from src.main import app` import smoke, and `git diff` confirming only the planned files changed (web, `settings.py`, `routes/oauth.py`, migrations untouched)
