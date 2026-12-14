# SSO configuration reference

This document lists every SSO-related variable in `apps/api/.env.example` and every key inside one `OAUTH_PROVIDERS` entry. It is the shared reference for the provider guides in this directory: [Microsoft Entra](entra.md), [Google](google.md), [GitHub](github.md), and [Okta](okta.md).

Scope rule: the inventory below is the five global variables in `apps/api/.env.example` plus the eighteen entry keys. Other variables that touch authentication (`CORS_ORIGINS`, `REFRESH_COOKIE_*`, `SUPERADMIN_EMAIL`, and the rate-limit variables) are not SSO provider configuration and have no inventory rows. `SUPERADMIN_EMAIL` appears only in the auto-link risk note.

## Global variables

| Variable | Default | Meaning and effect |
|---|---|---|
| `FRONTEND_URL` | `http://localhost:5173` | The single base URL for frontend links and redirects, including the internal OAuth handoff to `{FRONTEND_URL}/oauth/callback` and error redirects. The first concrete (non-`*`) entry wins when a list is given. |
| `AUTH_ALLOW_REGISTRATION` | `true` | When `false`, new sign-ups are blocked on every method: password registration and OAuth first-connect provisioning are refused. Existing accounts are unaffected. A per-provider `allow_signup` value overrides this setting. |
| `AUTH_PASSWORD_ENABLED` | `true` | When `false`, password login and registration are disabled and sign-in is SSO-only. |
| `OAUTH_PROVIDERS` | unset (SSO disabled) | A JSON list of provider entries. Unset or empty disables SSO. Each entry is one object with the keys in the next table. Only valid entries are advertised; an invalid entry is rejected at startup and its reason is logged without secret values. |
| `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY` | `true` | The auto-link gate. See [Auto-link policy](#auto-link-policy). |

## Provider entry keys

One `OAUTH_PROVIDERS` entry has these keys. Key names are spelled exactly as shown. Unknown keys are ignored, so a misspelled key has no effect.

### Identity and credentials

| Key | Required | Meaning and default |
|---|---|---|
| `id` | Yes | The provider identifier. It must be unique in the list and is the callback path segment: `/api/v1/auth/oauth/<id>/callback`. A duplicate `id` rejects the entry at startup. |
| `display_name` | No | The label shown on the sign-in button. Defaults to `id` when absent or empty. |
| `client_id` | Yes | The OAuth client identifier issued by the provider. Must be non-empty. |
| `client_secret` | Yes | The OAuth client secret issued by the provider. Must be non-empty. Supply it through a secret store, `existingSecret`, or a private values file. Never commit a real value. |

### Endpoint selection

An entry needs `discovery_url` or `issuer`, or both `authorize_url` and `token_url`. An entry with none of these is rejected at startup.

| Key | Required | Meaning and default |
|---|---|---|
| `discovery_url` | No | The OIDC discovery document URL. When set, authorization, token, userinfo, and signing-key endpoints come from that document. |
| `issuer` | No | The expected issuer identifier. Discovery is fetched from `<issuer>/.well-known/openid-configuration` when no `discovery_url` is set. When set, the value is pinned: a discovery document or token naming a different issuer fails sign-in. A trailing slash is ignored. |
| `authorize_url` | With `token_url` | The authorization endpoint for a provider without discovery, such as GitHub. |
| `token_url` | With `authorize_url` | The token endpoint for a provider without discovery, such as GitHub. |
| `userinfo_url` | No | The userinfo endpoint. Comes from discovery for OIDC providers; set it explicitly for a non-OIDC provider when the profile is read from a separate endpoint. |
| `emails_url` | No | The private-email lookup endpoint for a non-OIDC provider. It is used to read the primary verified address when the profile carries no email. For GitHub, the profile endpoint returns a null email for a private address and `emails_url` names the primary verified one. |
| `orgs_url` | With `allowed_github_orgs` | The endpoint that lists the signed-in user's organisations. Required when `allowed_github_orgs` is non-empty. It must be https on a trusted origin. |
| `jwks_uri` | No | The signing-key set URL. Comes from discovery for OIDC providers; set it explicitly when discovery does not supply it for an explicitly configured provider. |

### Scopes

| Key | Required | Meaning and default |
|---|---|---|
| `scopes` | No | Space-separated scopes sent in the authorization request. Defaults to `openid email profile` when absent or empty. The code does not add scopes. Add `read:org` yourself when `allowed_github_orgs` is used. For GitHub, include `user:email` for the private-email lookup. |

### Per-provider policy

| Key | Required | Meaning and default |
|---|---|---|
| `allowed_email_domains` | No | List of allowed email domains. Absent or empty means unrestricted for this dimension. When non-empty, the domain part of the asserted email (after the last `@`, lowercased) must be listed. |
| `allowed_hd` | No | List of allowed hosted-domain values from the `hd` claim. Absent or empty means unrestricted for this dimension. A signed-claims `hd` governs, including a present non-string value, which fails closed; otherwise the userinfo `hd` is used. The check needs a provider that asserts an `hd` claim. |
| `allowed_tids` | No | List of allowed tenant identifiers from the signed `tid` claim only. Absent or empty means unrestricted for this dimension. |
| `allowed_github_orgs` | No | List of allowed organisation logins. Absent or empty means unrestricted for this dimension. When non-empty, `orgs_url` is required and the signed-in user's organisations are fetched with the access token; a token without the `read:org` scope fails closed. |
| `allow_signup` | No | JSON boolean stating whether this provider may create new users. Absent means inherit `AUTH_ALLOW_REGISTRATION`. A present value wins in both directions. Existing accounts are unaffected. A non-boolean value rejects the entry at startup. |

## Restriction semantics

Restrictions are enforced by the server after identity verification and before any account is created, linked, or signed in, including for returning users. The checks run in the order domain, then `hd`, then `tid`, then organisation, so the organisation fetch runs only after the local checks pass.

When a restriction key is absent or empty, that dimension is unrestricted. When a restriction refuses a sign-in, the browser receives the generic `sign-in failed` message. The refusal does not reveal the configured allowlist. The audit record carries the provider, the reason category (`domain`, `hd`, `tid`, `org`, or `signup`), and the claimed email and subject. It does not carry allowlist values.

A wrongly shaped policy value rejects that provider entry at startup. The startup log names the key and the entry, and never carries secret values or allowlist values. An unknown or misspelled entry key is ignored, so a misspelled restriction key leaves the provider unrestricted for that dimension.

## Auto-link policy

Variable: `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY`. Default: `true`.

Under the default `true`, first-connect email linking and new provisioning require the provider to affirmatively assert a verified email. An unverified assertion signs in to and links no existing account at first connect, and fails generically. An existing password account whose local email is unverified cannot be claimed by a later SSO sign-in with the same email.

This gate applies to first-connect email linking and new provisioning. An identity that is already linked for this provider and subject signs in by that link before the gate runs.

Set the variable to `false` to restore linking on any asserted email. That setting is a hijack risk: an unverified claim can attach a subject to another user's account, or claim an unverified password account, including the `SUPERADMIN_EMAIL` bootstrap account. Providers that send no verified signal fail closed under `true`. For GitHub, that includes a profile email with no `emails_url` configured to confirm it.

## Helm delivery

The chart writes `api.oauthProviders` as the `OAUTH_PROVIDERS` variable into the chart-generated secret, and the API deployment loads it from that secret. When `existingSecret` is set, the operator's secret must itself carry an `OAUTH_PROVIDERS` key.

No Helm values field sets `AUTH_ALLOW_REGISTRATION`, `AUTH_PASSWORD_ENABLED`, or `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY`. Supply a non-default value for these globals through the secret.

Entries carry `client_secret` values. Supply them through a private values file or a pre-created secret. Never commit populated values.

## Troubleshooting generic sign-in failures

The browser message for most failures is generic. Use the checks below to separate the cause. Do not share secret values or allowlist contents with users when you ask for information.

| Cause | What happens | Check |
|---|---|---|
| Provider not advertised | No sign-in button for the provider, or the provider is absent from `GET /api/v1/auth/config`. The entry failed startup validation. | Read the startup log for an `oauth provider rejected:` line naming the entry. Fix the named problem: missing client credentials, no usable endpoints, a wrongly shaped policy value, `allowed_github_orgs` without `orgs_url`, or an `orgs_url` that is not https on an allowed origin (loopback http is allowed). A missing button means the provider was not advertised; it is not a callback failure. |
| `orgs_url` on an untrusted host | The provider is advertised, but sign-in fails generically when organisations are fetched at callback. An https `orgs_url` on a host the provider config or discovery document does not name passes startup; no `oauth provider rejected:` line flags it. | Check that the `orgs_url` host is trusted under the same rules as the userinfo and emails endpoints: https on a host named by the provider configuration or its discovery document. The startup log will not flag this cause. |
| Duplicate provider `id` | The duplicate entry is rejected at startup and is not advertised. | Give each entry a unique `id`. The `id` is also the callback path segment, so it must match the registered redirect URI. |
| Misspelled or unknown entry key | The entry loads, but the intended restriction or setting has no effect. | Check the spelling of every key against the entry-key tables above. Unknown keys are ignored. |
| Redirect URI mismatch | For an unregistered redirect URI, the provider refuses the authorize request and shows its own redirect error; the application never sees a callback. A callback-side redirect mismatch fails generically in the application (`sign-in failed`). | Register the exact API callback for the deployment: `http://localhost:8000/api/v1/auth/oauth/<id>/callback` for local development, or `https://<api-host>/api/v1/auth/oauth/<id>/callback` for production. For a local API on a non-default port, register the API origin the browser's authorize request actually uses. Do not register the frontend path `{FRONTEND_URL}/oauth/callback`; that path is the internal one-time-code handoff inside this application. |
| Expired state, state cookie, PKCE, or nonce mismatch | The callback fails with `invalid or expired state` or the generic failure. The flow fails closed. | Start and finish sign-in in the same browser, with cookies enabled, and finish promptly. Do not reuse an old callback link in a different browser. There is no provider configuration to change for this cause. |
| Missing or unverified email | Sign-in fails generically. For GitHub, a private email address fails the same way. | Check that the requested scopes return an email: `openid email profile` for an OIDC provider, or `read:user user:email` with `emails_url` set for GitHub. For GitHub Enterprise Server, point `emails_url` at the same host under `/api/v3/user/emails`. Under the default auto-link policy the provider must also assert a verified email. |
| Restriction rejection | The browser shows `sign-in failed` and does not reveal the allowlist. | Check the entry's restriction lists against the test user's asserted domain, `hd`, `tid`, or organisation memberships. Check the audit reason category. Do not disclose the allowlist values to the user. |
| Auto-link refusal | First-connect linking or provisioning fails generically when the provider does not assert a verified email, or when the existing password account's email is unverified. | Check `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY` and whether the provider asserts a verified email. An already-linked identity signs in by subject before the gate, so this cause applies to first-connect linking and new provisioning. |
| New-user sign-up disabled | The browser shows `registration is disabled`. Existing accounts still sign in. | Check `AUTH_ALLOW_REGISTRATION` and the entry's `allow_signup` value. A present per-provider value wins in both directions. |
| Rate limit after repeated failures | The authorize or callback request returns `429` with a `Retry-After` value. | Fix the failure cause first, then wait for the retry interval. Repeated failed callbacks charge the OAuth limiter for that client address and provider. |
| Provider-side failure | The callback fails generically, or the provider returns an error. | Check the API log line for the callback failure and the error codes already documented in [`docs/API_ERRORS.md`](../API_ERRORS.md). Check that the provider is reachable, the client credentials are correct, and the discovery document or explicit endpoints match the provider. Do not paste client secrets into a report. |

For startup validation, only valid providers are advertised by `GET /api/v1/auth/config`, with `id` and `display_name` for each provider. An invalid entry has no sign-in button.
