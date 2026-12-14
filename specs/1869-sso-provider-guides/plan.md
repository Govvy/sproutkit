# Plan: Per-provider SSO setup guides and config reference (#1869)

Issue #1869, epic #1845 slice 3 docs bullet. Spec: `specs/1869-sso-provider-guides/spec.md`
(FR-001–FR-012, AC-1–AC-12). Branch `auto/1869`; spec head `694b4699` merged with
`origin/dev` (merge `fb6c775f`) so the plan documents landed behaviour only: #1863
auto-link is `14fbf776` (#2031), #1868 restrictions/`allow_signup`/claims is
`a219eef3` (#2032), provider validation is `579f5153` (#2020), state-cookie/nonce
is `8ebb4eb0` (#2024), #1919/#2018 session behaviour is `4e672f47`. Issues #1863
and #1868 are closed; `blocked` is no longer needed at plan/build.

Area context was present and read: `.agents/areas/README.md`, `.agents/areas/docs-agents.md`,
`.agents/areas/api-http.md`. `docs/ARCHITECTURE.md` and `apps/api/.env.example` sit in
`area:docs-agents` / `area:api-http` respectively; `docs/auth/**` is not covered by the
current `docs/*.md` docs-agents glob (see Files to change).

## Approach

Create a subject-grouped `docs/auth/` set (spec clarification: authentication-wide
content — config reference, restrictions, auto-link — is not provider-specific, so not
a providers directory; top-level `docs/` files are single-topic documents).

Files (lowercase slugs match the provider `id` values used in `OAUTH_PROVIDERS`
samples: `entra`/`google`/`github`/`okta`):

- `docs/auth/entra.md` — Microsoft Entra guide.
- `docs/auth/google.md` — Google Workspace guide.
- `docs/auth/github.md` — GitHub (and GitHub Enterprise Server) guide.
- `docs/auth/okta.md` — Okta guide, presented as generic OIDC (FR-005/AC-5).
- `docs/auth/configuration.md` — shared config reference: the AC-7 inventory
  (below), restriction semantics, auto-link policy, Helm delivery, and the
  shared troubleshooting section. Guides link to it; no separate index file —
  `docs/ARCHITECTURE.md` (FR-009) is the entry point that links all five files,
  and there is no docs index to extend (no `mkdocs.yml`, no `docs/README.md`;
  root `README.md` links only `docs/ARCHITECTURE.md`).

### Shared guide template (every provider guide, in this order)

1. Prerequisites — provider tenant/account and admin rights needed; deployment
   API base URL and `FRONTEND_URL` known before starting.
2. Redirect URIs — local-dev and production register values (pattern below).
3. Provider-side registration steps — numbered console steps for that provider.
4. Required scopes and claims — table (scope string; claims the code reads).
5. Configuration sample — one placeholder-only `OAUTH_PROVIDERS` entry for the
   provider plus any relevant global (`"..."`, `"<tenant-id>"`, `"<domain>"`,
   `"<client-id>"` placeholders only; AC-8/AC-12).
6. Restrictions for this provider — table of applicable keys, default when
   absent, effect when set; generic-rejection sentence (FR-003/AC-3).
7. Auto-link policy — short restatement of the email-link/provision rule plus a
   link to `configuration.md#auto-link-policy` (FR-004/AC-4).
8. Verification — startup log has no `oauth provider rejected:` line for the
   entry, `GET /api/v1/auth/config` lists the provider, sign-in button appears,
   test sign-in succeeds (FR-002/AC-1).
9. If sign-in fails — two to four provider-specific bullets, each naming the
   configuration fact to check, plus a link to
   `configuration.md#troubleshooting-generic-sign-in-failures` (FR-011/AC-11).

### Verified landed behaviour the documents must state

Every claim below was read in the merged tree; the build writes only these facts.

- **Redirect URI pattern (AC-2).** Registration target is the API callback,
  built at `apps/api/src/api/routes/oauth.py:70-71`
  (`f"{request.base_url}api/v1/auth/oauth/{provider_id}/callback"`), router
  prefix `/auth/oauth` (`routes/oauth.py:59`) mounted under `/api/v1`
  (`apps/api/src/main.py:227-231`).
  - Dev: `http://localhost:8000/api/v1/auth/oauth/<id>/callback`
    (API port 8000 per `AGENTS.md` dev-stack ports; with `API_PORT=`/`VITE_API_URL`
    overrides the registered value is the API origin the browser's authorize
    request actually hits — guides state the pattern first, then the default).
  - Prod: `https://<api-host>/api/v1/auth/oauth/<id>/callback`.
  - Never register the frontend path: `{FRONTEND_URL}/oauth/callback`
    (`routes/oauth.py:74-77`, web route `apps/web/src/App.tsx:317`) is the
    internal one-time-code handoff after the API callback, not a provider
    redirect URI.
- **Startup validation, advertise-valid-only (AC-9/AC-11).**
  `validated_oauth_providers()` (`apps/api/src/services/oauth.py:169-247`)
  rejects, with secret-free reasons: invalid/non-list JSON, non-object entry,
  missing/invalid `id`, missing client credentials, no usable endpoints
  (need `discovery_url` or `issuer`, or both `authorize_url` and `token_url`),
  wrongly shaped policy keys, `allowed_github_orgs` without `orgs_url`,
  untrusted `orgs_url`, duplicate `id`. `apps/api/src/main.py:63-65` logs each
  as `oauth provider rejected: ...` at startup. `GET /auth/config`
  (`apps/api/src/api/routes/auth.py:137-149`) advertises only valid providers
  (`id`, `display_name`) plus `registration_enabled`/`password_enabled`/
  `oauth_enabled`. A missing button therefore means "not advertised" — check
  the startup log first (spec edge case).
- **Auto-link (AC-4, #1863 landed).** Env key
  `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY`, settings default `True`
  (`apps/api/src/settings.py:162`), commented in `.env.example:187-196`. Gate in
  `apps/api/src/services/auth.py:200-219` (`upsert_oauth_user`, docstring
  `:166-176`): under the default `true`, first-connect email linking and new
  provisioning require the provider to affirmatively assert a verified email,
  and a password account whose local email is unverified
  (`password_hash` set, `email_verified_at is None`) cannot be claimed by SSO
  email. `false` (permissive) restores link/provision on any asserted email
  and allows claiming that unverified password account, including the
  `SUPERADMIN_EMAIL` bootstrap risk stated in `.env.example:191-195` — the
  guides present `false` as a hijack risk, not a neutral option. Wording
  caution for build: an already-linked `(provider, subject)` identity signs in
  by subject before the email gate (`services/auth.py:183-199`); guides
  describe the email-link/provision path and must not claim the gate breaks an
  existing subject link.
- **Restrictions (AC-3, #1868 landed).** Per-provider keys on the same
  `OAUTH_PROVIDERS` entry (`ProviderConfig` `services/oauth.py:74-92`; parsing
  and normalisation — strip/lowercase, leading `@` dropped for domains/hd,
  trailing `.` dropped for domains — `:123-165`):
  - `allowed_email_domains` — all providers; absent/empty = unrestricted;
    else the email domain (after the last `@`, lowercased) must be listed
    (`provider_restriction_failure` `services/oauth.py:941-945`).
  - `allowed_hd` — Google hosted-domain claim `hd`; a signed-claims `hd`
    governs including a present non-string value (fail-closed when
    restricted), else the userinfo `hd` (`:992-998`); check at `:946-948`.
    The code applies any configured key generically, so the Google guide
    documents it as requiring an `hd` claim; other guides note it is
    claim-dependent.
  - `allowed_tids` — Entra tenant id from the signed `tid` claim only
    (`:999`, check `:949-951`).
  - `allowed_github_orgs` + `orgs_url` — GitHub membership; `orgs_url`
    required and https/trusted-origin checked at startup (`:157-160`);
    fetched with the sign-in access token (`fetch_org_logins` `:854-918`),
    needs operator-supplied `read:org` scope — no code appends it, and a
    token without it fails closed. Check order is domain → hd → tid → org
    (`:930-963`), so the org fetch runs only after local checks pass
    (`routes/oauth.py:236-252`).
  - `allow_signup` — JSON boolean; absent (`None`) inherits
    `AUTH_ALLOW_REGISTRATION`, present wins in both directions
    (`services/auth.py:221-224`); existing accounts are unaffected
    (`services/auth.py:175-176`). A non-boolean value rejects the entry at
    startup (`services/oauth.py:155-156`).
  Restrictions run after identity verification and before any provisioning,
  linking, or returning-user shortcut, including for returning users
  (`routes/oauth.py:236-245`, `.env.example:176-178`). Unknown/misspelled entry
  keys are ignored (a misspelled restriction leaves the provider
  unrestricted) — troubleshooting must say this (`services/oauth.py:123-124`
  docstring; `.env.example:174-175`).
  Rejections are generic: the browser gets `sign-in failed`
  (`ALLOWED_OAUTH_ERRORS` `routes/oauth.py:80-94`; distinct allowed message
  `registration is disabled` only for the signup-disabled case). Audit
  (`_audit_oauth_exit` `routes/oauth.py:108-142`): action
  `user.oauth_sign_in_rejected` with reason category `domain|hd|tid|org|signup`,
  or `user.oauth_sign_in_failed`/`failure`; details carry provider, reason and
  claimed email/subject — never an allowlist value. Guides state this and
  never instruct disclosing allowlist contents (AC-11).
- **Entra (AC-6).** Per-tenant path only. `common`/`organizations` multi-party
  issuers are deliberately unsupported: tokens are issuer-pinned exactly
  (trailing slash normalised), and the code comment at
  `services/oauth.py:565-569` says to configure one entry per tenant with that
  tenant's issuer; its discovery URL is
  `https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration`
  (`.env.example` Entra shape). Tokens from another tenant fail generically.
  `allowed_tids` is defence in depth on top of the pin. Email fallback:
  `preferred_username`, then `upn`, first email-shaped string only
  (`services/oauth.py:983-989`).
- **Google (AC-3).** Discovery
  `https://accounts.google.com/.well-known/openid-configuration`; scopes
  default `openid email profile` (`DEFAULT_SCOPES` `services/oauth.py:38`);
  `hd` claim as above.
- **GitHub (AC-3).** Non-OIDC explicit endpoints (`authorize_url`, `token_url`,
  `userinfo_url`); scopes must include `user:email` for the private-email
  lookup (`emails_url` → `/user/emails`, primary verified address; without it
  a private-email account gets the generic failure). Add `read:org` only when
  `allowed_github_orgs` is used. GitHub Enterprise Server: same shape under
  `https://<host>/api/v3/` with a distinct `id` (callback segment), as already
  documented in `.env.example`. Under the auto-link default, a profile email
  with no `emails_url` to confirm it carries no verified signal and fails
  closed (`.env.example:191-193`).
- **Okta (AC-5).** Generic OIDC only: `issuer`
  `https://<domain>/oauth2/default` (discovery appended as
  `<issuer>/.well-known/openid-configuration`, `services/oauth.py:288`) or an
  explicit `discovery_url`; no Okta-specific code path or setting exists.
- **Providers without discovery.** Explicit endpoint URLs skip discovery
  (`_discovery` `services/oauth.py:280-287`); `issuer` is optional and, when
  set, pinned against the discovery document's issuer
  (`services/oauth.py:560-579`).
- **State/PKCE/nonce/cookie (troubleshooting only, no operator action).**
  Authorization always sends PKCE S256 (`code_challenge`/`code_challenge_method`,
  `services/oauth.py:363-364`), a server-side `state`, and a `nonce`
  (`:344-352`); the callback checks the `oauth_state` cookie against the
  server-side entry (`routes/oauth.py:193-197`, cookie HttpOnly/`SameSite=Lax`,
  path `/api/v1/auth/oauth`, 300 s, `apps/api/src/core/security/cookies.py:95-114`)
  and verifies the id_token nonce (`services/oauth.py:626-627`). User-visible
  effect to document: start and finish sign-in in the same browser with
  cookies enabled and promptly; a stripped/mismatched cookie or expired state
  surfaces as the generic failure / `invalid or expired state`.
- **Helm delivery (AC-7).** `infra/helm/sproutkit/values.yaml:21-33` already
  lists every entry key (verified: all 18 below, plus the `read:org` note);
  `templates/secret.yaml:14` writes `api.oauthProviders` as `OAUTH_PROVIDERS`
  into the chart-generated secret, and `templates/deployment-api.yaml` loads
  it via `envFrom` secretRef — with `existingSecret` set, the operator's
  secret must itself carry the `OAUTH_PROVIDERS` key
  (`values.yaml:43-44`). Gap to plan: no values field sets
  `AUTH_ALLOW_REGISTRATION`, `AUTH_PASSWORD_ENABLED`, or
  `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY`; non-default values of those globals
  are supplied through the secret (`envFrom`). The reference states this; the
  code/templates do not change.
- **Architecture session paragraph (AC-10, #2021 folded in).** Current stale
  text at `docs/ARCHITECTURE.md:118` claims boot refresh is "skipped entirely
  when the `tf_has_session` marker is absent". Landed #2018 behaviour
  (`apps/web/src/providers/dataProvider.ts:79-82`): `ensureSession()` always
  attempts one refresh through the shared single-flight helper; the cookie is
  HttpOnly so only the server can say whether a session is live; a
  logged-out boot costs one 401 and the user lands on sign-in. The web test
  pins "no marker gate remains" (`apps/web/src/providers/tokenExpiry.test.ts:56-60`).

### AC-7 config inventory (exact, from the merged tree)

Scope rule stated at the top of `configuration.md`: the SSO variable set is the
five globals plus the eighteen `OAUTH_PROVIDERS` entry keys below (FR-007).
Other `.env.example` variables that merely touch auth
(`CORS_ORIGINS`, `REFRESH_COOKIE_*`, `SUPERADMIN_EMAIL`, rate-limit vars) are
not SSO provider configuration and are not inventory rows; `SUPERADMIN_EMAIL`
is mentioned only inside the auto-link `false` risk note, as in
`.env.example:191-195`.

Global variables (`.env.example` line, settings default):

| Variable | In `.env.example` | Default/effect |
|---|---|---|
| `FRONTEND_URL` | `:97` (comment `:93-95`) | `http://localhost:5173`; base for frontend callback and error redirects; first concrete (non-`*`) entry wins (`settings.py:122-133`) |
| `AUTH_ALLOW_REGISTRATION` | commented `:118` (comment `:114-117`) | `true` (`settings.py:140`); `false` blocks new signups on every method; per-provider `allow_signup` overrides it |
| `AUTH_PASSWORD_ENABLED` | commented `:119` | `true` (`settings.py:141`); `false` disables password login/register (SSO-only) |
| `OAUTH_PROVIDERS` | commented `:186` (shapes `:122-185`) | unset/empty = SSO disabled (`settings.py:156`); JSON list, each entry below |
| `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY` | commented `:196` (comment `:187-195`) | `true` (`settings.py:162`); strict verified-email-only linking/provisioning |

Entry keys inside one `OAUTH_PROVIDERS` object (`services/oauth.py:74-92`
fields, `:98-115` parsing, `settings.py:143-150` comment): `id` (required,
unique — duplicate rejects at startup),
`display_name` (optional; defaults to `id`),
`discovery_url`, `issuer` (either one, or both endpoints below, required for
a usable entry; `issuer` alone appends discovery, and is pinned when set),
`authorize_url`, `token_url` (required pair for non-OIDC providers such as
GitHub), `userinfo_url`, `emails_url` (non-OIDC private-email lookup),
`orgs_url` (required iff `allowed_github_orgs` non-empty), `jwks_uri`,
`client_id`, `client_secret` (both required, non-empty),
`scopes` (default `openid email profile`),
`allowed_email_domains`, `allowed_hd`, `allowed_tids`, `allowed_github_orgs`
(lists of strings; absent/empty = unrestricted for that dimension),
`allow_signup` (JSON boolean; absent = inherit `AUTH_ALLOW_REGISTRATION`).
Unknown keys are ignored. That is 5 globals + 18 entry keys; `configuration.md`
lists each exactly once with meaning and default, and documents no variable
absent from `.env.example` (AC-7). `SIGN_IN_DOMAINS` from epic #1845 slice 3
routing prose is absent from the landed tree (no match in
`apps/api/src/settings.py`, `.env.example`, or `apps/web/src`) and must not be
documented as a restriction or routing key (AC-12).

## Files to change

New (5):

- `docs/auth/entra.md` — Entra guide per template; per-tenant issuer pinning,
  `allowed_tids`, email-claim fallback (`preferred_username`/`upn`); explicitly
  no `common`/`organizations` support (AC-1, AC-2, AC-3, AC-6).
- `docs/auth/google.md` — Google guide; discovery URL, default scopes, `hd`
  restriction (AC-1, AC-2, AC-3).
- `docs/auth/github.md` — GitHub guide; explicit endpoints, `user:email` +
  `emails_url` private-email case, `read:org`/`orgs_url` org restriction,
  GitHub Enterprise Server variant (AC-1, AC-2, AC-3).
- `docs/auth/okta.md` — generic-OIDC guide with Okta issuer/discovery values;
  states no Okta-specific setting (AC-1, AC-2, AC-5; AC-3 generic keys).
- `docs/auth/configuration.md` — AC-7 inventory table (5 + 18, grouped by
  purpose: frontend/registration globals, provider list, per-entry endpoint
  keys, per-entry policy keys, Helm delivery), restrictions section,
  `## Auto-link policy` (key, default `true`, permissive `false` risks),
  `## Troubleshooting generic sign-in failures` mapping every FR-011 cause to
  a config check: invalid/incomplete provider (not advertised, startup-log
  reason, no secrets), duplicate `id`, misspelled/unknown entry key,
  redirect-URI mismatch, state-cookie/PKCE/nonce expiry symptoms,
  missing/unverified email incl. GitHub private email, restriction rejection,
  auto-link refusal, signup disabled, provider-side failures under the
  existing generic codes in `docs/API_ERRORS.md:131-144` (referenced as-is;
  that document is not restructured). Never instructs disclosing secrets or
  allowlist values (AC-11).

Changed (comments/prose only):

- `apps/api/.env.example` — AC-8 touch-ups only, no variable added/removed and
  no value changed: add a pointer to `docs/auth/configuration.md` in the
  `OAUTH_PROVIDERS` shape comment block (`:122-186`) and in the auto-link
  comment (`:187-196`), and one pointer line in the auth-methods block
  (`:114-119`) so `AUTH_ALLOW_REGISTRATION`/`allow_signup` agreement is
  discoverable. Existing accurate content (discovery vs explicit shapes,
  private-email lookup, issuer pinning, PKCE expectation, restriction and
  auto-link comments) is retained verbatim unless a pointer line is added —
  it already matches the landed code.
- `docs/ARCHITECTURE.md` — SSO paragraph (`:108`): extend to the landed flow
  (JSON list, discovery vs explicit endpoints, startup validation with only
  valid providers advertised via `/auth/config`, generic failures, audit
  without allowlist values) and link all five `docs/auth/` files (AC-9).
  Session paragraph (`:118`): replace the `tf_has_session` skip claim with
  the always-attempt boot refresh via `ensureSession()` single-flight; a
  missing refresh cookie yields an unauthenticated response leading to
  sign-in (AC-10). No other paragraph changes.
- `.agents/areas/README.md` and `.agents/areas/docs-agents.md` — area-mapping
  coverage for the new directory: the docs-agents paths are currently
  `docs/*.md` (README table) / an explicit file list (docs-agents.md), neither
  of which covers `docs/auth/**`. Add `docs/auth/**` to both in the same
  change (spec edge case), so `area:docs-agents` owns the guides. This edit
  adds no `agent:*` label, so the label contract is unaffected (still run its
  check, below).
- `infra/helm/sproutkit/values.yaml` — comment-only gap fix: the
  `oauthProviders` comment (`:21-33`) already lists all 18 keys and the
  `read:org` obligation, so no key documentation is added; add one sentence
  recording that the global SSO toggles (`AUTH_ALLOW_REGISTRATION`,
  `AUTH_PASSWORD_ENABLED`, `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY`) have no
  values field and are supplied via the secret when non-default. No template
  or value change (`secret.yaml`/`deployment-api.yaml` already wire
  `OAUTH_PROVIDERS`).

Explicitly unchanged: `README.md` (no docs index exists; `docs/ARCHITECTURE.md`
is the linked entry point and restructuring README is out of scope in the
spec), `docs/OPERATIONS.md` (its OAuth-limiter note at `:50-52` stays true;
troubleshooting lives in `configuration.md`), `docs/API_ERRORS.md` (codes
referenced as they stand), all code, `apps/api/src/settings.py`, and Helm
templates.

## Data and contract changes

None. Documentation only: no public interfaces, schemas, persisted data,
configuration behaviour, dependencies, or Helm template changes. The
`.env.example` and `values.yaml` edits are comments; every variable keeps its
name, commented/active form, and value.

## Test plan

No code tests are written (docs-only change); the checks below are the build
tasks' verification, run in the build PR. Per AC:

- AC-7/AC-12 (inventory diff): extract the SSO globals from
  `apps/api/.env.example` (`grep -nE '^(FRONTEND_URL|# (AUTH_ALLOW_REGISTRATION|AUTH_PASSWORD_ENABLED|OAUTH_PROVIDERS|OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY))=' apps/api/.env.example`)
  and the entry keys from `settings.py:143-146` /
  `ProviderConfig` fields, then diff both lists against the tables in
  `docs/auth/configuration.md` — must match exactly (5 + 18, each once).
  Same diff for the `infra/helm/sproutkit/values.yaml:21-33` key list.
- AC-1/AC-2 (guide contents): for each guide, grep for the nine template
  headings; grep that the redirect section contains
  `api/v1/auth/oauth/<id>/callback` for dev and prod and does not instruct
  registering `localhost:5173/oauth/callback` or `{FRONTEND_URL}/oauth/callback`.
- AC-3/AC-4/AC-5/AC-6 (semantics): reviewer diff of each guide's restriction
  table and auto-link restatement against `services/oauth.py:930-963`,
  `services/auth.py:200-224`, `settings.py:140-162`; grep that `okta.md`
  contains the generic-OIDC/no-Okta-specific statement and `entra.md`
  contains the one-entry-per-tenant statement and no `common`/`organizations`
  support claim.
- AC-8/AC-12 (placeholders): scan new/changed docs and samples for non-placeholder
  secrets/tenants — e.g.
  `grep -rnE 'client_secret": ?"[^".<]' docs/auth apps/api/.env.example`
  (must print nothing; samples use `"..."`/`"<...>"`) plus a manual read for
  real domains/tenant GUIDs. `example.com` hosts in prod-URI examples are
  placeholders, not real values.
- AC-9 (links resolve): extract relative Markdown links from
  `docs/ARCHITECTURE.md` and `docs/auth/*.md`
  (`grep -rhoE '\]\([^)]+\)' docs/auth docs/ARCHITECTURE.md`) and check each
  target file exists (scripted `test -f` loop); heading anchors
  (`#auto-link-policy`, `#troubleshooting-generic-sign-in-failures`) checked
  by reading the target headings. No Markdown renderer/linter exists in the
  repo, so table rendering is a manual preview check — stated honestly, not
  automated.
- AC-10: `grep -n "tf_has_session" docs/ARCHITECTURE.md` prints nothing;
  the paragraph states one refresh attempt every boot via `ensureSession()`.
- AC-11: reviewer maps each FR-011 cause in the troubleshooting section to a
  named config check and confirms "not advertised" is distinguished from
  callback/rejection failures; grep the section for any instruction to share
  a secret or allowlist value (must be none).
- Smoke test (smallest real run for a docs-only change): the inventory/link/
  placeholder checks above exit clean, plus the trailing-newline loop below.
  There is no built artifact to run; `make api-lint`/`make api-test` are not
  affected by `.md`/comment-only edits and are not run locally (CI runs them
  regardless).

Quality gate (commands and sources):

- Trailing newline (the CI job that applies to docs):
  `.github/workflows/ci.yml` `trailing-newline` job (`:286-301`) runs a
  `git ls-files` loop over `*.md` (among others) failing when the last byte
  is not a newline. Local equivalent over touched files:
  `for f in docs/auth/*.md docs/ARCHITECTURE.md specs/1869-sso-provider-guides/*.md; do [ -n "$(tail -c1 "$f")" ] && echo "no trailing newline: $f"; done`
  must print nothing.
- `make label-contract` (`Makefile:151-152`; CI `label-contract` job
  `ci.yml:219-227`, fleet-gated) because `.agents/areas/` is touched — the
  edit adds paths, no `agent:*` labels.
- Template-paths CI job (`ci.yml:132-155`) runs its self-test in this
  template repository; it is not a per-change gate for these files and needs
  no local run. `apps/api/.env.example` is template-owned like the rest of
  the tree outside `TEMPLATE_PATHS` project patterns; this issue is in the
  template repo itself, so no advisory applies.

## Risks

- Auto-link wording vs the subject-link shortcut (`services/auth.py:183-199`):
  a guide that flatly says "unverified assertions never sign in" would
  misdescribe an already-linked identity. Build phrases the rule as the
  first-connect email link/provision path (see Approach) — plan-check should
  verify this phrasing survives into the guides.
- `allowed_hd` is enforced for any provider entry that sets it, not only
  Google; guides must tie it to a provider that actually asserts an `hd`
  claim rather than claiming Google-only enforcement in code.
- Dev redirect URI depends on the API origin the authorize request hits
  (direct `:8000`, an `API_PORT` override, or `VITE_API_URL`): guides state
  the pattern first and the `localhost:8000` default second, or operators
  with overrides register the wrong URI (failure mode is the generic
  troubleshooting case).
- Provider-console step wording (Entra/Google/GitHub/Okta UIs) can drift;
  the spec excludes live-tenant verification, so guides keep console steps
  generic-but-named (product/area names) and put every verifiable claim
  (URIs, scopes, keys, defaults) against the tree.
- The `.agents/areas` mapping edit is easy to forget and would leave
  `docs/auth/**` unowned; it is an explicit task, with `make label-contract`
  as its guard.

## Rollback

Docs-only: revert the build PR (single squash commit on `dev`). No data,
schema, or configuration state exists to unwind; reverting `apps/api/.env.example`
restores the previous comments with identical variables/values, and reverting
`docs/ARCHITECTURE.md` restores the stale `tf_has_session` sentence — known
and accepted as the pre-change state. No operator action is needed on
rollback because no behaviour was ever changed.
