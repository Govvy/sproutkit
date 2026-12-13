# Checklist: #1962 plan quality

- [x] CHK001 Is AC-1 measurable? Yes: handler tests cover ApiError, plain HTTPException, 404 route, 405, 422, malformed id and 500; the full suite drives every route's error paths through the same handler.
- [x] CHK002 Is AC-2 measurable? Yes: `test_template_raises_no_uncoded_http_exception` fails and names file:line for a bare `HTTPException(` (checked by adding one to `routes/audit.py`).
- [x] CHK003 Is AC-3 measurable? Yes: `2fa_required` test; AST comparison shows all 227 sites keep status and detail.
- [x] CHK004 Is AC-4 measurable? Yes: `test_every_code_is_documented` compares code literals and class defaults with `docs/API_ERRORS.md`.
- [x] CHK005 Is adopter code safe? Yes: plain `HTTPException(status, detail)` gets a status code; `src/project/` is excluded from enforcement.
- [x] CHK006 Is `ApiError` safe to adopt? Yes: same positional order as `HTTPException`; `code` keyword-only and required.
- [x] CHK007 Are fallback codes stable across Python versions? Yes: fixed `STATUS_CODES` table, not `HTTPStatus` phrases.
- [x] CHK008 Is the change additive within `/api/v1`? Yes: one new response field; the 500 body becomes JSON (recorded in `docs/API_VERSIONING.md`).
