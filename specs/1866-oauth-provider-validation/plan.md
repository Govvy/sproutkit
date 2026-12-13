# Plan: Validate OAuth provider configuration, advertise only valid, Helm OAUTH_PROVIDERS (#1866)

**Spec**: `specs/1866-oauth-provider-validation/spec.md` (Clarified, AC-1..AC-4, FR-001..FR-009; no open clarification markers)
**Reconstruction**: the November 2026 spec, plan and plan-check comments exist on issue #1866, but the spec files were never pushed. This set recreates them from the issue body, all four issue comments (triage, spec, plan, plan-check approve round 1), and a fresh read of current `origin/dev` at `8208ef9d`. Drift found this round is listed under "Reconstruction drift" and corrected below; nothing from November is cited without re-verification.
**Areas**: issue label `area:config` has no area file (`.agents/areas/` has no `config.md`). Read instead: `area:api-http` (`.agents/areas/api-http.md`: `main.py`, `settings.py`, `src/api/**`) and `area:infra-ci` (`.agents/areas/infra-ci.md`: `infra/helm/sproutkit/**`, `Makefile`). Area context is therefore not missing at reconstruction time; it was missing in November.
**Conventions touched**: CONV-CFG-02 (no new setting; `OAUTH_PROVIDERS` already declared in `settings.py:146` and documented in `apps/api/.env.example:164`), CONV-API-01 (no route path change; `/auth/config` stays under `/api/v1`), CONV-API-04 (error body shape unchanged; one error-code change noted under Contracts).

## Reconstruction drift (November citation vs current `origin/dev` `8208ef9d`)

All November content claims still hold. Line numbers and one path moved; one new boot-report precedent exists.

| November citation | Current verified location | Status |
|---|---|---|
| `settings.py` `oauth_provider_list` at `:229-242` / `:240` | `apps/api/src/settings.py:279-291`, property at `:280`; field `oauth_providers: str = ""` at `:146` | Moved. Behaviour identical: returns `[]` for empty, invalid JSON, and non-list alike (`:285-291`). M1 still applies. |
| `services/oauth.py` `_provider_from:90` | `apps/api/src/services/oauth.py:91-106` | +1 line. |
| `services/oauth.py` `get_provider:108` | `apps/api/src/services/oauth.py:109-121` | +1 line. |
| `services/oauth.py` `ProviderConfig` | `apps/api/src/services/oauth.py:71-88` (`label` property `:86-88` = display name or id) | Confirmed. |
| `services/oauth.py` `_discovery:140` | `apps/api/src/services/oauth.py:144-186`; explicit-endpoint branch `:146-152`, issuer-derived discovery URL `:153-155` | Moved. |
| (not present in November) | `untrusted_emails_urls()` at `services/oauth.py:124-141`, called from `lifespan` at `main.py:63-70` with `logger.error` | New since November. Precedent for this plan's startup reporting; unchanged by this plan. |
| `api/routes/auth.py` `auth_config:134`, advertise `:139-146` | `apps/api/src/api/routes/auth.py:136-151` (`@router.get("/config")` `:136`, `auth_config` `:137`, `oauth_enabled` from raw list `:142`, providers from raw list `:143-150`) | Moved +3. Current code also assumes every entry is a dict (`p.get("id")` at `:145-149`); a non-dict entry raises instead of being skipped. The helper in this plan removes that assumption. |
| `main.py` `lifespan:50`, untrusted report `:56-66` | `apps/api/src/main.py:57` (`lifespan`); report `:63-70`; `logging.basicConfig` `:49-53` | Moved. Log convention confirmed: boot config problems are `logger.error`, service still starts (comment `:58-62`). |
| Helm chart `infra/helm/saas-template/` (`values.yaml:16-23`, `secret.yaml:14-19`, `deployment-api.yaml:37-39`) | Chart renamed to `infra/helm/sproutkit/` (`Chart.yaml:2` name `sproutkit`). `values.yaml:21-27` (`api.oauth` per-vendor keys), `secret.yaml:14-19` (`MICROSOFT_*`/`OKTA_*`, gated on `if not .Values.existingSecret` at `:1`), `deployment-api.yaml:37-40` (redirect-uri env), `envFrom` secretRef `:41-49` and migrate init container `:70-78` | Path renamed; content and line positions for the defect are unchanged. All paths below use `sproutkit`. |
| Tests: `test_config_reflects_flags:159`, `app_client` + `monkeypatch.setattr(settings, "oauth_providers", ...)` | `apps/api/tests/test_oauth.py:159-177`; fixtures `github_on` `:124-130`, `oauth_on` `:133-141`, `oidc_on` over `DISCOVERY` `:237-260`; `LifespanManager` pattern in `apps/api/tests/conftest.py:31,183-191` | Confirmed unchanged. Boot-helper test precedent: `test_untrusted_emails_urls_*` at `test_oauth.py:954-958,1073-1093`. |
| "No `.agents/areas/` index exists" | `.agents/areas/` now exists (`api-http.md`, `infra-ci.md`, …) | Stale in November comments; corrected here. |
| Web empty-safe: `LoginPage.tsx:131`, `SsoButtons` null (`AuthConfig.tsx:41-42`), `fetchAuthConfig` default (`:22-31`) | `apps/web/src/pages/LoginPage.tsx:115,131-135`; `apps/web/src/components/AuthConfig.tsx:22-31` (empty default `:28`), `SsoButtons` returns null `:41-42`; `RegisterPage.tsx:43` same pattern | Confirmed. No web change. |
| Helm values key unnamed (plan-check L2) | Still unnamed in chart: no `OAUTH_PROVIDERS` anywhere under `infra/helm/`; `MICROSOFT_*`/`OKTA_*` appear only in the three sproutkit files above | L2 closed in this plan: the key is `api.oauthProviders` (below). |
| `helm template` smoke | `helm` is not installed in the reconstruction environment (`helm: not found`) | Smoke fallback stated under Test plan; no render result is claimed. |

