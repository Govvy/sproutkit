# Feature Specification: Stable error codes on every error response

**Issue**: #1962  **Status**: Clarified (maintainer: "make the best recommendation and proceed")  **Areas**: area:api-http  **Milestone**: `00b - Localisation` (D-09)

## User Scenarios and Testing

### User Story 1 - The web app translates errors (Priority: P1)

A user working in another language triggers an error. The web app reads `code` from the response and shows `errors.<code>` from its catalog, so the message is in the user's language.

**Acceptance scenarios**:

1. Given any template route, When it returns a 4xx or 5xx, Then the JSON body has a `code` string in `snake_case`.
2. Given a route that returned `{"detail": "..."}` before this change, When it fails the same way, Then `detail` is unchanged and `code` is added.
3. Given the 2FA challenge, When login needs a second factor, Then the body is `{"detail": {"code": "2fa_required", "challenge_token": ...}, "code": "2fa_required"}`.

### User Story 2 - Adopter code keeps working (Priority: P1)

An adopter's route raises `HTTPException(404, "gizmo not found")` and was written before codes existed.

1. When it fails, Then the response is 404 `{"detail": "gizmo not found", "code": "not_found"}`; no code change is needed.

## Requirements

- **FR-001**: Every error body MUST be `{"detail": <as before>, "code": <string>}`.
- **FR-002**: `ApiError(status_code, detail=None, *, code, headers=None)` MUST be the way template routes raise errors; same positional order as `HTTPException`, `code` keyword-only and required.
- **FR-003**: Service exceptions MUST carry their code (`CodedError` base: class default, optional `code=` at the raise site); routes map them with `api_error(status, exc)`.
- **FR-004**: A plain `HTTPException` MUST get a fallback code from a fixed status table (`STATUS_CODES`), never from `HTTPStatus` phrases (they change between Python versions).
- **FR-005**: Request validation errors MUST keep the pydantic `detail` list and have `code: "validation_error"`.
- **FR-006**: An unhandled exception MUST return JSON 500 `{"detail": "internal server error", "code": "internal_error"}`.
- **FR-007**: `2fa_required` MUST keep its value and its `detail` object.
- **FR-008**: A test MUST fail when template code (outside `src/project/`) calls `HTTPException`, and when a code used in template code is missing from `docs/API_ERRORS.md`.

## Acceptance Criteria

- **AC-1**: Every 4xx/5xx from a template route has a `code` (FR-001, FR-004, FR-005, FR-006).
- **AC-2**: A test fails when a route raises an error without a code (FR-002, FR-008).
- **AC-3**: Existing codes keep their values (FR-007); `detail` is unchanged everywhere (FR-001).
- **AC-4**: The code list is documented in `docs/API_ERRORS.md` (FR-008).

## Code naming

- `snake_case`, `[a-z0-9_]+`, `<object>_<problem>`: `workspace_not_found`, `credentials_missing`, `token_invalid`, `invitation_expired`. The object comes first so related codes sort together.
- Names say what went wrong, not the status: `workspace_slug_taken`, not `conflict_1`.
- One code per distinct condition a user could act on differently. Two raise sites with the same meaning share a code.
- The status fallback names (`not_found`, `forbidden`, …) are reserved for errors with no more specific meaning.
- A code, once released, is never renamed (adopters' catalogs and clients key on it).
- A code names something the user or client can act on. A server-side bug raises the class default (`job_error`, `conversation_error`), not a specific code.

## Out of Scope

- Translating `detail` in the API.
- Web catalog entries for the codes (the text extraction issue).
- Changing any status code or `detail` text.
