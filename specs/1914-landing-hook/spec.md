# Feature Specification: Project hook for the post-login landing page and the home route

**Issue**: #1914  **Status**: Clarified  **Areas**: area:web-app

## User Scenarios and Testing

### User Story 1 - Adopting project chooses where signed-in users land (Priority: P1)

A team building on the template wants the first page after sign-in to be its own main page instead of the template dashboard, and wants that page to be able to depend on the signed-in user's state (for example, opening the user's only record when they have exactly one). The project supplies a landing-path hook; the template calls it after sign-in.

**Independent test**: Set the hook to return `/things`, sign in each way (password, registration, two-factor completion, OAuth callback), and observe the landing page each time. Then remove the hook and confirm the previous behaviour.

**Acceptance scenarios**:

1. Given no hook is set, When a user completes any sign-in flow and neither an invitation nor a recorded destination applies, Then they land on the template default home page, exactly as before this change.
2. Given the hook returns `/things`, When a user signs in with a password, registers, completes two-factor sign-in, or returns from the OAuth callback, Then they land on `/things` in every case.
3. Given the hook computes its answer asynchronously (for example after counting the user's records), When any sign-in flow completes, Then the user lands on the path the hook resolves to, as in scenario 2.

### User Story 2 - Invitation and recorded destination keep priority (Priority: P1)

A user who arrived from an invitation link, or who was sent to sign-in from a deep link they opened while signed out, must still reach that destination. The project hook is the last resort, not an override.

**Independent test**: With a hook set, sign in once with a pending invitation and once after opening a deep link while signed out; observe that both destinations win over the hook and are spent exactly once.

**Acceptance scenarios**:

1. Given the hook returns `/things` and a pending invitation exists, When sign-in completes, Then the user lands on the invitation acceptance page, the recorded destination from that attempt is discarded, and the hook's answer is not used.
2. Given the hook returns `/things` and a valid destination was recorded before sign-in, When sign-in completes, Then the user lands on the recorded destination, and a later sign-in does not replay it.
3. Given the hook returns `/things` and the recorded destination is one the existing same-origin check rejects, When sign-in completes, Then that destination is dropped and the user lands where the hook directs.

### User Story 3 - Failures fall back safely and the home route follows the hook (Priority: P2)

A broken hook must never break sign-in or strand the user, and a signed-in user who navigates to the home route should reach the project's home page the same way.

**Independent test**: Point the hook at a throwing implementation, sign in, and confirm the user still lands on the default home page with the failure logged. Then set a working hook and visit `/` while signed in.

**Acceptance scenarios**:

1. Given the hook throws or rejects, When sign-in completes, Then sign-in still succeeds, the user lands on the default home page, and the failure is logged.
2. Given the hook returns no usable path, When sign-in completes, Then the user lands on the default home page.
3. Given the hook returns `/things` and a signed-in user visits `/`, Then the user ends up on `/things`.
4. Given no hook is set, or the hook returns the home path itself, or the hook fails, When a signed-in user visits `/`, Then the template default home page is shown there, with no redirect to itself.
5. Given a signed-in user with no workspace visits `/`, When the home route resolves, Then the user reaches the default home page with its no-workspace guidance instead of being bounced between routes.

## Requirements

- **FR-001**: The system MUST provide one project-supplied landing-path hook. It may return a path synchronously or asynchronously, and may return nothing to decline.
- **FR-002**: After a successful sign-in by password, registration, two-factor completion, or OAuth callback, the system MUST land the user on the hook's path when no higher-priority destination applies.
- **FR-003**: A pending invitation MUST outrank the hook, and a recorded destination MUST outrank the hook. The invitation keeps its current side effect of discarding the recorded destination, and a recorded destination is consumed by the sign-in that honours or rejects it.
- **FR-004**: The hook MUST NOT be consulted when a pending invitation or a valid recorded destination already decides the landing page.
- **FR-005**: A recorded destination that the existing same-origin check rejects MUST be treated as absent, so the hook (or the default) decides.
- **FR-006**: If the hook throws or rejects, the system MUST fall back to the default home page, MUST log the failure, and MUST NOT fail the sign-in itself.
- **FR-007**: A hook result that is empty, or that is not a plain same-origin path (including protocol-relative and absolute off-origin spellings), MUST be treated as no hook result: fall back to the default home page. A result that is the home path itself resolves to the default home page.
- **FR-008**: The hook's answer MUST also decide the home route: a signed-in visit to `/` ends on the hook's path when the hook gives one, and shows the default home page otherwise.
- **FR-009**: A user with no workspace MUST reach the default home page (with its no-workspace guidance) from `/`, without a redirect loop, even when a hook is set.
- **FR-010**: With no hook set, behaviour MUST be unchanged on every sign-in flow and on the home route.

## Acceptance Criteria

- **AC-1**: With no hook set, password sign-in, registration, two-factor sign-in, and the OAuth callback all land on `/` when no invitation or recorded destination applies, and `/` shows the default home page (covers FR-010).
- **AC-2**: With a hook returning `/things` (synchronously or asynchronously), password sign-in, registration, two-factor sign-in, and the OAuth callback all land on `/things` (covers FR-001, FR-002).
- **AC-3**: With a hook and a pending invitation, sign-in lands on the invitation acceptance page for that invitation, the recorded destination is discarded, and the hook is not consulted (covers FR-003, FR-004).
- **AC-4**: With a hook and a valid recorded destination, sign-in lands on that destination and consumes it, and the hook is not consulted (covers FR-003, FR-004).
- **AC-5**: With a hook and a recorded destination that only looks relative (for example a protocol-relative spelling), sign-in drops that destination and lands on the hook's path (covers FR-005).
- **AC-6**: With a hook that throws or rejects, each sign-in flow still succeeds and lands on `/`, and the failure is logged (covers FR-006).
- **AC-7**: With a hook returning nothing, an empty string, the home path (including a root path with only a query or fragment, such as `/?x=1` or `/#y` — review R1 fold), or a value that is not a plain same-origin path, sign-in lands on `/` (covers FR-007, FR-010).
- **AC-8**: With a hook returning `/things`, a signed-in visit to `/` ends on `/things`; with no hook, a hook returning `/` or a root query/fragment variant, or a failing hook, a signed-in visit to `/` shows the default home page at `/` (covers FR-008).
- **AC-9**: A signed-in user with no workspace who visits `/` (directly or via the workspace guard's redirect to `/`) reaches the default home page and its no-workspace guidance, with no redirect loop (covers FR-009).

## Edge Cases

- The hook returns the home path itself, or a root path with only a query or fragment (`/?x=1`, `/#y`): treated as the default (AC-7, AC-8), never a self-redirect. A recorded destination of `/?x=1` is not a hook result: it is kept as recorded (AC-4), and the home route then applies this same default for a hook root variant.
- The hook returns a path with a query string or fragment: handled like any other same-origin path.
- The hook's path points at a workspace-scoped page for a user with no workspace: AC-9 governs the home route; for a post-sign-in landing the existing workspace guard still applies after landing.
- The hook never settles: no timeout behaviour is specified here; sign-in navigation waits for the hook, and a hook that fails fast falls back per FR-006.
- A recorded destination is recorded again later: only the latest sign-in attempt consumes each destination once (FR-003 side effects are unchanged).

## Out of Scope

- Changing the priority between a pending invitation and a recorded destination.
- Server-side or per-user landing configuration, and any API change.
- A general plugin or override framework beyond this one hook.
- Changing the content of the default home page.
- A timeout policy for a hook that never settles.

## Clarifications

- Q: Does a recorded destination that the same-origin check rejects still block the hook? -> A: No. It is treated as absent, so the hook decides; with no hook the default applies. (chosen by agent, from the proposal's step order and the existing rejection behaviour)
- Q: What counts as a usable hook result? -> A: A plain same-origin path (query and fragment allowed). Empty, missing, or off-origin-looking results fall back to the default, the same check that already guards recorded destinations. (chosen by agent, from the proposal's fallback rule)
- Q: How does the hook serve the home route, and what happens for a user with no workspace? -> A: The same resolved value decides `/` for a signed-in visit: hook path when given, default home page otherwise. A user with no workspace always gets the default home page at `/` and never bounces between the guard and the hook. (chosen by agent, from the proposal's "the same value could serve the `/` index route")
- Q: Is the hook consulted when an invitation or a valid recorded destination applies? -> A: No; it is step 3 only, so those sign-ins do no hook work. (chosen by agent)
