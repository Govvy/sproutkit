# Feature Specification: Project routes choose their guard (workspace, signed-in only, public)

**Issue**: #1913  **Status**: Clarified  **Areas**: area:web-app, area:web-e2e

## User Scenarios and Testing

### User Story 1 - Signed-in user without a workspace opens a signed-in-only project page (Priority: P1)

A project team needs a page that a signed-in user owns personally, before or without joining a workspace. The user signs in, holds no workspace, and opens that page directly. The page renders. The user reads the signed-in identity and the workspace context, and the context reports no active workspace.

**Independent test**: Declare one project page per guard kind, sign in with an account that holds no workspace, and open the signed-in-only page. Then sign out and open it again, and observe the sign-in redirect and the return to the page after sign-in.

**Acceptance scenarios**:

1. Given a signed-in user who holds no workspace, When the user opens a project page designated `"user"`, Then the page renders at its own address, with no redirect to the home page and no workspace-required announcement.
2. Given a signed-in user who holds a workspace, When the user opens a project page designated `"user"`, Then the page renders at its own address.
3. Given a signed-out visitor, When the visitor opens a project page designated `"user"`, Then the visitor is sent to sign in, the requested address is recorded, and after sign-in completes the visitor lands back on that page even though the user still holds no workspace.

### User Story 2 - Signed-out visitor opens a public project page (Priority: P1)

A project team needs a page that needs no session, such as a shared report, inside the same application. A signed-out visitor opens it and sees the page content, without the signed-in application frame around it and without any sign-in requirement.

**Independent test**: Declare a project page designated `"public"`, open it while signed out on a cold load, and observe the rendered content and the absence of the signed-in frame. Then open it while signed in and observe that it still renders.

**Acceptance scenarios**:

1. Given a signed-out visitor, When the visitor opens a project page designated `"public"`, Then the page renders at its own address, with no redirect to sign-in and no signed-in application frame.
2. Given a signed-in user, When the user opens a project page designated `"public"`, Then the page renders at its own address, with no redirect to the home page or to sign-in.
3. Given a signed-out visitor on a `"public"` page, When the page renders, Then no sign-in destination is recorded for a later sign-in to replay.

### User Story 3 - A project page with no guard designation behaves exactly as today (Priority: P1)

An existing project declares no guard on its pages. Its signed-in users with a workspace keep working. Its signed-in user with no workspace is sent to the home page with the existing announcement, exactly as before this change. Nothing an existing project does changes.

**Independent test**: Declare a project page with no designation. Open it signed in with a workspace and confirm it renders. Open it signed in with no workspace and confirm the home redirect and the single announcement. Open it signed out and confirm the sign-in redirect with a recorded destination.

**Acceptance scenarios**:

1. Given a signed-in user who holds a workspace, When the user opens a project page with no access designation, Then the page renders at its own address, with no redirect and no announcement.
2. Given a signed-in user who holds no workspace, When the user opens a project page with no access designation, Then the user is redirected to the home page, the existing workspace-required announcement is shown once, and the page itself does not render.
3. Given a signed-out visitor, When the visitor opens a project page with no access designation, Then the visitor is sent to sign in and the requested address is recorded for the return after sign-in.

### User Story 4 - A signed-in user without a workspace finds the page in the menu (Priority: P2)

A page that is reachable only by typing its address is not usable. A project menu item can carry the same guard designation as its page, so the signed-in user without a workspace sees the entry, opens the page from it, and does not see entries the existing permission rules hide from that user.

**Independent test**: Declare matching route and menu designations of each kind. List what a signed-in user with no workspace sees in the menu, what a signed-in user with a workspace sees when the named permission is held and when it is not, and confirm the destinations the visible entries open.

**Acceptance scenarios**:

1. Given a signed-in user who holds no workspace, When the menu renders, Then a menu item designated `"user"` is visible, and opening it renders its page.
2. Given a signed-in user who holds a workspace and lacks the permission a menu item names, When the menu renders, Then a menu item designated `"user"` with that permission is hidden.
3. Given a signed-in user who holds a workspace and holds the permission a menu item names, When the menu renders, Then a menu item designated `"user"` with that permission is visible.
4. Given a signed-in user who holds no workspace, When the menu renders, Then a menu item designated `"public"` is visible on the same terms as a `"user"` item, and opening it renders its page.
5. Given a signed-out visitor, When a `"public"` page is opened by address, Then the page renders and no signed-in menu is shown, because the signed-in frame is not part of a public page.

## Requirements

