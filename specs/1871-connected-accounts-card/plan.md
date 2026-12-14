# Plan: Connected accounts card and identity cleanup (#1871)

**Spec**: `specs/1871-connected-accounts-card/spec.md` (Clarified, AC-1..AC-15, FR-001..FR-014; no open clarification markers)
**Areas**: `area:web-app`, `area:web-e2e`, `area:api-http` (`.agents/areas/README.md` globs; all three area files read)
**Conventions touched**: CONV-FE-04 (no new `useNavigate`; param handling via `useSearchParams` per `InboxPage.tsx:75` precedent; the callback page's existing `useNavigate` is a listed deviation and stays), CONV-FE-05 (`useCustom`/`useCustomMutation` for list/unlink; the one deliberate exception is the link-token mint, see Approach §5), CONV-FE-06 (`errorNotification: false` wherever the card shows the server `detail` itself), CONV-FE-07 (`OAuthIdentity` in `types.ts`; pure logic in a plain `.ts` module with relative `.ts` imports, tested by `node --test`), CONV-FE-08 (all new text via `t()` with `en` entries under `common.profile.connected_accounts.*`), CONV-AUTH-04 (no new route; `/oauth/callback` stays in the public set), CONV-AUTH-05 (no new Refine resource, no `PERMISSION_MAP` change; the backend session gate is the authority), CONV-AUTH-06 (the card reads no tokens; only the callback exchange, which already owns token handling, branches on the outcome), CONV-API-03/04 (no new endpoints or error codes; mint stays 201, unlink stays 204, refusal stays the documented 409)

## Build-time precondition (re-verify before coding)

Rebase on `origin/dev` (base `c3ad3560` at plan time) and re-verify these surfaces with `grep` before writing code; if any differs, stop and revise this plan rather than adapting silently:

- `apps/api/src/api/routes/oauth.py`: `_error_redirect` + `ALLOWED_OAUTH_ERRORS`, the authorize invalid-link-token site (`return _error_redirect("invalid or expired link token")`), the callback link branch (`link_oauth_identity`, one-time `{"type": "linked", "provider": ...}` entry, `str(exc)` funnel), and `POST /token` returning `{"linked": True, "provider": ...}` for that entry type.
- `apps/web/src/components/AuthConfig.tsx`: `exchangeOAuthCode` (postCredentials → 2FA branch → promote/clear/setTokens/seed), the module-level `consumedCode` latch, and `OAuthCallbackPage` navigation via `afterAuthRedirect()`.
- `apps/api/tests/test_oauth_linking.py`: `_redirect_error` helper (parses the `error` query param from any path — line 150) and the existing link-failure assertions at lines 285, 352, 386, 415 (none pin the `/login` path today).
- `apps/web/e2e/mock-api.ts`: `/auth/config` answers `providers: []`; spec-local routes registered after `mockApi()` win (`apps/web/e2e/member-settings.spec.ts:48-50` precedent).

## Approach

### 1. Backend: link-mode failures return to the profile page

In `apps/api/src/api/routes/oauth.py`, add a sibling helper `_link_error_redirect(detail)` next to `_error_redirect`: same allowlist masking (`ALLOWED_OAUTH_ERRORS`, anything else becomes `"sign-in failed"`), same 302, but the destination is `{FRONTEND_URL}/settings/profile/security?error=<masked>`. Use it at exactly the two link-mode sites: (a) authorize start, when `consume_link_token` raises and a `?link=` param was presented; (b) the callback link branch, when `link_oauth_identity` raises `AuthError` (already-linked detail passes the allowlist verbatim; inactive/not-found details mask to the generic message, exactly as today). Every non-linking sign-in failure keeps `_error_redirect` to `/login`. Limiter charges and audit behaviour are unchanged. This is the whole backend change: no endpoint, schema, code, or settings change.

### 2. Types and i18n (web)

- `apps/web/src/types.ts`: add `OAuthIdentity` mirroring the list endpoint items — `{ id: string; provider: string; email: string | null; created_at: string | null }` (backend serializes `created_at` with `iso_or_none`; `formatDate` already renders `null` as `—`).
- `apps/web/src/i18n/locales/en/common.json`: add a `profile.connected_accounts` object (title, description, provider/email/linked column labels, empty, no_email, link_with `{{provider}}`, unlink, unlink_title, unlink_description, unlink_confirm, linked_success `{{provider}}`, unlink_success, load_failed, retry, loading, and the three link-error messages for already-linked / invalid-token / generic). Keys only in `en`; the pseudo-locale is generated. Existing hardcoded strings in `SecuritySection.tsx` are not migrated by this issue.

### 3. Pure helpers (web, unit-tested)

New `apps/web/src/pages/settings/profile/sections/connected-accounts.ts` (no runtime imports; `import type` only):

- `identityEmail(email)` → trimmed email or `null` (component renders the localized no-email fallback for `null`).
- `providerLabel(providers, providerId)` → matching `display_name` from the auth-config provider list, else the raw id.
- `parseLinkOutcome(search)` → `{ kind: "linked", provider } | { kind: "error", error: "already_linked" | "invalid_token" | "generic" } | null`. Known backend allowlist strings map to the specific kinds; any other `error` value maps to `generic` (never render an arbitrary query value as page text); `error` wins if both params are present (cannot happen from the backend; defined and tested).

In `apps/web/src/components/oauth-callback.ts` (where the callback page's pure helpers already live and are tested):

- `oauthExchangeOutcome(data)` → `{ linked: true, provider } | { linked: false }` guard on the token-exchange response (`linked === true` with a string `provider`, defaulting to `""`).
- `oauthLinkedProfileHref(provider)` → `/settings/profile/security?linked=<encoded provider>`.

Extend `apps/web/src/components/oauth-callback.test.ts` for both.

### 4. Callback page: consume the linked outcome without touching the session

In `apps/web/src/components/AuthConfig.tsx`:

- `exchangeOAuthCode` currently wraps the exchange in `postCredentials` (which calls `resetSessionState()`: clears workspace selection, active workspace id, and the persisted identity — but not the access token) before knowing the outcome. For a linked exchange that teardown must not happen, and `tokenStore.setTokens(data.access_token)` must not run (there is no access token in the linked response). Restructure: send the exchange with a plain `httpClient.post` (same URL/body, `use_cookies: true`); classify with `oauthExchangeOutcome`; if linked, return `{ linkedProvider: provider }` immediately — no reset, no cache clear, no `setTokens`, no `/auth/me`, no `lastSigninStore.promotePending()`. If not linked, call `resetSessionState()` before the existing clear/setTokens/seed sequence, preserving every postcondition of the tokens/2FA branches (the exchange endpoint itself ignores workspace headers, so resetting after the response but before any authenticated call keeps the ordering guarantee `postCredentials` exists for). On exchange failure (throw), also `resetSessionState()` before rethrowing, preserving today's failure semantics. Keep the why in a short comment at the branch.
- `OAuthCallbackPage`: on `{ linkedProvider }`, re-stamp `consumedCode.session` with the current (unchanged) access token — same remount-latch logic as the tokens branch — then `navigate(oauthLinkedProfileHref(provider), { replace: true })`. The 2FA and tokens branches are untouched.

### 5. Connected accounts card

New `apps/web/src/pages/settings/profile/sections/ConnectedAccountsCard.tsx`, structurally mirroring the sibling `WorkspacesSection.tsx` (same directory: `useCustom` list, `query.isPending`/`isError` states, `useCustomMutation` delete, `Dialog` confirm, `toast`, `formatDate`) and the sessions table in `SecuritySection.tsx`. Rendered at the end of the own-profile `SecuritySection.tsx`; the member-editor section (`pages/settings/user/sections/SecuritySection.tsx`) is not touched, so AC-12 holds by construction.

- **List**: `useCustom<OAuthIdentity[]>({ url: "auth/oauth/identities", method: "get" })`. Pending → loading text; error → `role="alert"` message plus a retry button calling `list.query.refetch()`; empty → empty-state text; rows → table with provider (`providerLabel` against the auth-config providers), email (`identityEmail` or the no-email fallback), linked date (`formatDate(created_at)`), and an Unlink button per row (per-row pending is the dialog confirm button's disabled state, since one dialog serves all rows — the `WorkspacesSection` `leaving` pattern).
- **Providers**: `useAuthConfig()` from `@/components/AuthConfig`; `providers = config?.providers ?? []` renders link buttons only when non-empty (covers both deconfigured and config-load-failure, AC-11).
- **Link start**: one handler per provider button. Mint with `httpClient.post(\`${API_URL}/auth/oauth/identities/link-token\`, {}, { headers: { "X-Requested-With": "XMLHttpRequest" } })` from `@/providers/dataProvider`, then `window.location.assign(\`${API_URL}/auth/oauth/${encodeURIComponent(id)}/authorize?link=${encodeURIComponent(token)}\`)` (the `SsoButtons` navigation pattern). Disable the button while minting; on mint failure toast the server message and stay. Deliberate CONV-FE-05 exception, documented in a one-line comment: the backend requires the CSRF header on this mint, the dataProvider's custom path does not set `X-Requested-With`, and the two existing explicit-header call sites (`authProvider.post`, `tryRefresh`) set it at the call site; `httpClient` is already the pattern in `WorkspaceExportCard.tsx`/`AuthConfig.tsx`. Before settling, the builder checks whether `@refinedev/simple-rest` 6.0.1 custom forwards per-call headers; if it cleanly does, prefer `useCustomMutation` with the header and drop the exception — either way the header must be sent and the e2e asserts it. The token lives only in a local variable until navigation (FR-014) and all mint+navigate logic stays in this one handler so #2037's browser-binding change remains local.
- **Unlink**: `Dialog` (no `AlertDialog` exists in `components/ui/`) naming the provider/email, confirm via `useCustomMutation` delete on `auth/oauth/identities/${id}` with `errorNotification: false`. Success → close dialog, success toast, `list.query.refetch()`. Failure → close dialog, `errorMessage(e)` toast (surfaces the 409 `oauth_last_sign_in_method` detail and 404s verbatim), row untouched — no optimistic removal anywhere.
- **Return params**: on mount, `parseLinkOutcome(window.location.search)` (via `useSearchParams`, `InboxPage.tsx:75` precedent) fires exactly one toast (ref-guarded against StrictMode double effects): linked → success toast with `providerLabel(...)`; error → the mapped localized message. Then strip both params with `setSearchParams({}, { replace: true })` so refresh/back cannot replay the toast. A fresh mount fetch already includes the newly linked identity; no extra refetch needed for the linked case.

### 6. E2E (mocked API, no backend)

New `apps/web/e2e/connected-accounts.spec.ts`. Register `mockApi(page, { signedIn: true })` first, then spec-local `page.route` handlers (later registration wins, `member-settings.spec.ts` precedent): identities GET/DELETE (stateful closure so the post-unlink refetch returns the shortened list), `/auth/config` override with one provider, link-token POST (asserts the `x-requested-with` request header, returns `{ link_token }` 201), authorize GET fulfilled with a 302 to `/oauth/callback?code=…` on the test origin, and `/auth/oauth/token` returning `{ linked: true, provider }` for the round-trip test. Scenarios per AC-1..AC-12 (loading via a delayed handler, error+retry via a flip-after-first-response handler, member-editor absence reusing the target-profile stubs from `member-settings.spec.ts`). No `mock-api.ts` change needed for a single spec (web-e2e area convention: shared routes go in `mock-api.ts`; this spec's routes are its own).

## Data and contract changes

- Backend redirect contract (link-mode failures only): 302 `Location` changes from `{FRONTEND_URL}/login?error=<allowlisted>` to `{FRONTEND_URL}/settings/profile/security?error=<allowlisted>` at the authorize invalid-token site and the callback link-failure site. Allowlist, masking, status code, limiter, and audit behaviour unchanged; non-linking failures unchanged.
- Frontend consumes two new query params on `/settings/profile/security`: `linked=<providerId>` and `error=<allowlisted message>` (success path) — both produced by the changes above.
- `POST /auth/oauth/token` linked outcome (`{linked: true, provider}`) already exists from #1867; this issue consumes it. List/mint/unlink endpoints unchanged.
- No schema, migration, settings, env, or dependency changes. `types.ts` gains `OAuthIdentity` only.

## Test plan (tests first, per AC)

| AC | Test |
|---|---|
| AC-1, AC-2, AC-10 (load states) | `connected-accounts.test.ts` (label/fallback helpers) + e2e list and empty scenarios |
| AC-3 | e2e: mint request header asserted, authorize navigation URL asserted with ticket, ticket text absent from the page |
| AC-4 | `oauth-callback.test.ts` (outcome guard + href) + e2e full round trip (seeded authorize 302 → callback exchange `{linked}` → lands on profile security, toast, row present, still signed in) |
| AC-5, AC-6 | Backend: new assertions in `test_oauth_linking.py` on the 302 Location path + error param (already-linked callback; replayed authorize token; generic masked via the existing deleted-user test extended with a path assertion). Frontend half: e2e direct-param toast scenarios |
| AC-7, AC-8, AC-9 | e2e unlink: cancel sends no DELETE; confirm 204 removes row after refetch; mocked 409 `{detail}` shows the refusal text and keeps the row (backend refusal itself already covered by #1867 tests) |
| AC-10 | e2e: delayed list shows loading; 500 shows error + retry; retry succeeds. Non-refusal DELETE failure keeps the row |
| AC-11 | e2e with `mockApi` default config (`providers: []`): list renders, no link button |
| AC-12 | e2e member-editor scenario (no card rendered for another user) |
| AC-13 | Existing `e2e/oauth-callback.spec.ts` and `oauth-callback.test.ts` pass unchanged (regression run in the gate) |
| AC-14 | The shared e2e fixtures' missing-key guard (all specs) plus a pseudo-locale render assert in the new spec |
| AC-15 | Existing `test_delete_account_removes_identities_and_frees_identity` and `test_delete_account_superuser_removes_identities_and_frees_identity` run green on the build base — verification only, no new code (task T004 records the result before implementation starts) |

**Smoke test**: `cd apps/web && npx playwright test e2e/connected-accounts.spec.ts e2e/oauth-callback.spec.ts` (default Playwright config starts its own dev server on port 5317 — the smallest real run of the built SPA exercising the full round trip), plus `cd apps/api && uv run pytest tests/test_oauth_linking.py -q`.

**Quality gate** (commands from the root `Makefile` targets and `.agents/areas/*` checks): `make api-lint`, `make api-test`, `make web-build`, `make web-test`, and the targeted e2e smoke above (`make web-test-e2e` runs the full suite; CI runs e2e on pushes to `main` per `web-e2e.md`, so the targeted run is the PR-time evidence).

## Risks

1. **Session damage from the linked exchange (highest).** Branching after the response means the tokens/2FA paths reset session state at a different point than `postCredentials` does today. Mitigation: reset before any authenticated call on every non-linked path (success and failure), never on the linked path; AC-13 regression specs (existing callback e2e) must pass unchanged; the e2e round trip asserts the user is still signed in after linking.
2. **Callback latch on remount.** The linked branch must re-stamp `consumedCode.session` with the unchanged token or a remount reads as a missing code. Covered by mirroring the tokens branch and by `oauth-callback.test.ts` additions.
3. **CSRF header mechanism.** If simple-rest custom does not forward headers, the card uses the documented `httpClient` call-site pattern instead; either way the e2e asserts the header on the mint request and the backend test `test_link_token_mint_requires_csrf_header` (already green from #1867) guards the server side.
4. **Redirect change leaking into sign-in flows.** The new helper is used only where a `?link=` ticket was presented or the server-side state entry marks link mode; non-linking failures keep `/login`. Existing tests asserting error params (lines 285/352/386/415) must keep passing; new tests pin the profile path only for link-mode sites.
5. **Toast double-fire / param replay.** Ref-guard plus immediate param stripping; e2e asserts the cleaned URL after navigation.
6. **#2037 drift.** If browser-binding lands before build, the mint+navigate handler is the single seam to adapt; the build-time precondition re-check covers the authorize contract.
7. **Mock-handler ordering in e2e.** Spec-local routes must be registered after `mockApi()`; the config override and token-exchange override depend on it.

## Rollback

Single PR revert. No migrations, no persisted-data changes, no settings: identities linked while the feature was live remain ordinary backend rows. Reverting restores link failures to the `/login` destination and removes the card and callback branch together; the two changes are mutually dependent (frontend param consumption and backend destination) and must revert as one.
