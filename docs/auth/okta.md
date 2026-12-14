# Okta setup

Use this guide to configure Okta as an SSO provider: [overview](configuration.md).

Okta is configured as generic OIDC. There is no Okta-specific code path or setting in this application. Okta-specific values in this guide are limited to the issuer and discovery values the operator supplies.

## Prerequisites

- An Okta organisation that you administer, with rights to create applications in the Admin Console.
- The API base URL for local development and for production. The provider registration uses the callback URL under that base. Note the `FRONTEND_URL` of the deployment at the same time.
- The Okta domain for the organisation, and the authorization server to use. The default authorization server is named `default`; a custom authorization server uses its own issuer path.

## Redirect URIs

Register the API callback URL for each environment. Replace `<id>` with the entry `id` (for example `okta`).

- Local development: `http://localhost:8000/api/v1/auth/oauth/okta/callback`
- Production: `https://<api-host>/api/v1/auth/oauth/okta/callback`

State the pattern first: `{api-base}/api/v1/auth/oauth/<id>/callback`. If the local API runs on a non-default port, register the API origin the browser's authorize request actually uses.

Do not register the frontend path `{FRONTEND_URL}/oauth/callback` with the provider. That path is the internal one-time-code handoff after the API callback.

## Provider-side registration steps

1. In the Okta Admin Console, open the Applications area and create a new application integration.
2. Choose an OIDC application with a web sign-in type, and the authorization code grant.
3. Under sign-in redirect URIs, add the local development callback and the production callback listed above.
4. Register the application. Copy the client ID and client secret. Store the secret only in a secret store.
5. Assign the test users or groups who will sign in through this application.
6. Note the issuer for the authorization server in use. For the default authorization server, the issuer is `https://<domain>/oauth2/default`. For a custom authorization server, use that server's issuer value from the Okta organisation.

Console labels drift between Okta Admin Console versions. The required outcomes are the OIDC web application, the authorization code grant, the exact redirect URIs, the assigned users, and the client credentials.

## Required scopes and claims

| Item | Value or source |
|---|---|
| Scopes sent by this application | `openid email profile` by default, or the entry `scopes` value |
| Subject | The `sub` claim from the signed ID token |
| Email | The `email` claim |
| Hosted domain, tenant | Only when the Okta authorization server asserts `hd` or `tid` claims, and only then used by `allowed_hd` or `allowed_tids` |

Discovery is read from `<issuer>/.well-known/openid-configuration`, or from an explicit `discovery_url`. An `issuer` value, when set, is pinned against the discovery document and the token issuer.

## Configuration sample

Placeholder values only. Supply the real `client_secret` through a secret store, `existingSecret`, or a private values file. Never commit a real secret.

```json
[
  {
    "id": "okta",
    "display_name": "Okta",
    "issuer": "https://<domain>/oauth2/default",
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
| `allowed_hd` | Unrestricted | The `hd` claim value must be listed. Requires an authorization server that asserts an `hd` claim. |
| `allowed_tids` | Unrestricted | The signed `tid` claim value must be listed. Requires an authorization server that asserts a `tid` claim. |
| `allow_signup` | Inherits `AUTH_ALLOW_REGISTRATION` | A present boolean (`true` or `false`) wins in both directions for new users under this entry. Existing accounts are unaffected. |

These are the generic entry keys. There is no Okta-specific restriction key and no Okta-specific setting.

A restriction rejection is generic (`sign-in failed`) and does not reveal the allowlist. Restrictions are checked after identity verification and before any account is created, linked, or signed in, including for returning users. See [Restriction semantics](configuration.md#restriction-semantics).

## Auto-link policy

Under the default `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY=true`, first-connect email linking and new provisioning require the provider to affirmatively assert a verified email. An unverified assertion signs in to and links no existing account at first connect, and an existing password account whose local email is unverified cannot be claimed by a later SSO sign-in with the same email.

This gate applies to first-connect email linking and new provisioning. An identity that is already linked for this provider and subject signs in by that link before the gate runs.

See [Auto-link policy](configuration.md#auto-link-policy). Do not set the variable to `false` to work around an unverified email claim; that setting turns an asserted email into an account claim without verification.

## Verification

1. Restart or reload the API after changing `OAUTH_PROVIDERS`. At startup, an invalid entry is logged as `oauth provider rejected:` with a reason that contains no secret value. Confirm there is no such line for this entry.
2. Open `GET /api/v1/auth/config`. Confirm the response lists this provider `id` and `display_name`.
3. Open the login page and confirm the provider sign-in option appears. A provider that is not advertised has no sign-in option; check the startup log first.
4. Sign in with an assigned test user. Confirm the sign-in completes and the account is created or linked as expected.

## If sign-in fails

- No sign-in option: check the startup log for `oauth provider rejected:` for this entry, then check `GET /api/v1/auth/config`.
- Generic failure after returning from Okta: check that the registered redirect URI matches `{api-base}/api/v1/auth/oauth/okta/callback` for the origin in use, that the test user is assigned to the application, and that the configured issuer names the authorization server that issued the token.
- Generic failure under a restriction: check the test user's asserted domain, `hd`, or `tid` value against the entry's lists without disclosing the configured lists to users.

See [Troubleshooting generic sign-in failures](configuration.md#troubleshooting-generic-sign-in-failures).