- **FR-001**: Each project route entry MUST be able to declare an access value of `"workspace"`, `"user"` or `"public"`. The declaration MUST be part of the project extension contract, so a derived project sets it only in its own project area.
- **FR-002**: A route entry with no access value, or with a value other than the three declared values, MUST be treated as `"workspace"`. An unrecognised value MUST NOT be treated as `"user"` or `"public"`. The same rule MUST apply to a menu item access value.
- **FR-003**: A `"workspace"` route MUST require a signed-in user who holds at least one workspace. A signed-in user who holds no workspace MUST be redirected to the home page with the existing announcement, and the page MUST NOT render.
- **FR-004**: A `"user"` route MUST require a signed-in user and MUST NOT require a workspace. It MUST render for a signed-in user who holds no workspace and for a signed-in user who holds a workspace. It MUST render inside the signed-in application frame and MUST have the workspace context available, reporting no active workspace when the user holds none.
- **FR-005**: A signed-out visitor who opens a `"user"` route MUST be sent to sign in, the requested address MUST be recorded, and the return after sign-in MUST land on that address.
- **FR-006**: A `"public"` route MUST render for a signed-out visitor with no session and MUST render for a signed-in user. It MUST NOT redirect either kind of visitor to sign-in or to the home page. It MUST NOT require a workspace.
- **FR-007**: A `"public"` route MUST render outside the signed-in application frame. Rendering it MUST NOT require a session, an identity lookup result, or a selected workspace, and it MUST NOT display signed-in navigation or another user's data.
- **FR-008**: Data requests issued from a `"user"` page by a user who holds no workspace, and from a `"public"` page by a signed-out visitor, MUST NOT carry a workspace header. A workspace selection left over from a previous session MUST NOT be sent either.
- **FR-009**: Each project menu item MUST be able to declare the same access values as a route entry. A menu item with no access value MUST keep the visibility it has today.
- **FR-010**: A menu item designated `"user"` MUST be visible to a signed-in user who holds no workspace. For a signed-in user who holds a workspace, the existing permission rule MUST still decide visibility: a named permission that the user lacks hides the item, a permission the user holds or no named permission shows it. When the user holds no workspace, no workspace permission exists to satisfy, so the absence of a workspace MUST NOT by itself hide a `"user"` item.
- **FR-011**: A menu item designated `"public"` MUST be visible to signed-in users on the same terms as a `"user"` item under FR-010. A signed-out visitor MUST NOT be shown the signed-in menu for a public page.
- **FR-012**: The extension documentation MUST describe each access value for routes and for menu items, the `"workspace"` default, the permission interaction in FR-010, and the effect of designating a route `"public"`. The architecture rule that enumerates the closed public set (CONV-AUTH-04) MUST be updated in the same change so that every `"public"` project route falls inside the declared public set and no other route is placed outside the signed-in frame.
- **FR-013**: Automated tests MUST cover all three route kinds, the signed-out redirects, the no-workspace behaviour of each kind, the header behaviour in FR-008, and menu visibility under FR-009 to FR-011.

## Acceptance Criteria

- **AC-1**: A signed-in user who holds no workspace opens a `"user"` project page and sees the page render at its own address, inside the signed-in frame, with no redirect and no workspace-required announcement. (covers FR-001, FR-004)
- **AC-2**: A signed-in user who holds a workspace opens a `"user"` project page and sees the page render. (covers FR-004)
- **AC-3**: A signed-out visitor opens a `"user"` project page, is sent to sign in with the address recorded, and lands back on that page after sign-in while still holding no workspace. (covers FR-005)
- **AC-4**: A signed-out visitor opens a `"public"` project page on a cold load and sees the page render, outside the signed-in frame, with no redirect to sign-in. (covers FR-006, FR-007)
- **AC-5**: A signed-in user opens a `"public"` project page and sees the page render, with no redirect to the home page or sign-in. (covers FR-006)
- **AC-6**: A signed-in user who holds a workspace opens a project page with no access designation and sees the page render, unchanged. (covers FR-003)
- **AC-7**: A signed-in user who holds no workspace opens a project page with no access designation and is redirected to the home page with the existing announcement shown once, without the page rendering. (covers FR-002, FR-003)
- **AC-8**: A project page whose access value is not one of the three declared values behaves as a `"workspace"` page in every respect in AC-6 and AC-7, and never renders while signed out. (covers FR-002)
- **AC-9**: While a user who holds no workspace uses a `"user"` page, data requests from that page carry no workspace header, including after a previous session selected a workspace. (covers FR-008)
- **AC-10**: While a signed-out visitor uses a `"public"` page, no request carries a workspace header and the page renders without a session. (covers FR-007, FR-008)
- **AC-11**: A signed-in user who holds no workspace sees a `"user"` menu item in the signed-in frame and reaches its page from the menu. (covers FR-009, FR-010)
- **AC-12**: A signed-in user who holds a workspace does not see a `"user"` menu item naming a permission the user lacks, and sees one naming a permission the user holds or naming none. (covers FR-010)
- **AC-13**: A signed-in user who holds no workspace sees a `"public"` menu item, and a signed-out visitor on the same page by address sees no signed-in menu. (covers FR-011)
- **AC-14**: The extension documentation describes `"workspace"`, `"user"` and `"public"` for routes and menu items, the default, and the permission interaction, and the closed public set in the auth convention covers `"public"` project routes after the change. (covers FR-012)
- **AC-15**: Automated tests exist and pass for AC-1 to AC-13, covering each route kind, the redirects, the header behaviour, and menu visibility. (covers FR-013)

