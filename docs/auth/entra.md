# Microsoft Entra ID setup

Use this guide to configure one Microsoft Entra tenant as an SSO provider: [overview](configuration.md).

## Prerequisites

- A Microsoft Entra tenant that you administer, with rights to register applications and to consent to delegated permissions for the users who will sign in.
- The API base URL for local development and for production. The provider registration uses the callback URL under that base. Note the `FRONTEND_URL` of the deployment at the same time.

## Redirect URIs

Register the API callback URL for each environment. Pattern: `{api-base}/api/v1/auth/oauth/<id>/callback`. Replace `<id>` with the entry `id` (for example `entra`). If the local API runs on a non-default port, register the API origin the browser's authorize request actually uses.

- Local development: `http://localhost:8000/api/v1/auth/oauth/entra/callback`
- Production: `https://<api-host>/api/v1/auth/oauth/entra/callback`

Do not register the frontend path `{FRONTEND_URL}/oauth/callback` with the provider. That path is the internal one-time-code handoff after the API callback.

## Provider-side registration steps

1. In the Microsoft Entra admin center or the Azure portal, open the App registrations area for the tenant and create a new app registration. Choose an account type that allows only accounts in this organisational directory to sign in, so the application is single-tenant.
2. Add a web platform to the registration. Under Redirect URIs, add the local development callback and, in the production registration or the same registration when both environments share one, the production callback listed above.
3. Copy the Application (client) ID. This is the `client_id` value.
4. Under Certificates & secrets, create a new client secret and copy its value at once. This is the `client_secret` value. Store it only in a secret store.
5. Under API permissions, confirm that the delegated OpenID Connect permissions needed for sign-in are present, and grant admin consent when your tenant requires it for the deployment application.
6. Add the optional claims `email` and `xms_edov` to the ID token. Any optional claim can be added in the app manifest, under `optionalClaims`:

   ```json
   "idToken": [{ "name": "email" }, { "name": "xms_edov" }]
   ```

   Entra does not send `email_verified`. `xms_edov` is its statement that the domain of the `email` claim is verified. Without it, a first sign-in fails under the default [auto-link policy](#auto-link-policy).
7. Note the tenant identifier (Directory (tenant) ID) for the tenant. Use it in the discovery URL, the issuer, and `allowed_tids` when a tenant restriction is configured.

Console labels drift between portal versions. The required outcomes are the application registration, the web redirect URIs, the client identifier, the client secret, consent for the requested scopes, and the tenant identifier.

## Required scopes and claims

| Item | Value or source |
|---|---|
| Scopes sent by this application | `openid email profile` by default, or the entry `scopes` value |
| Subject | The `sub` claim from the signed ID token |
| Email | The `email` claim, or the first email-shaped `preferred_username` value, or the first email-shaped `upn` value |
| Verified email | The signed `xms_edov` claim, for the address in the `email` claim only |
| Tenant | The signed `tid` claim, used by `allowed_tids` |

An Entra account may present no `email` claim. In that case the application falls back to `preferred_username`, then to `upn`, and accepts only the first email-shaped string. `xms_edov` does not cover such an address, so under the default auto-link policy that account cannot complete a first sign-in. Set the user's email address in Entra, or have the user link Entra from their profile's security settings while signed in another way.

## Configuration sample

Placeholder values only. Supply the real `client_secret` through a secret store, `existingSecret`, or a private values file. Never commit a real secret.

```json
[
  {
    "id": "entra",
    "display_name": "Microsoft Entra",
    "discovery_url": "https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration",
    "issuer": "https://login.microsoftonline.com/<tenant-id>/v2.0",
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
| `allowed_tids` | Unrestricted | The signed `tid` claim must be listed. Values are tenant identifiers. |
| `allow_signup` | Inherits `AUTH_ALLOW_REGISTRATION` | A present boolean (`true` or `false`) wins in both directions for new users under this entry. Existing accounts are unaffected. |

Support is one provider entry per tenant. Configure one entry per tenant, each with that tenant's discovery URL or pinned issuer. Multi-party issuers (`common` and `organizations` endpoints) are not supported: tokens are pinned to the configured issuer, and a token from another tenant fails generically. Do not configure a `common` or `organizations` issuer expecting per-tenant tokens to be accepted.

A restriction rejection is generic (`sign-in failed`) and does not reveal the allowlist. Restrictions are checked after identity verification and before any account is created, linked, or signed in, including for returning users. See [Restriction semantics](configuration.md#restriction-semantics).

## Auto-link policy

Under the default `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY=true`, first-connect email linking and new provisioning require the provider to affirmatively assert a verified email. An unverified assertion signs in to and links no existing account at first connect, and an existing password account whose local email is unverified cannot be claimed by a later SSO sign-in with the same email.

This gate applies to first-connect email linking and new provisioning. An identity that is already linked for this provider and subject signs in by that link before the gate runs.

See [Auto-link policy](configuration.md#auto-link-policy). Do not set the variable to `false` to work around an unverified email claim; that setting turns an asserted email into an account claim without verification.

## Verification

1. Restart or reload the API after changing `OAUTH_PROVIDERS`. At startup, an invalid entry is logged as `oauth provider rejected:` with a reason that contains no secret value. Confirm there is no such line for this entry.
2. Open `GET /api/v1/auth/config`. Confirm the response lists this provider `id` and `display_name`.
3. Open the login page and confirm the provider sign-in option appears. A provider that is not advertised has no sign-in option; check the startup log first.
4. Sign in with a test account from the configured tenant. Confirm the sign-in completes and the account is created or linked as expected.

## If sign-in fails

- No sign-in option: check the startup log for `oauth provider rejected:` for this entry, then check `GET /api/v1/auth/config`.
- Generic failure after returning from the provider: check that the registered redirect URI matches `{api-base}/api/v1/auth/oauth/entra/callback` for the origin in use, that the test account belongs to the configured tenant, and that the token issuer matches the configured per-tenant issuer. Another tenant's token fails generically under the issuer pin.
- `email is not verified` in the API log: the token carried no affirmative `xms_edov` for its `email` claim. Check the optional claims from step 6, that the user has an email address in Entra, and that its domain is verified in the tenant.
- `registration is disabled`: check the entry `allow_signup` value and `AUTH_ALLOW_REGISTRATION` for new users.

See [Troubleshooting generic sign-in failures](configuration.md#troubleshooting-generic-sign-in-failures).
