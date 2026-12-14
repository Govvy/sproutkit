# Google Workspace setup

Use this guide to configure Google as an SSO provider through generic OIDC discovery: [overview](configuration.md).

## Prerequisites

- A Google account or Google Workspace account that you administer, with rights to create OAuth credentials in a Google Cloud project.
- The API base URL for local development and for production. The provider registration uses the callback URL under that base. Note the `FRONTEND_URL` of the deployment at the same time.

For a hosted-domain restriction, accounts must belong to a Google Workspace domain that asserts an `hd` claim.

## Redirect URIs

Register the API callback URL for each environment. Replace `<id>` with the entry `id` (for example `google`).

- Local development: `http://localhost:8000/api/v1/auth/oauth/google/callback`
- Production: `https://<api-host>/api/v1/auth/oauth/google/callback`

State the pattern first: `{api-base}/api/v1/auth/oauth/<id>/callback`. If the local API runs on a non-default port, register the API origin the browser's authorize request actually uses.

Do not register the frontend path `{FRONTEND_URL}/oauth/callback` with the provider. That path is the internal one-time-code handoff after the API callback.

## Provider-side registration steps

1. In Google Cloud Console, select or create a project for this deployment.
2. Configure the OAuth consent screen for the project. Add the application name and the test users or publishing settings your organisation requires for the users who will sign in.
3. Under Credentials, create an OAuth client ID for a web application.
4. Under Authorized redirect URIs, add the local development callback and the production callback listed above.
5. Copy the client ID and client secret for the web application. Store the secret only in a secret store.

Console labels drift between Google Cloud Console versions. The required outcomes are the consent-screen configuration, the web application client, the exact redirect URIs, and the client credentials.

## Required scopes and claims

| Item | Value or source |
|---|---|
| Scopes sent by this application | `openid email profile` by default, or the entry `scopes` value |
| Subject | The `sub` claim from the signed ID token |
| Email | The `email` claim |
| Hosted domain | The `hd` claim: a signed-claims `hd` governs when present, otherwise the userinfo `hd` |

## Configuration sample

Placeholder values only. Supply the real `client_secret` through a secret store, `existingSecret`, or a private values file. Never commit a real secret.

```json
[
  {
    "id": "google",
    "display_name": "Google",
    "discovery_url": "https://accounts.google.com/.well-known/openid-configuration",
    "client_id": "<client-id>",
    "client_secret": "...",
    "scopes": "openid email profile"
  }
]
```

## Restrictions for this provider

| Key | Default when absent | Effect when set |
|---|---|---|
| `allowed_email_domains` | Unrestricted | The domain part of the asserted email must be listed. |
| `allowed_hd` | Unrestricted | The `hd` claim value must be listed. Values are hosted domains. An entry such as `@<domain>` is normalised by dropping the leading `@`. |
| `allow_signup` | Inherits `AUTH_ALLOW_REGISTRATION` | A present boolean (`true` or `false`) wins in both directions for new users under this entry. Existing accounts are unaffected. |

The code applies `allowed_hd` to any entry that sets it. It has an effect only when the provider asserts an `hd` claim, as Google Workspace does in the signed claims or userinfo.

A restriction rejection is generic (`sign-in failed`) and does not reveal the allowlist. Restrictions are checked after identity verification and before any account is created, linked, or signed in, including for returning users. See [Restriction semantics](configuration.md#restriction-semantics).

## Auto-link policy

Under the default `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY=true`, first-connect email linking and new provisioning require the provider to affirmatively assert a verified email. An unverified assertion signs in to and links no existing account at first connect, and an existing password account whose local email is unverified cannot be claimed by a later SSO sign-in with the same email.

This gate applies to first-connect email linking and new provisioning. An identity that is already linked for this provider and subject signs in by that link before the gate runs.

See [Auto-link policy](configuration.md#auto-link-policy). Do not set the variable to `false` to work around an unverified email claim; that setting turns an asserted email into an account claim without verification.

## Verification

1. Restart or reload the API after changing `OAUTH_PROVIDERS`. At startup, an invalid entry is logged as `oauth provider rejected:` with a reason that contains no secret value. Confirm there is no such line for this entry.
2. Open `GET /api/v1/auth/config`. Confirm the response lists this provider `id` and `display_name`.
3. Open the login page and confirm the provider sign-in option appears. A provider that is not advertised has no sign-in option; check the startup log first.
4. Sign in with a test account. Confirm the sign-in completes and the account is created or linked as expected.

## If sign-in fails

- No sign-in option: check the startup log for `oauth provider rejected:` for this entry, then check `GET /api/v1/auth/config`.
- Generic failure after returning from Google: check that the registered redirect URI matches `{api-base}/api/v1/auth/oauth/google/callback` for the origin in use, and that the consent screen allows the test user.
- Generic failure for a Workspace account under a hosted-domain restriction: check the test account's asserted `hd` value against `allowed_hd` without disclosing the configured list to users.

See [Troubleshooting generic sign-in failures](configuration.md#troubleshooting-generic-sign-in-failures).