## Edge Cases

- A signed-out visitor opens a `"workspace"` or default page: the existing sign-in redirect applies and the requested address is recorded, exactly as for built-in workspace pages today.
- A signed-out visitor opens a `"user"` page and then opens a `"public"` page before signing in: the public page renders, and the recorded destination from the `"user"` page is the one the existing return-after-sign-in rules use.
- A signed-in user whose identity is still loading opens any guarded page: no redirect to sign-in or home fires before the identity settles, and no page renders in the interim.
- A user with a workspace opens a `"user"` or `"public"` page: both render. Neither guard bounces a workspace user away.
- A `"public"` page is opened by a signed-in user and by a signed-out visitor in turn: neither is redirected, and neither visit records a sign-in destination.
- A route or menu item carries an access value outside the declared set at runtime: it is treated as `"workspace"` (FR-002), so a typo never opens a page to signed-out visitors.
- A `"user"` page makes a data request while the user holds no workspace: the request carries no workspace header, and a workspace selected in an earlier, different session is not sent (FR-008).
- A `"public"` page makes a data request while signed out: the request is anonymous with respect to workspace scope, carries no workspace header, and the page still renders if it fails.
- The single-workspace mode is on or off: guard choice is independent of that mode. A user provisioned with a workspace reaches every kind; a user with none reaches `"user"` and `"public"` pages only.
- A menu item is designated `"user"` but its page is not, or the reverse: route guard and menu visibility are independent declarations (see Clarifications), so the page follows its own designation and the item follows its own.

## Out of Scope

- Server-side authorisation changes. The backend remains the authority for every endpoint; a page guard in the browser is not a security boundary for data, and a `"public"` page must call only endpoints that are public or that authorise the signed-in identity itself.
- Changing the guard of any built-in template page, including the existing workspace-free signed-in pages and the existing public pages.
- Adding a guard choice to the project resource registrations or to the permission map. Those keep their current meaning; this change adds the choice to route entries and to menu items only.
- New permissions, roles, or page-level permission gating behaviour. A project page may still gate its own content, as project pages can today.
- Sign-in, registration, OAuth, password reset, invitation acceptance and email verification flows. Their placement and behaviour do not change.
- New built-in product pages. Pages of the three kinds are declared by derived projects; the template change proves each kind without shipping a new product page.

## Clarifications

- Q: What does `"public"` mean against the closed public set in CONV-AUTH-04? -> A: A `"public"` project route is an additional public route outside the signed-in frame, reachable with no session. The closed public set must be updated in the same change to cover project-declared public routes as a class, so no public project route sits outside the declared set. How the convention text and its check are reworded is decided at the planning stage; the requirement here is that the set stays closed and complete. (chosen by agent; evidence: CONV-AUTH-04 enumerates seven public paths and requires every route outside the signed-in layout to be in that set, and a project-declared public path cannot be enumerated by the template in advance)
- Q: Do `"user"` and `"public"` pages render inside the signed-in frame and with the workspace context available? -> A: A `"user"` page renders inside the signed-in frame and with the workspace context available, reporting no active workspace for a user who holds none. A `"public"` page renders outside the signed-in frame and needs no context selection; when a public page reads the workspace context while signed out, it reports no workspace. This holds because the workspace context renders its children while signed out, so a public page inside that context's subtree still renders on a signed-out cold load. (chosen by agent; evidence: the existing workspace-free signed-in pages sit inside the signed-in frame and inside the workspace context and are reachable with no workspace, and the workspace context renders children when no access token exists while reporting an empty workspace list)
- Q: How does a menu item's access interact with the existing permission filter? -> A: `"workspace"` and no designation keep today's filter exactly. `"user"` and `"public"` items pass the workspace-membership part for a user who holds no workspace, because such a user holds no workspace permissions to satisfy; for a user who holds a workspace, the named-permission rule still decides. The server remains the authority for the page's data regardless of what the menu shows. (chosen by agent; evidence: menu visibility today is decided by the active workspace's permission list, which is empty for a user with no workspace, so requiring that list to pass would hide every permission-named item from the exact users a `"user"` item exists for)
- Q: What happens when the access field is absent or holds an unrecognised value? -> A: Absent means `"workspace"`, with today's redirect and announcement unchanged for a user with no workspace. An unrecognised value is also treated as `"workspace"`, never as `"user"` or `"public"`, so a mistake fails closed to the most restrictive guard. (chosen by agent; evidence: every project route today renders inside the workspace guard, and the issue requires the no-field case to behave exactly as today)
- Q: Are the route designation and the menu designation one choice or two? -> A: Two independent declarations. A route's access decides who can open its address; a menu item's access decides who sees its entry. A project that wants a no-workspace entry point declares both, as it already declares a route and a menu item separately today. Resource registrations carry no access declaration under this change. (chosen by agent; evidence: routes and menu items are separate project lists today, each spread into the application independently, and the issue proposes the same field on each list rather than deriving one from the other)
