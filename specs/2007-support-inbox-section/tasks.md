# Tasks — #2007 Support section in Inbox

## Phase 1 — Setup and tests first

- [x] T001 [AC-7] apps/web/src/lib/support-conversation.test.ts — predicate tests: designated DM other → support (both designated viewers), ordinary DM → ordinary, group ≥3 with designated participant → ordinary, designated viewer + ordinary other → ordinary, agent-type other → ordinary, viewer absent → ordinary, empty participants → ordinary
- [x] T002 [AC-9] apps/web/src/lib/support-conversation.test.ts — partition/fill-decision tests over fake pages: per-section matches accumulate across pages to 20 in server order, fetching continues below 20 while fetched < total (multi-page case proves no fixed cap), stops at total exhausted, result slices to 20
- [x] T003 [AC-15] apps/web/src/lib/support-conversation.test.ts — named-conversation tests: id found on a later fake page returns its classification (support and ordinary), exhaustion without the id returns no classification
- [x] T004 [P] [AC-11] apps/web/src/types.ts — add `SupportUser { id; display_name; avatar_url?: string | null }` next to `Member` (CONV-FE-07)
- [x] T005 [P] [AC-17] apps/web/src/i18n/locales/en/common.json — add `inbox.support_tab`, `inbox.support_no_users`, `inbox.support_no_conversations`, `inbox.support_no_archived_conversations`, `inbox.support_compose_description`, `inbox.support_compose_recipient_hint`, `inbox.support_compose_no_recipients` (en only; en-XA is generated)
- [x] T006 [AC-1] apps/web/e2e/inbox-support.spec.ts — tab order Messages/Support/Notifications, Support visible to a plain member, `?tab=support` survives reload
- [x] T007 [AC-2] apps/web/e2e/inbox-support.spec.ts — sidebar Support click lands on /inbox?tab=support with Support selected, no separate route
- [x] T008 [AC-6] apps/web/e2e/inbox-support.spec.ts — seeded designated DM appears in Support and not Messages; ordinary DM in Messages and not Support
- [x] T009 [AC-7] apps/web/e2e/inbox-support.spec.ts — group ≥3 containing a designated user stays in Messages; designated viewer's DM with an ordinary member stays in Messages
- [x] T010 [AC-8] apps/web/e2e/inbox-support.spec.ts — conversation created via Messages compose to a designated user (POST spy) appears in Support, not Messages
- [x] T011 [AC-3] apps/web/e2e/inbox-support.spec.ts — open support conversation in Support, read thread, send response that appears in thread
- [x] T012 [AC-4] apps/web/e2e/inbox-support.spec.ts — unread dot/count on Support rows, opening marks read (PATCH read spy), no badge on Support tab, sidebar inbox unread total unchanged incl. support unread
- [x] T013 [AC-5] apps/web/e2e/inbox-support.spec.ts — custom conversations route with server archived/q semantics: search and archived filter restrict Support to matching support conversations, newest-activity order
- [x] T014 [AC-9] apps/web/e2e/inbox-support.spec.ts — >20 mixed conversations seeded across server pages: Support shows 20 support rows and Messages 20 non-support rows, neither short while matches remain unfetched
- [x] T015 [AC-10] apps/web/e2e/inbox-support.spec.ts — flip support-users route designated→empty→designated across reloads: DM moves Support→Messages (still readable)→Support
- [x] T016 [AC-11] apps/web/e2e/inbox-support.spec.ts — Support compose offers only designated users, exactly one recipient (second pick replaces first), body required, blank subject sends title null, members-list endpoint never requested
- [x] T017 [AC-12] apps/web/e2e/inbox-support.spec.ts — identity with message:create without member:read: members list 403 counted, support-users allowed, Support compose creates with no error toast (narrower route than the #2004 glob)
- [x] T018 [AC-13] apps/web/e2e/inbox-support.spec.ts — support-users empty: no-users empty state, compose offers nobody and cannot submit, no permission error or toast
- [x] T019 [AC-14] apps/web/e2e/inbox-support.spec.ts — designated users exist but no support conversations in current filter: empty-list state, compose still offers designated users
- [x] T020 [AC-15] apps/web/e2e/inbox-support.spec.ts — link ?tab=messages&conversationId=<support beyond page 1> opens in Support with thread open; ordinary beyond page 1 opens in Messages; unknown id keeps no-selection behaviour
- [x] T021 [AC-16] apps/web/e2e/inbox-support.spec.ts — identity without message:create (support-users 403): Support tab visible with no-users state, no error, designated DM listed under Messages
- [x] T022 [AC-17] apps/web/e2e/inbox-support.spec.ts — Support tab label and empty-state texts render from the en catalog (fixtures missing-key auto-fail guards; no en-XA edits)

## Phase 2 — Implementation

- [x] T023 [AC-7] apps/web/src/lib/support-conversation.ts — implement `isSupportConversation`, `partitionConversations`, `shouldFetchNextPage` (target 20, bound = server total), satisfying T001–T003
- [x] T024 [AC-1] apps/web/src/pages/InboxPage.tsx — extend `Tab` with "support", accept it in initial-tab validation, insert Support tab button (LifeBuoy, t()) between Messages and Notifications, no badge
- [x] T025 [AC-16] apps/web/src/pages/InboxPage.tsx — support-users `useWorkspaceCustom<SupportUser[]>` (errorNotification false, enabled on conversation tabs); designated set empty on any failure; fill/derivation paused until settled
- [x] T026 [AC-9] apps/web/src/pages/InboxPage.tsx — accumulated-pages fill loop: currentPage state + page-slice map keyed by [workspaceId, archivedFilter, debouncedQ], advance while T023 decision holds for the active section, reset on signature change
- [x] T027 [AC-15] apps/web/src/pages/InboxPage.tsx — deep-link pending classification: set pending from initial/watcher param and Open-conversation handlers, clear on manual tab/row selection; keep fetching until named found or exhausted, then setTab to its classified section; selectedConversation searches full accumulated set
- [x] T028 [AC-5] apps/web/src/pages/InboxPage.tsx — render the shared conversation branch for messages and support tabs; conversations list enabled on both; search/archived filters and sorter unchanged
- [x] T029 [AC-3] apps/web/src/pages/InboxPage.tsx — generalize thread messages query and mentionable-members query gates to include the support tab
- [x] T030 [AC-4] apps/web/src/pages/InboxPage.tsx — mark-read effect guard includes support tab and deps include tab (classification flip still marks read); row unread markup shared, no tab badge added
- [x] T031 [AC-13] apps/web/src/pages/InboxPage.tsx — support empty states via t(): no designated users available (empty/self-only/refused) vs no support conversations in current filter (incl. archived variant)
- [x] T032 [AC-12] apps/web/src/components/inbox/ComposeDialog.tsx — add `mode` prop (default "members"); support mode fetches only support-users (members query disabled, errorNotification false), recipients mapped from SupportUser excluding self
- [x] T033 [AC-11] apps/web/src/components/inbox/ComposeDialog.tsx — support mode single-select toggle, schema factory max(1) participant in support mode, t() support description/hint/empty texts; subject, body rule, and submit payload unchanged
- [x] T034 [AC-6] apps/web/src/pages/InboxPage.tsx — Compose button on both conversation tabs records origin mode; onCreated classifies the returned conversation to land in its section (Support-origin → Support, Messages-origin designated DM → Support) and resets/refetches the list accumulation
- [x] T035 [P] [AC-2] apps/web/src/components/AppLayout.tsx — Support entry `to: "#"` → `to: "/inbox?tab=support"` (line 105 only; badge logic untouched)

## Phase 3 — Polish

- [x] T036 [Polish] apps/web/e2e/inbox-support.spec.ts — smoke: targeted run `npx playwright test e2e/inbox-support.spec.ts`, plus regression specs inbox-a11y, inbox-member-permission, inbox-messages-retry, routing, members-support-designation, i18n
- [x] T037 [Polish] apps/web/package.json — quality gate `npm run build`, `npm test`, `npm run test:e2e` (CI web matrix); diff review confirms no API, en-XA, or scope-creep changes and trailing newlines

Plan-check folds, implemented with the tasks above: F1 accumulation reset (all page slices cleared, fill restarted at page 1) in the archive/unarchive, toggle-read, title-save, send-with-mentions, edit-participants and compose-created success paths, with a multi-page archive/unarchive e2e case; F2 manual Messages↔Support switch clears a selected conversation that does not belong to the new section; F3 empty states render only once the designated set has settled and the fill scan is exhausted; F5 sidebar active matching includes the `tab` query param for the Support entry. F4 (AC-3 live-incoming clause) is covered by the R1 e2e case (mocked WebSocket `message.created` frame updates the earlier-slice row's preview and unread) plus a unit test of `patchConversationInSlices`; `liveCache` itself cannot be loaded by `node --test` (extensionless `../utils/storage` import), so its subscription wiring is exercised end to end rather than unit-tested.