`oauth_provider_list` callers at HEAD (complete list, grep-verified): `auth.py:142`, `auth.py:148`, `services/oauth.py:110` (`get_provider`), `services/oauth.py:133` (`untrusted_emails_urls`). This plan rewires the first three groups and leaves `untrusted_emails_urls` reading the property, because its job is a conservative config-only report and it already skips entries that cannot be selected (`oauth.py:134-137`).

## Approach and decisions

### 1. One validity pass over the raw config string (plan-check M1)

Add one helper in `apps/api/src/services/oauth.py` (new name, e.g. `validated_oauth_providers()`) that parses `settings.oauth_providers` directly with `json.loads`. It must not consume `settings.oauth_provider_list`: that property collapses empty, malformed, and non-list config to the same `[]` (`settings.py:285-291`), so the parse failures FR-003 requires logged would be indistinguishable from empty config (AC-4). `settings.py` is not edited; the property keeps its current behaviour for its remaining caller.

The helper returns the valid providers as `ProviderConfig` objects plus a list of secret-free rejection descriptions (strings). It distinguishes:

- unset/blank after stripping: valid list empty, rejections empty (FR-008).
- JSON decode error: valid list empty, one rejection stating the config is not valid JSON. The raw text and the decode error detail are not included, because the raw text can contain a client secret (FR-006).
- parsed JSON that is not a list: valid list empty, one rejection stating the config is not a list.
- a list: per-entry validation below.

### 2. Validity predicate (mirrors what login accepts)

Entries are converted with the existing `_provider_from(raw, id)` (`oauth.py:91-106`), so validation reads the same coerced fields login uses. An entry is valid only when all of the following hold, checked in this order so each rejection names one reason:

1. The entry is a dict. A non-dict entry is rejected. (Plan-check L1 case, plus entries like `"not-a-dict"`.)
2. `id` is a non-empty string. Missing, empty, whitespace-only, and non-string ids are rejected. (FR-007; L1 case. Matches the "cannot be selected" rule already used at `oauth.py:134-137`.)
3. `client_id` and `client_secret` are both non-empty after coercion. (FR-001; today only `get_provider` checks this, at lookup time, `oauth.py:115-119`.)
4. Endpoint-usable, mirroring the `_discovery` branch at `oauth.py:146`: `discovery_url` or `issuer` is set, or both `authorize_url` and `token_url` are set. This is the minimum login needs: `build_authorize_url` requires an authorize endpoint (`oauth.py:202-207`) and `exchange_code` requires a token endpoint (`oauth.py:247-252`); with a discovery location both come from the discovery document instead. An issuer-less entry with neither explicit pair is rejected (FR-004, AC-2). `userinfo_url` is not required: explicit-endpoint providers such as GitHub work without discovery and the existing fixtures (`GITHUB`, `test_oauth.py:39-49`; `PROVIDERS`, `:25-35`) carry it, but login does not require it to start.
5. Not a duplicate of an already-kept valid id. First valid occurrence wins; an earlier invalid entry with the same id does not block a later valid one (FR-002).

