# API error codes

Every error response from the API is JSON with a `code` next to `detail`:

```json
{"detail": "workspace not found", "code": "workspace_not_found"}
```

- `code` is stable. A client matches on it and translates it (the web app reads `errors.<code>` from its catalogs). A released code is never renamed.
- `detail` is English text for API clients that do not translate. It is not stable and may change.
- A 422 from request validation has `code: "validation_error"` and `detail` as the list of field errors; each item's `type` names the field rule (for example `unsupported_locale`).
- The 2FA challenge keeps its `detail` object `{"code": "2fa_required", "challenge_token": ...}` and adds the same top-level `code`.

## Raising errors

Template code raises `ApiError` or a service exception that carries a code (`apps/api/src/api/errors.py`):

```python
from src.api.errors import ApiError, CodedError, api_error

raise ApiError(404, "gizmo not found", code="gizmo_not_found")

class GizmoError(CodedError):
    code = "gizmo_error"          # default for this class

raise GizmoError("gizmo is locked", code="gizmo_locked")  # specific code at the raise site
raise api_error(409, exc)          # in the route: status from the route, code from exc
```

`ApiError(status_code, detail=None, *, code, headers=None)` has the same positional order as `HTTPException`, so a call converts by renaming the class and adding `code=`. A plain `HTTPException(status, detail)` still works and gets the status fallback code below, so code written before codes existed needs no change.

`apps/api/tests/test_error_codes.py` fails when template code outside `src/project/` raises a bare `HTTPException`, and when a code is not listed in this file. Add a row here for each new code.

## Status fallback codes

Used when an error is raised without a specific code.

| Code | Status | Meaning |
|---|---|---|
| `bad_request` | 400 | Bad request with no more specific code. |
| `unauthorized` | 401 | Not authenticated, no more specific code. |
| `forbidden` | 403 | Not allowed, no more specific code. |
| `not_found` | 404 | Not found, no more specific code. |
| `method_not_allowed` | 405 | The HTTP method is not allowed on this path. |
| `conflict` | 409 | Conflict, no more specific code. |
| `gone` | 410 | The resource is gone. |
| `payload_too_large` | 413 | The request body is too large. |
| `unsupported_media_type` | 415 | The content type is not supported. |
| `validation_error` | 422 | The request failed validation; `detail` is the field error list. |
| `rate_limited` | 429 | Too many requests. |
| `internal_error` | 500 | Unexpected server error. |
| `service_unavailable` | 503 | The service is unavailable. |

## Codes

