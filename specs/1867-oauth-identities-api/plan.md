# Plan: Identities API for SSO account linking and unlinking (#1867)

**Spec**: `specs/1867-oauth-identities-api/spec.md` (Clarified, AC-1..AC-9, FR-001..FR-013; no open clarification markers)
**Areas**: `area:api-http`, `area:api-domain` (`.agents/areas/README.md` globs; both area files read)
**Conventions touched**: CONV-API-01 (oauth router already mounted with `prefix=API` in `main.py:227`; no mount change), CONV-API-03 (mint 201, unlink 204), CONV-API-04 (`ApiError` + `api_error`, codes documented in `docs/API_ERRORS.md`), CONV-API-05 (`uuid_or_404` for the unlink id), CONV-API-06 (`iso_or_none` for `created_at`), CONV-API-02 (list deviation, see Approach §3), CONV-DATA-02/03 (model + 14-digit migration via `make db-new`), CONV-DATA-05 (service commits its own unit of work), CONV-DATA-06 (`settings.auth_password_enabled` read via `settings` in `services/auth.py`, already imported there)
**Milestone/Admission**: Gate 0 — issue is in milestone "02 - Auth & Account Security". Gate 1 — identity/account plumbing. Gate 2 — 14-digit migration id (D-04), no rename/move under `apps/`, no project-owned path touched, server-side session gate (not UI). Gate 3 — follows CONVENTIONS; no deviation entry needed if the CONV-API-02 note in §3 is accepted (flagged for plan-check).

## Dependency precondition (build-time gate)

This builds **after** #1863 and #1864 merge. At build start, rebase on `origin/dev` (containing both) and re-verify these surfaces before writing code; if either surface differs, stop and revise this plan rather than adapting silently:

- #1864: `oauth_state` cookie set at authorize / checked at callback, nonce in the state entry and verified in `claims_from_id_token`. The callback link branch sits **after** the cookie check and token exchange and **before** `upsert_oauth_user`.
- #1863: `upsert_oauth_user` email fallback is gated on verified email. The link path never calls it.
- `build_authorize_url`: preserve whatever return contract #1864 landed (current `dev` returns `str`; PR #39 returned `(state, url)`). Only add the `link_user_id` keyword and the state-entry field. Do not revert #1864's cookie/nonce wiring in `routes/oauth.py`.

## PR #39 reuse and drift

Reuse by reading the PR #39 diff (`gh pr diff 39`), not by rebasing its branch. API files only; web files and `docs/review/pr-39-login.png` are #1871/out of scope.

| PR #39 piece | Current `dev` (8208ef9d) | Plan adaptation |
|---|---|---|
| Migration `0021_oauth_accounts_email.py`, `down_revision="0020"` | Numbered ids stop at `0020`; latest head is `20261213034000_support_user_designation` | Regenerate with `make db-new m="oauth accounts email"` (14-digit id, CONV-DATA-03); keep upgrade/downgrade shape (add/drop nullable `email`) |
| `build_authorize_url(...) -> tuple[str, str]` + `link_user_id` kwarg | Returns `str`, no link kwarg (`services/oauth.py:199`) | Add kwarg + state-entry field; keep the return contract #1864 landed (see precondition) |
| Identity routes used `Depends(get_current_user)` | `require_session_user` exists (`api/deps.py:131`, API keys → 403 `api_key_not_allowed`) | Use `require_session_user` on all three identity routes (issue/AC-3) |
| Unlink guard: sole identity + no password hash → refuse | Same shape needed, plus `AUTH_PASSWORD_ENABLED=false` case | Guard: refuse when no other identity remains AND NOT (password hash present AND `settings.auth_password_enabled`) |
| Unlink errors raised as bare `HTTPException(400)` | CONV-API-04 forbids bare `HTTPException`; `test_error_codes.py` enforces documented codes | Service raises `AuthError(msg, code=...)`; route maps via `api_error` with explicit statuses (see Contracts) |
| List sorted by `created_at` only; returned raw datetimes | CONV-API-06 requires UTC-offset serialization | Order by `(created_at, id)`; serialize with `iso_or_none` |
| List route called `AuthService(db)` without bus | `AuthService(session, bus=None)`; audit is no-op without bus | Pass `container.bus` on every route (link/unlink audit must not silently no-op) |
| Callback link branch, `{"type": "linked"}` one-time code, token endpoint `linked: true` | No link branch; token endpoint handles `2fa`/`tokens` only | Reuse as-is, placed before workspace-join/2FA/token issue |
| `profiles.py` explicit `OAuthAccount` delete in both paths | Neither path deletes `OAuthAccount` (relies on FK cascade; no `PRAGMA foreign_keys` anywhere in `src/` or tests) | Reuse as-is in both `delete_account` and `delete_account_superuser` |
| Review findings on PR #39 (malformed `link_id` 500, unlink audit dropped, sort tiebreaker, race 500, raw `link_id` compare) | `uuid_or_404` exists (`api/deps.py:35`); `consume_state` is single-use precedent | Fixes baked in: `uuid_or_404` before service call, guard compares resolved `link.id`, `IntegrityError` race handled in link service, bus passed everywhere |