Rejection descriptions name the entry by index and by id only when the id is a usable string. They never include the raw entry, any field value besides the id, or the raw config text. Valid controls that must keep passing: explicit authorize+token entries (`PROVIDERS`, `GITHUB`), discovery-url-only entries (`DISCOVERY`, `test_oauth.py:237-244`), and issuer-only entries.

### 3. Surfaces consume the valid set

- `auth_config` (`auth.py:137-151`): `oauth_enabled` becomes "at least one valid provider"; `providers` lists `{id, display_name}` from the valid `ProviderConfig` objects (display name falls back to id, as today via `label` semantics at `oauth.py:86-88` and `:145-146`). Response shape is unchanged.
- `get_provider(provider_id)` (`oauth.py:109-121`): resolve from the valid set instead of scanning the raw list. Found: return it. Not found: raise the existing `oauth_provider_unknown` error. The two callers in `apps/api/src/api/routes/oauth.py:95` (authorize) and `:130` (callback) are unchanged.
- `untrusted_emails_urls()` (`oauth.py:124-141`): unchanged. It keeps reading `oauth_provider_list` and skipping unselectable entries, so its existing tests (`test_oauth.py:954-958,1073-1093`) keep their meaning.

### 4. Startup logging in `lifespan`

In `apps/api/src/main.py` `lifespan` (`:57`), beside the existing untrusted-emails report (`:63-70`), call the helper once and log each rejection with `logger.error`, one line per rejection, using the secret-free descriptions from step 1. Level and placement follow the in-file precedent: a config problem that can never sign in is logged as an error at boot and does not stop startup (`main.py:58-70`). The service still starts when entries are rejected (spec Clarifications).

### 5. Helm: one named value via `toJson` (plan-check L2)

The replacement values key is **`api.oauthProviders`**: a list, defaulting to `[]`, replacing the whole `api.oauth` per-vendor block (`values.yaml:21-27`).

- `infra/helm/sproutkit/values.yaml`: delete `api.oauth.microsoft*` / `api.oauth.okta*` (`:21-27`); add `api.oauthProviders: []` under `api:` with a comment giving the entry shape (same fields as `settings.py:138-145`) and stating secrets are supplied through a private values file or a pre-created secret, never committed. Add `OAUTH_PROVIDERS` to the existing-secret key list in the comment at `:36-37` (today: `SECRET_KEY, FERNET_KEYS, DATABASE_URL, NATS_URL`).
- `infra/helm/sproutkit/templates/secret.yaml`: replace the six `MICROSOFT_*`/`OKTA_*` lines (`:14-19`) with one line `OAUTH_PROVIDERS: {{ .Values.api.oauthProviders | toJson | quote }}` inside the existing `if not .Values.existingSecret` block (`:1`). The key is always rendered in the chart-created secret (`[]` when unset), matching how the other keys are always rendered (`:10-13`).
- `infra/helm/sproutkit/templates/deployment-api.yaml`: delete the `MICROSOFT_REDIRECT_URI` and `OKTA_REDIRECT_URI` env entries (`:37-40`). No replacement env entry is needed: the API container already receives the whole secret via `envFrom` (`:41-49`), so `OAUTH_PROVIDERS` arrives from the secret exactly as `SECRET_KEY` does today.
- `existingSecret` path: when `existingSecret` is set, the chart renders no Secret (`secret.yaml:1`); the operator's pre-created secret must carry an `OAUTH_PROVIDERS` key. This is the documented requirement added to the values comment. Nothing in the deployment template changes for this path, because `envFrom` already points at the pre-created secret (`deployment-api.yaml:41-44`).

### 6. Web: no change

Verified empty-safe at HEAD (see drift table): an empty advertised list renders no SSO buttons on both login (`LoginPage.tsx:131`) and register (`RegisterPage.tsx:43`) pages. No file under `apps/web/` is edited.

## Files to change

| Path | Change |
|---|---|
| `apps/api/src/services/oauth.py` | Add the raw-parse validity helper (steps 1-2, including L1 non-dict and missing/empty/non-string id cases); rewire `get_provider` (`:109`) to the valid set. |
| `apps/api/src/api/routes/auth.py` | `auth_config` (`:137-151`) advertises only valid providers; `oauth_enabled` from the valid set. |
| `apps/api/src/main.py` | `lifespan` (`:57`) logs one `logger.error` line per rejection beside the untrusted-emails report (`:63-70`). |
| `apps/api/tests/test_oauth.py` | New tests-first cases for AC-1/AC-2/AC-4 (test plan below), using the existing `monkeypatch.setattr(settings, "oauth_providers", ...)` pattern (`:126,135,169`). |
| `infra/helm/sproutkit/values.yaml` | `api.oauthProviders: []` (L2) replaces `api.oauth.*` (`:21-27`); existing-secret comment (`:36-37`) lists `OAUTH_PROVIDERS`. |
| `infra/helm/sproutkit/templates/secret.yaml` | `OAUTH_PROVIDERS` via `toJson` replaces `MICROSOFT_*`/`OKTA_*` (`:14-19`). |
| `infra/helm/sproutkit/templates/deployment-api.yaml` | Remove `MICROSOFT_REDIRECT_URI`/`OKTA_REDIRECT_URI` (`:37-40`). |