| Code | Meaning |
|---|---|
| `2fa_required` | Password accepted; a second factor is required. `detail` holds the challenge. |
| `account_inactive` | The account does not exist, is disabled or was deleted. |
| `api_key_error` | API key request refused (generic). |
| `api_key_expiry_in_past` | The key's expiry is not in the future. |
| `api_key_forbidden` | The caller may not act on this API key. |
| `api_key_name_blank` | The key name is empty. |
| `api_key_not_allowed` | API keys cannot perform this action. |
| `api_key_not_found` | The API key does not exist. |
| `api_key_quota_exceeded` | The key's monthly usage quota is used up. |
| `api_key_quota_invalid` | The quota is not an integer in range. |
| `api_key_wrong_workspace` | The API key is scoped to another workspace. |
| `auth_error` | Authentication request refused (generic). |
| `conversation_cannot_remove_self` | A participant cannot remove themselves. |
| `conversation_error` | Conversation request refused (generic). |
| `conversation_forbidden` | The caller is not a participant of the conversation. |
| `conversation_initial_message_required` | The first message is missing. |
| `conversation_initial_message_too_long` | The first message is too long. |
| `conversation_not_found` | The conversation does not exist. |
| `conversation_participant_not_member` | A listed participant is not a workspace member. |
| `conversation_participants_required` | No other participant was given. |
| `conversation_title_invalid` | The title is empty or too long. |
| `conversation_title_required` | The title is missing. |
| `conversation_title_too_long` | The title is too long. |
| `conversation_too_many_participants` | Too many participants. |
| `credentials_invalid` | The email or password is wrong. |
| `credentials_missing` | No credentials were sent. |
| `csrf_rejected` | Cross-origin request or missing CSRF header. |
| `custom_data_invalid` | `custom_data` is not a JSON object. |
| `custom_data_too_large` | `custom_data` exceeds the size or key limits. |
| `delete_confirmation_invalid` | The confirmation text is not `DELETE`. |
| `email_link_invalid` | The reset or verification link is invalid, expired or used. |
| `email_taken` | An account with this email already exists. |
| `export_format_unknown` | The export format is not `csv` or `json`. |
| `export_resource_unknown` | The export resource is not recognised. |
| `file_too_large` | The uploaded file exceeds the effective maximum size (HTTP 413). |
| `file_type_not_allowed` | The uploaded file type is undetectable, disallowed, or contradicts the declared type (HTTP 415). |
| `first_name_required` | Registration needs a first name. |
| `invalid_query` | The list query is invalid (generic). |
| `invitation_already_pending` | A pending invitation for this email exists. |
| `invitation_email_mismatch` | The invitation was issued to another email. |
| `invitation_expired` | The invitation has expired. |
| `invitation_invalid` | The invitation link is invalid. |
| `invitation_not_found` | The invitation does not exist. |
| `invitation_not_pending` | The invitation is no longer pending. |
| `invitation_not_resendable` | An accepted or revoked invitation cannot be re-sent. |
| `invitation_owner_role_not_allowed` | Nobody can be invited to the owner role. |
| `invitations_disabled` | Invitations are turned off for this workspace. |
| `job_cipher_unavailable` | No cipher is configured for secret job parameters. |
| `job_cron_schedule_invalid` | The cron schedule is empty, too long or invalid. |
| `job_error` | Job request refused (generic). |
| `job_missed_policy_invalid` | `missed_policy` is not `single` or `ignore`. |
| `job_not_found` | The job does not exist. |
| `job_param_invalid_type` | A job parameter has the wrong type or format. |
| `job_param_out_of_range` | A numeric job parameter is out of range. |
| `job_param_required` | A required job parameter is missing. |
| `job_param_too_long` | A text job parameter is too long. |
| `job_param_unknown` | Unknown job parameters were given. |
| `job_validation_error` | The job definition is invalid (generic). |
| `member_cannot_remove_self` | A member cannot remove themselves. |
| `member_cannot_suspend_self` | A member cannot suspend themselves. |
| `member_not_found` | The member does not exist in this workspace. |
| `member_not_designatable` | The member cannot be designated a support user in their current state (HTTP 409). |
| `member_not_suspendable` | The member cannot be suspended in their current state. |
| `member_not_suspended` | The member is not suspended. |
| `message_attachments_too_many` | The message references more than 10 attachments (HTTP 422). |
| `message_body_required` | The message body is missing. |
| `message_not_found` | The message is not in this conversation. |
| `message_too_long` | The message is too long. |
| `name_required` | Registration needs a name. |
| `no_editable_fields` | The update has no editable fields. |
| `not_a_member` | The caller is not a member of this workspace. |
| `notification_not_found` | The notification does not exist. |
| `notification_preference_invalid` | Unknown notification type or channel. |
| `oauth_account_email_unverified` | SSO auto-link refused: the existing password account's email is not verified. |
| `oauth_code_exchange_failed` | The provider rejected the sign-in code. |
| `oauth_code_invalid` | The one-time sign-in code is invalid or expired. |
| `oauth_email_missing` | The provider returned no email. |
| `oauth_email_not_verified` | SSO auto-link refused: the provider did not affirmatively assert a verified email. |
| `oauth_error` | Single sign-on failed (generic). |
| `oauth_identity_linked` | This sign-in identity is linked to another account. |
| `oauth_identity_not_found` | The linked sign-in identity was not found for this account. |
| `oauth_last_sign_in_method` | Unlinking would leave the account with no sign-in method. |
| `oauth_link_token_invalid` | The link token is invalid or expired. |
| `oauth_provider_invalid_response` | The provider returned a malformed response. |
| `oauth_provider_misconfigured` | The provider is not configured correctly. |
| `oauth_provider_restricted` | The provider refused the account under its configured sign-in restrictions. |
| `oauth_provider_unknown` | The sign-in provider is unknown. |
| `oauth_provider_unreachable` | The provider could not be reached. |
| `oauth_signing_key_missing` | The provider's signing key was not found. |
| `oauth_state_invalid` | The sign-in state is invalid or expired. |
| `ownership_transfer_already_owner` | The caller already owns the workspace. |
| `ownership_transfer_target_inactive` | The new owner must be an active member. |
| `password_already_set` | The account already has a password; use change-password instead. |
| `password_invalid` | The password is wrong. |
| `password_login_disabled` | Password sign-in is turned off. |
| `password_owner_protected` | The workspace owner's password cannot be changed here. |
| `password_required` | The password is required. |
| `password_self_not_allowed` | Change your own password from the account page. |
| `password_superuser_protected` | A superuser's password cannot be changed here. |
| `permission_key_only` | API-key-only permissions cannot be put on a role. |
| `permission_missing` | The caller's role or key lacks the required permission. |
| `permission_not_held` | The caller cannot grant permissions they do not hold. |
| `permission_unknown` | The request names unknown permissions. |
| `permission_wildcard_reserved` | The `*` permission is reserved for owners. |
| `profile_not_found` | The user or profile does not exist. |
| `query_field_unknown` | Filter or sort on an unknown field. |
| `query_operator_unsupported` | The filter operator is not supported. |
| `query_range_invalid` | The page range is invalid. |
| `query_sort_invalid` | The sort order is invalid. |
| `query_sort_mismatch` | Sort fields and orders differ in length. |
| `query_value_invalid` | A filter value does not fit the type of its field. |
| `refresh_token_expired` | The refresh token has expired. |
| `refresh_token_invalid` | The refresh token is unknown, revoked or replayed. |
| `refresh_token_missing` | No refresh token was sent. |
| `registration_disabled` | Registration is turned off. |
| `role_name_blank` | The role name is empty. |
| `role_name_taken` | A role with this name exists. |
| `role_not_found` | The role does not exist in this workspace. |
| `role_owner_immutable` | The owner role cannot be changed. |
| `search_query_invalid` | The search text must be 2 to 200 characters. |
| `session_current_not_revocable` | The current session cannot be revoked here; sign out instead. |
| `session_not_found` | The session does not exist. |
| `session_revoked` | The session was signed out. |
| `session_self_not_allowed` | Manage your own sessions from the account page. |
| `storage_not_found` | The object behind a signed storage download URL no longer exists. |
| `storage_unavailable` | The storage backend cannot be reached or used. |
| `storage_url_invalid` | The signed storage download URL is invalid, tampered with, or expired. |
| `stored_file_conflict` | The storage key is already registered, or the file is already bound to another owner. |
| `stored_file_error` | Stored file request refused (generic). |
| `stored_file_key_invalid` | The storage key is not valid. |
| `stored_file_not_found` | The stored file does not exist in the workspace. |
| `stored_file_object_missing` | The stored object does not exist yet. |
| `stored_file_owner_incomplete` | Owner type and owner identifier must be supplied together. |
| `stored_file_policy_invalid` | The server-side upload policy is invalid (no HTTP status of its own; over HTTP a non-positive ceiling maps to 503 `storage_unavailable`). |
| `stored_file_workspace_not_found` | The workspace does not exist. |
| `superuser_required` | Deployment administrator access is required. |
| `token_invalid` | The access token or API key is invalid or expired. |
| `two_factor_already_enabled` | Two-factor authentication is already on. |
| `two_factor_challenge_invalid` | The two-factor challenge is invalid, expired or used. |
| `two_factor_code_invalid` | The authentication or backup code is wrong. |
| `two_factor_code_required` | An authentication code is required. |
| `two_factor_error` | Two-factor request refused (generic). |
| `two_factor_not_enabled` | Two-factor authentication is not on. |
| `two_factor_setup_invalid` | The two-factor setup expired or is invalid. |
| `unsubscribe_link_invalid` | The unsubscribe link is invalid. |
| `user_cannot_disable_self` | Administrators cannot disable their own account. |
| `user_not_found` | The user does not exist. |
| `user_not_in_workspace` | The user is not an active member of this workspace. |
| `webhook_delivery_not_found` | The webhook delivery does not exist. |
| `webhook_error` | Webhook request refused (generic). |
| `webhook_event_unknown` | Unknown webhook event types. |
| `webhook_not_found` | The webhook does not exist. |
| `webhook_url_host_required` | The webhook URL has no host. |
| `webhook_url_https_required` | The webhook URL must use https. |
| `webhook_url_invalid` | The webhook URL cannot be parsed. |
| `webhook_url_private_address` | The webhook URL points to a private address. |
| `webhook_url_scheme_invalid` | The webhook URL must be http or https. |
| `webhook_url_too_long` | The webhook URL is too long. |
| `workspace_conflict` | Workspace request conflicts with current state (generic). |
| `workspace_error` | Workspace request refused (generic). |
| `workspace_forbidden` | Workspace action not allowed (generic). |
| `workspace_header_required` | The `X-Workspace-ID` header is missing. |
| `workspace_manager_required` | Only an owner or admin can do this. |
| `workspace_name_blank` | The workspace name is empty. |
| `workspace_no_joinable_role` | The workspace has no role to join with. |
| `workspace_not_found` | The workspace does not exist. |
| `workspace_owner_cannot_be_removed` | The owner cannot be removed. |
| `workspace_owner_cannot_be_suspended` | The owner cannot be suspended. |
| `workspace_owner_cannot_leave` | The owner cannot leave; transfer ownership first. |
| `workspace_owner_required` | Only the owner can do this. |
| `workspace_owner_role_immutable` | The owner's role cannot be changed. |
| `workspace_owner_role_not_assignable` | The owner role cannot be assigned. |
| `workspace_single_mode_limit` | Single-workspace mode allows one workspace. |
| `workspace_single_mode_no_delete` | Workspaces cannot be deleted in single-workspace mode. |
| `workspace_slug_taken` | The workspace slug is in use. |

The status a code is returned with is set by the route that raises it; the same code can be returned with different statuses on different routes (for example `role_not_found` is 400 on invitation create and 404 on role routes).
