# Feature Specification: Workspace default locale

**Issue**: #1951  **Status**: Clarified  **Areas**: area:api-domain  **Milestone**: `00b - Localisation` (D-09)

## User Scenarios and Testing

### User Story 1 - Owner sets the workspace language (Priority: P1)

A workspace owner or admin sets a default language for the workspace. Members with no saved language later see the product in that language (locale resolution is a separate issue; this story stores and returns the value).

**Independent test**: As the owner, `PATCH /api/v1/workspaces/{id}` with `{"default_locale": "en"}`; the response and a later `GET` return `"default_locale": "en"`.

**Acceptance scenarios**:

1. Given a new workspace, When it is read, Then `default_locale` is `null`.
2. Given an owner or admin, When they patch `default_locale` to a supported locale, Then the response is 200 and the value is stored and returned.
3. Given a stored default, When an owner patches `default_locale` to `null`, Then the default is cleared.
4. Given a stored default, When a patch omits `default_locale`, Then the stored value is unchanged.

### User Story 2 - Only allowed roles and values (Priority: P1)

**Acceptance scenarios**:

1. Given a member without `workspace:update` (editor, viewer), When they patch `default_locale`, Then the response is 403 and the value is unchanged.
2. Given an owner, When they patch `default_locale` to a value that is not a supported locale (`"xx"`, `"de"` while only `en` ships, `""`, a number), Then the response is 422 with error type `unsupported_locale` (or pydantic's type error for a non-string) and the value is unchanged.

## Requirements

- **FR-001**: `workspaces` MUST have a nullable `default_locale` column. `NULL` means "no workspace default".
- **FR-002**: The migration MUST upgrade and downgrade on SQLite and Postgres, and `make db-check` MUST pass.
- **FR-003**: `PATCH /api/v1/workspaces/{id}` MUST accept `default_locale`: a supported locale sets it, `null` clears it, an omitted field leaves it unchanged.
- **FR-004**: The write MUST be authorised server-side by the existing `workspace:update` permission (owners and admins by default).
- **FR-005**: A value that is not in the supported-locale list MUST be refused with 422 and the stable pydantic error type `unsupported_locale`.
- **FR-006**: Every workspace read (`GET /workspaces`, `GET /workspaces/{id}`, the `PATCH` response) MUST return `default_locale`.
- **FR-007**: A change MUST be recorded in the existing `workspace.updated` audit entry with `from`/`to`.
- **FR-008**: The supported-locale list MUST be defined in one place in the API.

## Acceptance Criteria

- **AC-1**: The migration upgrades and downgrades cleanly on SQLite and Postgres (FR-001, FR-002).
- **AC-2**: Only roles that may edit workspace settings can change it; others get 403 (FR-004).
- **AC-3**: Only supported locales are accepted; others get 422 with error type `unsupported_locale` (FR-005, FR-008).
- **AC-4**: Set, clear and omit behave as in User Story 1, and every workspace read returns the value (FR-003, FR-006, FR-007).

## Decisions made in this spec

- **Supported locales:** `en` and the pseudo-locale `en-XA`. `en-XA` is the BCP 47 private-use region tag Android and Chromium use for accented pseudo-text. The list is a constant in `apps/api/src/core/locales.py`; the request-locale issue (MUN-95) replaces it with the list of shipped catalogs so that adding a language needs no code change. The web setup issue (MUN-98) uses the same tag.
- **Matching:** exact, case-sensitive match on the canonical tag. A client sends the tag it got from the supported list.
- **Error code:** the 422 uses a pydantic custom error type, so the stable code is `detail[0].type == "unsupported_locale"`. The 403 is the shared `require_permission` error; adding a `code` to it belongs to the stable-error-codes issue (MUN-96).

## Edge Cases

- Explicit `null` versus an omitted field: distinguished by `model_fields_set`.
- Patching the value it already has: no audit entry.
- An API key with `workspace:update` can set it, as for the other workspace settings.

## Out of Scope

- The web settings field (language picker issue).
- Resolving a request's locale from the value (MUN-95).
- A machine-readable `code` on the shared 403 (MUN-96).
- Setting the value at workspace creation.