Explicitly unchanged: `apps/api/src/settings.py` (including `oauth_provider_list`, per M1), `apps/api/src/api/routes/oauth.py` (callers `:95,:130`), `untrusted_emails_urls`, `apps/api/.env.example` (`OAUTH_PROVIDERS` already documented at `:164` with the entry shape at `:138-163`), `apps/api/tests/test_oauth_provider.py`, all of `apps/web/`, models and migrations (none).

## Data and contract changes

- Public response: `GET /api/v1/auth/config` keeps its shape (`registration_enabled`, `password_enabled`, `oauth_enabled`, `providers[]` of `{id, display_name}`); content changes so only valid providers appear and `oauth_enabled` reflects the valid set. An all-invalid config now reports `oauth_enabled: false` instead of `true` with unusable entries.
- Configuration semantics: entries failing the predicate are excluded everywhere (advertisement and `get_provider`) instead of failing only at login time. Empty config behaviour is unchanged.
- Direct-hit error code: requesting authorize/callback for a configured-but-invalid id previously raised `oauth_provider_misconfigured` when credentials were missing (`oauth.py:116-119`); after this change the id is not in the valid set, so it raises `oauth_provider_unknown`, the same code as an unconfigured id. Error body shape (`detail`/`code`, CONV-API-04) is unchanged. No existing test asserts the old code for this case (grep-verified).
- Helm values (breaking rename): `api.oauth.microsoftClientId` etc. are removed; `api.oauthProviders` replaces them. The removed keys were never read by the API (no `MICROSOFT_*`/`OKTA_*` reads exist under `apps/api/src`, grep-verified), so no working SSO deployment breaks; the rename must still be called out in the PR body. Env vars `MICROSOFT_*`/`OKTA_*` (including the two redirect URIs) stop being set by the chart.
- Startup logs: new `logger.error` lines from `lifespan` for each rejected entry (secret-free).
- Database, schemas, migrations, dependencies: none.

## Test plan (tests first, per AC)

All API tests go in `apps/api/tests/test_oauth.py`, following the existing patterns: fixtures `PROVIDERS`/`GITHUB`/`DISCOVERY`, `monkeypatch.setattr(settings, "oauth_providers", json.dumps([...]))`, `app_client.get("/api/v1/auth/config")` as in `test_config_reflects_flags` (`:159-177`), and direct helper calls as in the `untrusted_emails_urls` tests (`:954-958`).

