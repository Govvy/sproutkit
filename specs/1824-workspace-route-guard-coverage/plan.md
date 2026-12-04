# Plan: #1824 — Per-route permission guard coverage for workspace-scoped endpoints

Spec: `specs/1824-workspace-route-guard-coverage/spec.md` (FR-001–FR-008, AC-1–AC-7).
No `plan-check revise` verdict on the item; this is a first plan.

## Approach

Add one test beside the existing `test_permission_registry_covers_route_guards` in
`apps/api/tests/test_roles.py` (the #1780 check already landed there, so per the issue
Notes and FR-008 there is no new file). The new test asserts the opposite direction:
instead of "every guard string is registered", it asserts "every workspace-scoped route
declares a guard".

Shape, reusing the existing test's traversal idea but over the live app instead of
source text (no source parsing needed — FastAPI exposes dependencies through
`route.dependant`):

1. Build the app the way the suite already does (`src.main.app`, via the `app`
   fixture pattern in `apps/api/tests/conftest.py`) and walk `app.routes`.
2. Recursively collect dependency callables from each route's `dependant`
   (route-level `dependencies=[...]` plus parameter-level `Depends(...)`).
3. A route whose dependant tree includes `get_current_workspace_id` is
   workspace-scoped (FR-001). It passes when the tree also includes a
   `require_permission` or `require_key_permission` checker (FR-002, FR-005).
   The checker functions are closures, so the test must identify them by closure
   cell contents or qualified name — the implementer pins the exact predicate and
   keeps it next to the test.
4. Otherwise the route must appear on an explicit allowlist keyed by
   `(method, path)` with a reason comment (FR-003, FR-004):
   - `profiles.py` target-scoped routes → `require_target_profile_update` (CONV-AUTH-01);
   - `admin.py` and `/jobs/global/*` routes → `require_superuser` /
     `require_deployment_admin` (CONV-AUTH-02);
   - the two `jobs.py` routes served by `_require_run_access` / `_require_job_access`
     (inline `api_key.permissions` checks, `docs/architecture/CONVENTIONS.md`
     CONV-AUTH-03 Known deviations).
5. Pin the measured totals (124 routes, 60 workspace-scoped, 60 guarded) in the
   test's own assertion as a regression tripwire; the failure message must tell
   the author to update the pins deliberately in the same change (FR-007).
6. Failure output names HTTP method, path, and handler function for each
   offending route (FR-006).

Why this design: the file-level `grep -L` in CONV-AUTH-01 only finds a router with
no guard at all, so an unguarded route added to an already-guarded router (the
PR #1820 reproduction on `members.py`) is invisible to it. A per-route
dependant walk sees every registered endpoint regardless of which file it lives
in, and a `(method, path)`-keyed allowlist cannot be inherited by a new route.

## Files to change

- `apps/api/tests/test_roles.py` — append the coverage test, the allowlist, and
  one traversal helper beside `_guarded_permissions()` /
  `test_permission_registry_covers_route_guards`. Only file that changes.
- `docs/architecture/CONVENTIONS.md` — no change expected; the check-candidates
  row already references #1824. The implementer verifies the row is still
  accurate and leaves it alone if so.

## Data and contract changes

None. No runtime behavior change, no guard semantics change, no permission
catalog change, no web map change, no migration. Test-only change (Gate 0 basis:
test for a documented convention).

## Test plan

Write the test first, then prove it against the acceptance criteria with
temporary mutations (reverted before finishing):

- AC-1: new test passes with the allowlist in place.
- AC-2: temporarily add one unguarded `@router.get` depending on
  `get_current_workspace_id` to a guarded router (e.g. `members.py`), run the
  test, observe failure naming method, path, and handler; revert.
- AC-3: temporarily remove `Depends(require_permission(...))` from one existing
  route, observe failure naming that route; revert.
- AC-4: temporarily add a route at a new path, observe no existing allowlist
  entry covers it; revert.
- AC-5: review allowlist — every entry keyed by method+path with a reason, only
  the three FR-004 categories.
- AC-6: assert pinned totals 124 / 60 / 60; confirm the failure message on drift.
- AC-7: test lives beside the registry-coverage check and reuses its traversal shape.
- Smoke test: `cd apps/api && uv run pytest tests/test_roles.py -q --tb=short -p no:cacheprovider`
  (the smallest real run of the affected suite; full `make api-test` in Polish).

## Risks

- Pinned totals (124/60/60, measured on PR #1820) may already have drifted;
  the implementer re-measures first (T003) and pins the true current numbers
  with the same tripwire intent rather than forcing stale ones.
- Closure identity: `require_permission(...)` returns a new `checker` per call,
  so naive `in` comparison fails; the predicate must match on closure contents
  or qualified name. Kept inside the test, one place.
- Router prefixes: `app.routes` paths are the fully prefixed paths
  (`/api/v1/...`); allowlist keys must use those, not the bare router paths.
- Non-HTTP routes (`ws.py` websocket) have no HTTP method/path contract;
  exclude by route class, explicitly, with a comment.

## Rollback

Revert the single test-file change (`git revert` / drop the appended block).
No runtime code, data, or config is touched, so nothing else can break.