## Approach

### 1. Model and migration

Add nullable `email: Mapped[str | None] = mapped_column(String(320), nullable=True)` to `OAuthAccount` in `apps/api/src/models/oauth.py` (no `models/__init__.py` change — class already exported; no new importers). Comment states it is the provider-reported email at connect time, display only, not an identity key. Existing rows get `NULL`; no backfill. Generate the migration **after** `cd apps/api && uv run alembic upgrade heads`, then root `make db-new m="oauth accounts email"`. Review the generated file: single `add_column`, no drops, `down_revision` = the then-current single head (re-check with `make db-check` before and after; #1863/#1864 add no migrations, but a parallel milestone branch might).

### 2. OAuth service: link token (in `apps/api/src/services/oauth.py`)

- `LINK_TTL_HINT = "oauth:link:"` beside `STATE_TTL_HINT`/`CODE_TTL_HINT`.
- `mint_link_token(cache, user_id) -> str`: `secrets.token_urlsafe(32)`, `cache.set(LINK_TTL_HINT + token, {"user_id": user_id})`. Expiry is the shared container cache TTL (300s, `container.py` `PROVIDER_CACHE_TTL_SECONDS`) — same lifetime class as state/one-time codes; `TtlCache.set` has no per-entry TTL, so no cache change.
- `consume_link_token(cache, token) -> str`: get → delete (single-use even on a malformed entry, mirroring `consume_state`) → validate dict with `user_id`, else `OAuthError("invalid or expired link token", code="oauth_link_token_invalid")`.
- `build_authorize_url(..., *, link_user_id: str | None = None)`: when set, store `link_user_id` in the `STATE_TTL_HINT` entry. Return contract unchanged from #1864's landing (see precondition).

### 3. Routes (all in existing `apps/api/src/api/routes/oauth.py`; no new file, no `main.py` change)

Decision: reuse `routes/oauth.py` instead of a new `routes/identities.py`. The authorize/callback handlers the link branch hooks into already live there; a new router would need a `main.py` edit-point change (Admission Gate 2) and would sit next to `/{provider_id}/authorize` patterns for no benefit. PR #39 also put them here. Place the three identity routes above `/{provider_id}/authorize` so literal `identities` segments precede the provider parameter.

- `POST /identities/link-token` (201): `Depends(require_session_user)`, rate limiter `check(f"oauth:{ip}:link")`, `require_csrf(request)` (PR #39 retained; minting is the silent-commit step), returns `{"link_token": mint_link_token(container.cache, user.id)}`.
- `GET /identities`: `Depends(require_session_user)`, returns the caller's identities as a JSON array with `X-Total-Count` set to the row count. No `parse_query`/`apply_query`: this is a fixed-order own-account list (like the `GET /members/support-users` deviation named in CONVENTIONS), not a Refine resource list; the issue requires only a stable sort. Flagged for plan-check.
- `DELETE /identities/{link_id}` (204): `Depends(require_session_user)`, `uuid_or_404(link_id, "OAuth identity")` first (malformed → 404, never 500), then service unlink with `container.bus`. No extra CSRF check — follows the existing session-only `DELETE /auth/sessions/{id}` pattern.
- `GET /{provider_id}/authorize?link=<token>`: when `link` is present, `consume_link_token` (errors join `ALLOWED_OAUTH_ERRORS` as `"invalid or expired link token"`) and pass `link_user_id` to `build_authorize_url`. The route itself stays unauthenticated — the token plus #1864's browser-bound cookie are the gates.
- Callback: after `consume_state`, #1864 cookie check, exchange, and `normalize_identity`, if `saved.get("link_user_id")` is set, call `AuthService.link_oauth_identity(...)` and nothing else on the sign-in path: no `upsert_oauth_user`, no workspace join, no 2FA branch, no `issue_tokens`. Success parks `{"type": "linked", "provider": provider_id}` under the one-time-code cache key and redirects to the frontend callback. `AuthError` with code `oauth_identity_linked` redirects with that exact message added to `ALLOWED_OAUTH_ERRORS`.
- `POST /token`: handle entry `type == "linked"` → `{"linked": True, "provider": entry.get("provider")}`, no tokens, no cookie set. Placed beside the existing `2fa` branch.

### 4. Auth service: list/link/unlink (in `apps/api/src/services/auth.py`, beside `upsert_oauth_user`)

- `list_oauth_identities(user_id)`: `select(OAuthAccount).where(user_id=...).order_by(created_at, id)`.
- `link_oauth_identity(*, user_id, provider, subject, email)`: load user (missing → `AuthError` code `oauth_identity_not_found`; inactive → existing-style `account_inactive`). Existing `(provider, subject)` row: different user → `AuthError("this sign-in is already linked to another account", code="oauth_identity_linked")` (already documented in `docs/API_ERRORS.md`); same user → fill `email` if unset, commit, return (idempotent, no audit). No row → insert with `email`, commit; on `IntegrityError` roll back and re-read (race: different user → `oauth_identity_linked`; same user → return existing). On success `publish_audit(bus, workspace_id=None, resource_type="user", resource_id=user_id, action="user.oauth_linked", actor_user_id=user_id, details={"provider": provider})`. No subject/email in details. This method never calls `get_by_email`.
- `unlink_oauth_identity(*, user_id, link_id)`: load link; missing or `link.user_id != user_id` → `AuthError(code="oauth_identity_not_found")`. Remaining identities = list minus `link.id` (resolved id, not the raw path string). `has_password_method = user is not None and bool(user.password_hash) and settings.auth_password_enabled`. If no remaining identity and no password method → `AuthError("set a password before unlinking your only sign-in method", code="oauth_last_sign_in_method")`. Else delete, commit, `publish_audit(..., action="user.oauth_unlinked", details={"provider": link.provider})` (capture provider before delete).

### 5. Account deletion cleanup (`apps/api/src/services/profiles.py`)

In both `delete_account` and `delete_account_superuser`, beside the existing explicit `UserProfile` delete: `delete(OAuthAccount).where(OAuthAccount.user_id == <id>)`, with the SQLite comment from PR #39 (no FK pragma enforcement, so the cascade never fires in tests; left-behind rows would block re-sign-in on `uq_oauth_provider_subject`). Import `OAuthAccount` at module top beside the other model imports.

### 6. Error codes and docs

Route status mapping (via `api_error(status, exc)` keeping the service code): `oauth_identity_linked` → 409, `oauth_last_sign_in_method` → 409, `oauth_identity_not_found` → 404, `account_inactive` → 403 (matches its use in `upsert_oauth_user` callers), `oauth_link_token_invalid` → callback redirect path only (no JSON status). Add `oauth_last_sign_in_method`, `oauth_identity_not_found`, `oauth_link_token_invalid` rows to `docs/API_ERRORS.md` (CONV-API-04; `test_error_codes.py` fails on undocumented codes). `oauth_identity_linked` already documented — reuse, do not rename.

## Files to change

| Path | Change |
|---|---|
| `apps/api/src/models/oauth.py` | Nullable `email` column + comment (display snapshot, not a key) |
| `apps/api/alembic/versions/<14-digit>_oauth_accounts_email.py` | New migration via `make db-new`; add/drop column only |
| `apps/api/src/services/oauth.py` | `LINK_TTL_HINT`, `mint_link_token`, `consume_link_token`; `build_authorize_url` gains `link_user_id` kwarg stored in state entry |
| `apps/api/src/services/auth.py` | `list_oauth_identities`, `link_oauth_identity`, `unlink_oauth_identity` (audit via existing `publish_audit` import) |
| `apps/api/src/api/routes/oauth.py` | Three identity routes (`require_session_user`), authorize `?link=` consumption, callback link branch, `linked` token-exchange outcome, `ALLOWED_OAUTH_ERRORS` additions |
| `apps/api/src/services/profiles.py` | Explicit `OAuthAccount` delete in both account-deletion paths |
| `docs/API_ERRORS.md` | Document `oauth_last_sign_in_method`, `oauth_identity_not_found`, `oauth_link_token_invalid` |
| `apps/api/tests/test_oauth_linking.py` | New test file (below), adapted from PR #39's test file |

No change: `apps/api/src/main.py` (router already mounted), `apps/api/src/models/__init__.py`, `apps/api/src/settings.py` (no new setting; `auth_password_enabled` already exists), `apps/api/src/api/deps.py` (`require_session_user`/`uuid_or_404` reused unchanged), all web files (#1871).

## Data and contract changes

- Schema: `oauth_accounts.email VARCHAR(320) NULL`. Nullable, no server default needed for a new nullable column; downgrade drops the column (display data only; links keyed by `(provider, subject)` are unaffected).
- Public API (additive, under existing `/api/v1/auth/oauth` prefix, CONV-API-01): `POST .../identities/link-token` → 201 `{"link_token": str}`; `GET .../identities` → array of `{"id", "provider", "email", "created_at"}` + `X-Total-Count`; `DELETE .../identities/{id}` → 204. All three session-only (API key → 403 `api_key_not_allowed`, anonymous → 401).
- SSO flow: authorize gains optional `?link=`; callback with `link_user_id` in state attaches identity instead of signing in; one-time-code exchange gains `{"linked": true, "provider": ...}` outcome with no tokens. Opt-in via link token only — plain sign-in unchanged.
- Audit: new actions `user.oauth_linked` / `user.oauth_unlinked` on resource type `user`, details `{"provider": ...}` only.
- Config: none new. No new dependency.

## Test plan (tests first, per AC)

New file `apps/api/tests/test_oauth_linking.py`, reusing PR #39's structure and the existing helpers in `test_oauth.py` (`oauth_on` fixture pattern, `_mock_oauth` monkeypatching of `_discovery`/`exchange_code`/`fetch_userinfo`, `register_user`/`auth_headers` from `conftest.py`). Its own `_link_callback` helper seeds a state entry carrying `link_user_id` (copy of `_callback`'s seeding at `test_oauth.py:263`) and, once #1864 has landed, sends the matching `oauth_state` cookie the way the merged callback requires. Adapt PR #39 tests to current helpers; do not re-add PR #39's cookie tests (those are #1864's, in `test_oauth.py`/`test_auth_cookie.py`).

- AC-1: link completes → identity attached to the minted user, user count unchanged, token-exchange outcome is `linked` with no access/refresh token; then two same-provider (distinct subjects) + one other-provider link all attach to the one user. Other-provider = second entry in mocked `OAUTH_PROVIDERS` (extend the `oauth_on` providers JSON in this file).
- AC-2: unlink one of two identities (no password) → 204; unlink last → 409 `oauth_last_sign_in_method`, identity remains; with `monkeypatch.setattr(settings, "auth_password_enabled", False)` and a password hash set → still 409; with password hash and enabled → 204.
- AC-3: create an API key for a registered user (API-key creation pattern from `test_api_keys.py`/`test_invitations.py`), call list/mint/unlink with `Bearer <key>` → 403 `api_key_not_allowed` each; anonymous → 401 each.
- AC-4: identity linked to user A; link flow for user B → redirect error is the already-linked message (exact value, not substring — PR #39 review fix), A's link unchanged, no `user.oauth_linked` audit for B. Own re-link → success, still one row.
- AC-5: service-level test with `RecordingBus` (`tests/bus_doubles.py`): `link_oauth_identity`/`unlink_oauth_identity` emit `audit.entry.created` with actions `user.oauth_linked`/`user.oauth_unlinked`, details exactly `{"provider": ...}` (assert no `subject`/`email` keys).
- AC-6: deletion test against the test DB setup (`tests/conftest.py` builds schema via `Base.metadata.create_all` on a scratch SQLite file; grep confirms no `PRAGMA foreign_keys` in `src/` or tests, so FK cascade cannot pass this test): user with identity + a control identity belonging to another user; `delete_account` → caller's rows gone, control row remains; repeat through `delete_account_superuser`. Then link the freed `(provider, subject)` to a new user → succeeds.
- AC-7: list returns only caller's rows with provider/email/`created_at` (UTC offset present), identical order across two calls when rows share a timestamp (seed same-timestamp rows, rely on `id` tiebreaker), empty list for a fresh user.
- AC-8: mint → authorize with `?link=` twice → second is the invalid/expired redirect; expired token (advance/mocked cache or delete cache entry — assert the expired branch via `cache.delete` + get-miss equivalence is NOT enough: use a `TtlCache(ttl_seconds=0)`-style direct service test for mint/consume expiry) → refused, nothing linked. Also mint without CSRF header → 403 `csrf_rejected`.
- AC-9: unlink another user's identity → 404 `oauth_identity_not_found`, other link intact; unlink with id `"not-a-uuid"` → 404, never 500.

Setup task also verifies the test DB premise before implementation: `grep -rn "foreign_keys" apps/api/src apps/api/tests/conftest.py` prints nothing (already verified at plan time; re-verify at build time after rebase).

Smoke test: targeted run `cd apps/api && uv run --extra dev pytest tests/test_oauth_linking.py tests/test_oauth.py -q` plus `cd apps/api && uv run python -c "from src.main import app"` (route registration import smoke; no server, no network).

## Risks

- **#1864 signature drift**: if `build_authorize_url`'s return contract or the callback cookie check landed differently than planned, the link branch wiring changes. Mitigated by the build-time precondition check; residual risk is small extra diff in `routes/oauth.py` only.
- **Callback ordering**: putting the link branch after workspace-join/2FA would mint sessions for a link flow. Mitigated by AC-1 assertions (user count + no token fields) and explicit placement in Approach §3.
- **Migration head race**: another milestone branch merging first changes `down_revision`. Mitigated by regenerating/checking heads at build time (`make db-check`); 14-digit ids do not collide.
- **Unlink status choice (409)**: not dictated by the issue. Flagged for plan-check; changing it is a one-line route mapping change.
- **CONV-API-02 list shape**: plain array + `X-Total-Count` without `parse_query` is a deliberate deviation for a fixed-order own-account list. Flagged for plan-check.

## Rollback

Revert the PR and redeploy the previous API image. The migration is additive and nullable: rolling the code back while keeping the column is safe (old code ignores `email`; `(provider, subject)` uniqueness unchanged). Run the migration downgrade only if the column must go — it drops stored display emails only, no identity keys. Deployed-both-ways order is migrate-then-deploy only because new code writes `email`; old code on the new schema is fine, new code on the old schema is not. No data cleanup beyond that; no config to revert; frontend #1871 is a separate later change and is not affected by this rollback beyond the endpoints disappearing with the revert.

## Open points for plan-check

- Confirm `build_authorize_url` return-contract handling under #1864's landing (Approach §2 / precondition).
- Confirm the CONV-API-02 list deviation (plain array + `X-Total-Count`, no query parsing) or require `parse_query`/`apply_query`.
- Confirm 409 for `oauth_identity_linked` / `oauth_last_sign_in_method` and 404 for `oauth_identity_not_found`.
- Confirm no CSRF check on unlink (session DELETE precedent) while mint keeps `require_csrf`.