- **T001 (AC-2, AC-4) — malformed config.** Raw string is not JSON: helper returns no valid providers and exactly one rejection; empty string and whitespace-only: no valid providers and zero rejections (distinguishes malformed from empty, the M1 requirement). Valid JSON that is an object, not a list: no valid providers and one rejection.
- **T002 (AC-1, AC-2, AC-4) — mixed entries.** One list containing, in order: a valid explicit-endpoint provider (kept); a provider missing `client_secret` (rejected); a provider missing `client_id` (rejected); a dict with no `id` key (rejected — L1); a dict with `id: ""` (rejected — L1); a dict with numeric `id` (rejected); a non-dict entry (rejected); a duplicate of the valid provider's id, otherwise valid (rejected as duplicate); an invalid first entry followed by a valid entry with the same id (the valid one is kept — first-valid-wins); an entry with credentials but no `discovery_url`, no `issuer`, and no explicit endpoints (rejected — issuer-less OIDC); an entry with only `authorize_url` (rejected); a discovery-url-only entry (kept); an issuer-only entry (kept). Assert the kept id order and one rejection per rejected entry.
- **T002 secret-leak assertion (AC-1, AC-2; FR-006).** Give entries (valid and rejected) and the malformed-JSON string a sentinel `client_secret` value. Assert the sentinel appears in no rejection description, in no `/auth/config` response body, and in no rendered rejection line. (Rejection descriptions are exactly what `lifespan` logs, per the `untrusted_emails_urls` precedent of testing the boot helper directly; `main.py` adds only the fixed prefix.)
- **T002 `/auth/config` integration (AC-1, AC-2, AC-4).** With the mixed list: response `providers` contains only kept ids with display names, `oauth_enabled` is true. With an all-invalid list: `providers` is `[]`, `oauth_enabled` is false. With `oauth_providers` unset/empty: `providers` is `[]`, `oauth_enabled` is false, status 200 (extends `test_config_reflects_flags`).
- **T002 `get_provider` (AC-1).** A kept id resolves; a rejected id raises `OAuthError` with code `oauth_provider_unknown`.
- **T003 (AC-3) — Helm baseline.** Before template changes: render the chart and record that `MICROSOFT_*`/`OKTA_*` are present and `OAUTH_PROVIDERS` is absent. Reconstruction environment has no `helm` binary, so at reconstruction the baseline is the template read itself (`secret.yaml:14-19`, `deployment-api.yaml:37-40`, no `OAUTH_PROVIDERS` under `infra/helm/`); the builder must capture the render baseline where `helm` exists.
- **T008 smoke (AC-3) — smallest real run of the chart.** `helm template` on `infra/helm/sproutkit` twice: (a) default values: `OAUTH_PROVIDERS` present in the Secret with value `[]`, no `MICROSOFT_`/`OKTA_` strings anywhere in the render; (b) with `api.oauthProviders` set to a one-entry example list: rendered `OAUTH_PROVIDERS` equals that list as JSON; (c) with `existingSecret` set: no Secret document rendered, deployment `envFrom` still references the given secret. **If `helm` is unavailable** (verified absent in the reconstruction environment): static assertions only — grep the templates/values for the removed keys and for the `toJson` line — and the PR must state that the render smoke was not run locally and must run where `helm` exists before merge. A grep is not claimed as a render.
- **Import smoke (polish).** `cd apps/api && uv run python -c "from src.main import app"` to confirm the rewired imports load.

Quality gate (sourced, not invented): `make api-lint` (`Makefile:198-199`: ruff check + format check, CI job `api-lint` at `.github/workflows/ci.yml:19`), targeted `cd apps/api && uv run --extra dev pytest tests/test_oauth.py tests/test_oauth_provider.py`, then full `make api-test` (`Makefile:195-196`, CI job `api-test` `.github/workflows/ci.yml:32`) before handoff; CI also runs `web-build`/`web-test`, but no web file changes, so they are not part of the local gate for this change.

## Risks

- Predicate stricter or looser than login reality. Mitigated by deriving endpoint-usability from `_discovery`'s own branch (`oauth.py:146`) and pinning all three valid shapes as controls in T002 (explicit pair, discovery-url-only, issuer-only). Residual risk: a provider needing `userinfo_url` at authorize time would be advertised but fail later; no current code path requires it before the token exchange.
- Helm values rename breaks operators who set `api.oauth.*`. Those keys were unread, so chart-deployed SSO never worked through them; operators who already put `OAUTH_PROVIDERS` in a pre-created secret keep working. The rename and the new `existingSecret` key requirement go in the PR body.
- Client secrets in Helm values: `api.oauthProviders` entries contain `client_secret`. The values comment must say to supply them via a private values file or pre-created secret and never commit populated values — the same pattern the chart already uses for `secretKey`/`fernetKeys`/`databaseUrl` (`values.yaml:36-42`).
- Log noise: a permanently misconfigured deployment logs one error per rejected entry at every startup. Intended (operator action required), matching the untrusted-emails boot report.
- Two parsers after M1: the helper parses the raw string while `oauth_provider_list` remains for `untrusted_emails_urls`. Divergence risk is accepted and bounded: the helper is the single validity pass for advertisement and lookup; the remaining property caller is a conservative report only.

## Rollback

One PR spanning the API and chart changes; rollback is a revert of that PR and a redeploy of the previous API image and chart. No migration, schema, or stored data changes, so no data cleanup is needed. Rolling back the chart restores the unread `api.oauth.*` keys and `MICROSOFT_*`/`OKTA_*` variables (the previous, broken-by-omission state); rolling back the API restores advertising configured entries without validity checks. Deployments using a pre-created secret with an `OAUTH_PROVIDERS` key are unaffected by the chart rollback.

## Open points for plan-check

- None blocking. Carried decisions restated for the checker: exclude-with-log (service starts), first-valid-wins dedupe, raw-string parsing with `oauth_provider_list` unchanged (M1), L1 id cases in T002, Helm key named `api.oauthProviders` rendered via `toJson` with `existingSecret` required to carry `OAUTH_PROVIDERS` (L2). Log level `error` in `lifespan` follows the `untrusted_emails_urls` precedent at `main.py:63-70`; flag if the checker prefers `warning`.
