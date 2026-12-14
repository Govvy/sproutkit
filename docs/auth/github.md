# GitHub setup

Use this guide to configure GitHub, or a GitHub Enterprise Server instance, as an SSO provider: [overview](configuration.md).

GitHub is a non-OIDC provider in this configuration. The entry lists explicit endpoint URLs instead of a discovery URL.

## Prerequisites

- A GitHub account or GitHub Enterprise Server account that you administer, with rights to register an OAuth application.
- The API base URL for local development and for production. The provider registration uses the callback URL under that base. Note the `FRONTEND_URL` of the deployment at the same time.
- For an organisation restriction, the organisation login values that signed-in users must belong to, and the `read:org` scope in the entry (see Restrictions).

## Redirect URIs

Register the API callback URL for each environment. Replace `<id>` with the entry `id` (for example `github`).

- Local development: `http://localhost:8000/api/v1/auth/oauth/github/callback`
- Production: `https://<api-host>/api/v1/auth/oauth/github/callback`

State the pattern first: `{api-base}/api/v1/auth/oauth/<id>/callback`. If the local API runs on a non-default port, register the API origin the browser's authorize request actually uses.

A GitHub OAuth App has one authorization callback URL. When both local development and production are needed, create one OAuth App for local development and one for production, and give each its own entry `client_id` and `client_secret` in the matching deployment configuration.

Do not register the frontend path `{FRONTEND_URL}/oauth/callback` with the provider. That path is the internal one-time-code handoff after the API callback.

## Provider-side registration steps

1. Open the OAuth application registration area for the account that owns the deployment integrations (the developer settings area for OAuth Apps).
2. Create a new OAuth App. Enter a name for the deployment and the deployment homepage URL.
3. Set the authorization callback URL to the callback for the environment this OAuth App serves, from the list above.
4. Register the application. Copy the client ID and generate and copy the client secret. Store the secret only in a secret store.
5. For a second environment, create a second OAuth App with that environment's callback URL. Do not reuse one OAuth App across different callback origins.
6. For GitHub Enterprise Server, perform the same registration on that instance.

Console labels drift between GitHub versions. The required outcomes are one OAuth App per callback origin, the exact authorization callback URL, and the client credentials.

## Required scopes and claims

| Item | Value or source |
|---|---|
| Scopes sent by this application | `read:user user:email` for the profile and the private-email lookup. Add `read:org` only when `allowed_github_orgs` is used. The code does not append `read:org`. |
| Subject | The numeric user `id` from the profile endpoint (`/user`) |
| Email | The profile `email`, confirmed through `emails_url` (`/user/emails`) when the profile email is null for a private address. The selected address is the primary verified address. |

Without `user:email` and `emails_url`, an account that keeps its email address private gets the generic failure: the profile endpoint returns a null email and there is no verified address to use. Under the default auto-link policy, a profile email with no `emails_url` configured to confirm it carries no verified signal and fails closed.

## Configuration sample

Placeholder values only. Supply the real `client_secret` through a secret store, `existingSecret`, or a private values file. Never commit a real secret.

```json
[
  {
    "id": "github",
    "display_name": "GitHub",
    "authorize_url": "https://github.com/login/oauth/authorize",
    "token_url": "https://github.com/login/oauth/access_token",
    "userinfo_url": "https://api.github.com/user",
    "emails_url": "https://api.github.com/user/emails",
    "client_id": "<client-id>",
    "client_secret": "...",
    "scopes": "read:user user:email"
  }
]
```

GitHub Enterprise Server uses the same shape under the instance host: authorization and token endpoints stay under `<host>/login/oauth/...`, and the REST endpoints (`userinfo_url`, `emails_url`, and `orgs_url`) use `https://<host>/api/v3/...`. Give the Enterprise entry a distinct `id` (for example `ghe`) when github.com is enabled in the same deployment, because `id` is the callback path segment.

## Restrictions for this provider

| Key | Default when absent | Effect when set |
|---|---|---|
| `allowed_email_domains` | Unrestricted | The domain part of the asserted email must be listed. |
| `allowed_github_orgs` | Unrestricted | The fetched organisation logins for the signed-in user must include a listed organisation. Requires `orgs_url` and the `read:org` scope. |
| `orgs_url` | Not used | Required when `allowed_github_orgs` is non-empty. For github.com: `https://api.github.com/user/orgs`. It must be https on a trusted origin, and it is fetched with the sign-in access token. |
| `allow_signup` | Inherits `AUTH_ALLOW_REGISTRATION` | A present boolean (`true` or `false`) wins in both directions for new users under this entry. Existing accounts are unaffected. |

Add `read:org` to the entry `scopes` yourself when `allowed_github_orgs` is used. No code appends it. A token without `read:org` fails the organisation check closed. The organisation fetch runs only after the domain, `hd`, and `tid` checks pass.

A restriction rejection is generic (`sign-in failed`) and does not reveal the allowlist. Restrictions are checked after identity verification and before any account is created, linked, or signed in, including for returning users. See [Restriction semantics](configuration.md#restriction-semantics).

## Auto-link policy

Under the default `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY=true`, first-connect email linking and new provisioning require the provider to affirmatively assert a verified email. An unverified assertion signs in to and links no existing account at first connect, and an existing password account whose local email is unverified cannot be claimed by a later SSO sign-in with the same email.

This gate applies to first-connect email linking and new provisioning. An identity that is already linked for this provider and subject signs in by that link before the gate runs.

See [Auto-link policy](configuration.md#auto-link-policy). Do not set the variable to `false` to work around an unverified email claim; that setting turns an asserted email into an account claim without verification.

## Verification

1. Restart or reload the API after changing `OAUTH_PROVIDERS`. At startup, an invalid entry is logged as `oauth provider rejected:` with a reason that contains no secret value. Confirm there is no such line for this entry.
2. Open `GET /api/v1/auth/config`. Confirm the response lists this provider `id` and `display_name`.
3. Open the login page and confirm the provider sign-in option appears. A provider that is not advertised has no sign-in option; check the startup log first.
4. Sign in with a test account. Confirm the sign-in completes. For a private-email test account, confirm the sign-in completes with `user:email` and `emails_url` configured.

## If sign-in fails

- No sign-in option: check the startup log for `oauth provider rejected:` for this entry, then check `GET /api/v1/auth/config`. An `allowed_github_orgs` value without `orgs_url` rejects the entry at startup.
- Generic failure for a private-email account: check that `scopes` includes `user:email` and that `emails_url` is set on the entry.
- Generic failure under an organisation restriction: check that `scopes` includes `read:org` yourself, that `orgs_url` is set, and that the test account belongs to a listed organisation. Do not disclose the configured list to users.
- Generic failure after returning from GitHub: check that the registered authorization callback URL matches `{api-base}/api/v1/auth/oauth/github/callback` for the OAuth App in use.

See [Troubleshooting generic sign-in failures](configuration.md#troubleshooting-generic-sign-in-failures).
