# Feature Specification: Support section in the inbox area

**Issue**: #2007  **Status**: Clarified  **Areas**: area:web-app  **Milestone**: 01 - Messaging & Notifications

## User Scenarios and Testing

### User Story 1 - Support conversations are segregated in their own section (Priority: P1)

A workspace member opens the inbox area and finds a Support section next to Messages and Notifications. Conversations with a designated support user appear there instead of among ordinary conversations, and ordinary conversations stay out of Support.

**Independent test**: With one designated support user and one ordinary member, confirm a direct conversation with each lands in a different section, that a group conversation containing the support user stays in Messages, and that the Support section is reached from the inbox tab bar and from a direct link.

**Acceptance scenarios**:

1. Given a direct conversation with a designated support user, When the member opens the inbox area, Then the conversation is listed under Support and not under Messages.
2. Given a direct conversation with a member who is not designated, When the member opens the inbox area, Then the conversation is listed under Messages and not under Support.
3. Given a group conversation that includes a designated support user, When the member opens the inbox area, Then the conversation is listed under Messages and not under Support.

### User Story 2 - A participant works in a support conversation exactly as in Messages (Priority: P1)

A participant reads messages and responds in a support conversation in the Support section with the same behaviour as in Messages, including unread indicators, search, the active/archived filter, and opening the conversation from a link that names it.

**Independent test**: Open a support conversation from Support, read its thread, send a response, and confirm it is marked read; then search and use the archived filter in Support and open the conversation from a direct link.

**Acceptance scenarios**:

1. Given a support conversation with unread messages, When a participant opens it in Support, Then they can read the thread, the conversation is marked read, and a response they send appears in the thread.
2. Given a participant in a support conversation, When they search or switch the list between active and archived in Support, Then only matching support conversations are shown, as in Messages.
3. Given a link that names a support conversation, When a participant opens it, Then the conversation opens in the Support section even if the link's tab selection names Messages.

### User Story 3 - A member starts a support conversation from Support (Priority: P1)

A member who cannot read the full member list starts a conversation with a designated support user from the Support section, choosing only from designated support users, and lands in the new conversation in Support.

**Independent test**: With a member holding `message:create` but not `member:read`, open compose from Support, confirm only designated support users are offered, send a first message to one, and confirm the new conversation opens in Support.

**Acceptance scenarios**:

1. Given designated and non-designated members, When a member opens compose from Support, Then only designated support users are offered as recipients and no non-designated member is offered.
2. Given a member with `message:create` and without `member:read`, When they send a first message to a designated support user from Support compose, Then the conversation is created with no `member:read` error shown.
3. Given a conversation just created from Support, When creation completes, Then the member is in the Support section with the new conversation open, not in Messages.

### User Story 4 - Empty states show no permission errors (Priority: P2)

When no support user is designated, or none is available to the member, Support shows an empty state and compose offers nobody, without any `member:read` error. When designated support users exist but the member has no support conversations yet, Support shows an empty list and compose still offers those users.

**Independent test**: In a workspace with no designated users, open Support and its compose form and confirm the empty states and the absence of errors; then designate a user and confirm compose offers them while the list is still empty.

**Acceptance scenarios**:

1. Given no designated support users in the workspace, When a member opens Support, Then an empty state is shown, compose offers no recipient and cannot be submitted, and no `member:read` error appears.
2. Given designated support users but no support conversations for the member, When they open Support, Then an empty conversation list is shown and compose still offers the designated support users.
3. Given a member without `message:create`, When they open Support, Then the section is shown with no designated users available to them, no error is displayed, and their conversations remain listed under Messages.

## Requirements

### Placement and navigation

- **FR-001**: The inbox area MUST show a third section labelled "Support" as a tab between the Messages and Notifications tabs, in that order. The Support tab MUST be visible under the same conditions as the Messages tab; no additional permission MUST gate its visibility.
- **FR-002**: Tab selection MUST follow the existing inbox tab behaviour in the URL: selecting Support MUST be reflected in the URL using the same tab parameter the Messages and Notifications tabs use, with the value `support`, and reloading or opening a link with that selection MUST restore the Support section. A conversation identifier in the URL MUST select that conversation as it does for the other tabs, subject to FR-011.
- **FR-003**: The existing sidebar entry labelled "Support", which currently leads nowhere, MUST open the inbox area with the Support section selected. There MUST NOT be a separate Support page or route.
- **FR-004**: The Support tab MUST NOT carry an unread-count badge. The other tabs carry none, and per-conversation unread indicators and the sidebar inbox unread total are governed by FR-016.

### Support classification and segregation

- **FR-005**: A conversation is a support conversation for a member viewing it if and only if it is a direct conversation between that member and exactly one other participant, that other participant is a user, and that other participant is currently a designated support user in the workspace. A conversation with three or more participants MUST never be a support conversation, whatever its participants' designation states. A conversation counts at most the two participants of a direct conversation; the member's own designation MUST NOT make their other conversations support conversations.
- **FR-006**: Segregation MUST be bidirectional. Within the same search and active/archived filter, a support conversation MUST appear in Support and MUST NOT appear in Messages, and every other conversation the member participates in MUST appear in Messages and MUST NOT appear in Support. No conversation in the filtered set MUST appear in both sections or in neither.
- **FR-007**: Classification MUST depend only on the conversation's participants and the current designated support users of the workspace, as obtained from the designated-only listing. It MUST NOT depend on which section or compose form created the conversation.
- **FR-008**: Classification MUST be recomputed from the current designation state whenever the sections are loaded. Removing a designation, suspending the designated member, or removing their membership MUST move their direct conversations out of Support and into Messages at the next load, because such a member is not in the designated-only listing. Designating a member MUST move pre-existing direct conversations with them into Support and out of Messages at the next load. There MUST NOT be a creation-time or otherwise time-stable classification in this feature.

### Conversation lists

- **FR-009**: The Support list MUST use the same ordering as the Messages list (newest activity first) and MUST honour the same search text and the same active/archived filter as Messages, applied within the support conversations for the current filter.
- **FR-010**: Each section MUST show up to the same first-page count as the Messages list shows today (20 conversations): the first 20 conversations matching that section's classification within the current search and active/archived filter. Because the server pages conversations before any client-side classification, obtaining those 20 MAY require fetching further server pages. Fetching MUST continue until 20 matching conversations have been collected or the server reports the filtered list exhausted, whichever comes first. Fetching MUST NOT stop at a fixed page boundary while matching conversations may still exist in unfetched pages, and a section MUST NOT show an empty or short first page while matching conversations exist beyond the pages already fetched. The total filtered count reported by the server is the bound on fetching; there MUST NOT be a fixed cap on the number of pages fetched that could leave a conversation in neither section.
- **FR-011**: A link naming a conversation MUST open that conversation's thread in the section it is classified into for the viewer, even when the link's tab selection names a different section and even when the conversation falls beyond the first fetched pages of either list. Classification of the named conversation takes precedence over the tab selection in the link. A named conversation that does not exist or that the viewer does not participate in MUST keep the existing no-selection behaviour.

### Conversation view parity

- **FR-012**: A participant MUST be able to read the thread of a support conversation and send or respond in it exactly as in Messages, with the same thread behaviour and actions the Messages view offers for that conversation, including live updates to an open support conversation. Being classified into Support MUST NOT change who may read or respond: participant rights are unchanged by classification and by later designation changes.
- **FR-013**: Opening a support conversation MUST mark it read as opening in Messages does. Unread indicators in the Support list (the unread marker and the per-conversation unread count) MUST behave as in the Messages list. The sidebar inbox unread total MUST continue to count all unread conversations, including support conversations.

### Compose from Support

- **FR-014**: The Support section MUST offer the same compose entry point the Messages section offers. The recipients offered in a compose form opened from Support MUST come only from the designated-only listing of the workspace, MUST exclude the current member, and MUST NOT include any non-designated member. This compose form MUST NOT fetch or offer the full member list, and it MUST work for a member who holds `message:create` without `member:read`.
- **FR-015**: A compose form opened from Support MUST require exactly one designated support user as recipient. It MUST include a message body, which is required, and MAY include the optional subject field with the same behaviour as the Messages compose form, including deriving the title from the participants when no subject is given. Submission MUST use the existing conversation-creation behaviour; if the recipient is no longer designated at submission, the existing server refusal MUST be shown as a normal compose error and no conversation MUST be created.
- **FR-016**: When a conversation is created from Support compose, the member MUST remain in the Support section with the new conversation selected and open there. They MUST NOT be redirected to the Messages section.

### Empty states and silent failure

- **FR-017**: When no designated support user is available to the member — the designated-only listing is empty, lists only the member themselves, or is refused — the Support section MUST show an empty state stating that no support users are available, compose opened from Support MUST offer no selectable recipient and MUST NOT be submittable, and no `member:read` error or other permission error MUST be displayed.
- **FR-018**: When designated support users are available to the member but the member has no support conversations within the current search and active/archived filter, the Support section MUST show an empty conversation-list state for that filter, and compose opened from Support MUST still offer the designated support users.
- **FR-019**: If the designated-only listing cannot be obtained, including the refusal served to a member without `message:create`, the member MUST be treated as having no designated support users available (FR-017 applies and classification treats every conversation as ordinary, so all conversations remain listed under Messages). The failure MUST NOT be displayed as an error and MUST NOT affect the Messages or Notifications sections. The Support tab MUST remain visible to such a member under FR-001.

### Language

- **FR-020**: All new Support UI text (the tab label, the empty states, and Support-specific compose text) MUST be read through the translation function with entries in the English catalog, following CONV-FE-08. Rendering the Support section MUST NOT produce missing-translation-key output. Converting the pre-existing Messages and Notifications text is out of scope.

## Acceptance Criteria

The acceptance criteria of #2007's body are formalized as follows: body AC-1 → AC-1, AC-2, AC-15; body AC-2 → AC-3, AC-4, AC-5; body AC-3 → AC-10, AC-11, AC-6; body AC-4 → AC-6, AC-7, AC-8, AC-9, AC-10; body AC-5 → AC-12, AC-13, AC-16.

- **AC-1**: A tab labelled "Support" sits between Messages and Notifications in the inbox tab bar, visible to every member who can open the inbox area; selecting it shows the Support section, the URL records the Support tab selection with the same tab parameter as the other tabs, and reloading or opening such a link restores the Support section. (covers FR-001, FR-002)
- **AC-2**: The sidebar "Support" entry opens the inbox area with Support selected, and following it never lands on a dead control or a separate page. (covers FR-003)
- **AC-3**: A participant opening a support conversation in Support can read its thread and send a response that appears in the thread, and an incoming message in the open support conversation appears without a manual reload, exactly as in Messages. (covers FR-012)
- **AC-4**: Opening a support conversation with unread messages marks it read; Support list rows show the same unread marker and count as Messages rows; the Support tab shows no count badge; and the sidebar inbox unread total still includes unread support conversations. (covers FR-013, FR-004)
- **AC-5**: In Support, the search text and the active/archived filter restrict the list to matching support conversations with the same semantics as in Messages, and the ordering is newest activity first. (covers FR-009)
- **AC-6**: A direct conversation started from Support compose with a designated support user appears in Support and not in Messages, and its creator lands in Support with it open. (covers FR-005, FR-006, FR-016)
- **AC-7**: An ordinary direct conversation with a non-designated member appears in Messages and not in Support, and a group conversation with three or more participants appears in Messages and not in Support even when one participant is a designated support user. For a designated support user viewing their direct conversation with a non-designated member, that conversation is in Messages, not Support. (covers FR-005, FR-006)
- **AC-8**: A direct conversation with a designated support user created through the Messages compose form appears in Support and not in Messages, because classification does not depend on the creating surface. (covers FR-007, FR-006)
- **AC-9**: When the member's filtered conversations exceed one server page and the matching support conversations lie beyond the first server page, the Support section still shows up to 20 support conversations rather than an empty or short page, and the Messages section likewise shows up to 20 non-support conversations; neither section stops short while matching conversations remain in unfetched pages. (covers FR-010)
- **AC-10**: After a support user's designation is removed (or while they are suspended), their direct conversations move from Support to Messages at the next load and remain readable and answerable there; after a member is newly designated, pre-existing direct conversations with them move from Messages to Support at the next load. (covers FR-008, FR-012)
- **AC-11**: Compose opened from Support offers only designated active support users other than the member themselves, requires exactly one of them, requires a message body, permits an optional subject with title derivation as in Messages compose, and never offers the full member list. (covers FR-014, FR-015)
- **AC-12**: A member holding `message:create` without `member:read` can start a conversation with a designated support user from Support compose, and no `member:read` error is shown at any point in the flow. (covers FR-014, FR-015)
- **AC-13**: When no designated support user is available to the member, Support shows a no-support-users empty state, compose from Support offers no recipient and cannot be submitted, and no permission error is displayed. (covers FR-017)
- **AC-14**: When designated support users exist but the member has no support conversations in the current filter, Support shows an empty conversation-list state and compose from Support still offers the designated support users. (covers FR-018)
- **AC-15**: A link naming a support conversation opens it in Support even when the link selects the Messages tab and even when the conversation is beyond the first fetched pages; a link naming an ordinary conversation opens it in Messages. (covers FR-011)
- **AC-16**: A member without `message:create` sees the Support tab, gets the no-designated-users empty state with compose offering nobody and no error displayed, and still sees all of their conversations under Messages. (covers FR-001, FR-019, FR-017)
- **AC-17**: The Support tab label, empty states, and Support-specific compose text render from the English catalog through the translation function with no missing-key output. (covers FR-020)

## Edge Cases

- The only designated support user is the viewing member themselves: they are excluded from compose recipients (FR-014), so compose offers nobody and FR-017 applies, while their direct conversations with non-designated members stay in Messages under FR-005.
- A support conversation gains a third participant (for example through participant editing in the thread): it stops being a direct conversation and, at the next load, sits in Messages under FR-005 and FR-008. Read and respond rights in it are unchanged.
- A recipient is undesignated between the compose picker loading and submission: the existing server refusal is shown as a compose error, no conversation is created, and the member is not silently redirected (FR-015).
- A search matches only ordinary conversations: Support shows its empty list state for that search (FR-018), and Messages shows the matches; neither section borrows results from the other.
- An archived support conversation: it appears in Support only under the archived filter, exactly as archived ordinary conversations appear only under the archived filter in Messages (FR-009).
- Switching the active workspace: the designated support users and both sections' classifications are re-evaluated for the new workspace; a user designated in one workspace only is not designated in the other.
- The designated-only listing is temporarily unavailable: FR-019's fallback applies (all conversations classified ordinary, no error shown) until it can be obtained again.
- A link names a conversation the viewer does not participate in, or one that no longer exists: the existing no-selection behaviour applies (FR-011); no empty or wrong thread is shown.
- More than 20 matching conversations in a section: only the first 20 in the existing order are listed, as in Messages today; additional conversations remain reachable by a link naming them (FR-011).

## Out of Scope

- Any API change: no server-side support filter on the conversation list, no support flag on conversation participants, and no stored marker classifying a conversation as a support conversation. Segregation is computed in the web app from the existing conversation list payload (participant identifiers, which are already returned) and the existing designated-only listing. A time-stable, creation-time classification is deferred; see Clarifications.
- Groups and group support destinations, purpose or category labels on a designation (such as billing versus technical support), assignment, and routing of support conversations. Groups are the parent issue's stated future evolution.
- Support conversations with more than one recipient, including creating multi-participant conversations from Support compose.
- Any change to designation administration, the full member list, or server-side conversation-creation permissions; the designated-only listing and the creation exception for designated recipients are consumed as they exist.
- Any change to the Messages compose form's member picker, to notification content or generation, or to the conversion of pre-existing inbox text to translated text.
- Unread-count badges on the inbox tabs or changes to the sidebar inbox unread total.

## Clarifications

- Q: Is Support a further tab inside the inbox area or a separate route, what happens to the URL and to existing links, what becomes of the dead sidebar entry, and does the tab carry an unread badge? -> A: A further tab inside the inbox area, placed between Messages and Notifications, following the same tab mechanism the existing tabs already use: the selection is carried in the URL with the same tab parameter (value `support`), restored on reload and deep links, and a conversation identifier in the URL selects that conversation subject to the classification rule in FR-011. The body asks for a section "next to Messages and Notifications" "following the same template as Inbox", and the existing tabs already provide exactly that template with URL-synced selection, so a separate route would duplicate the template and split the conversation selection and link behaviour for no requirement in the body. The sidebar "Support" entry currently pointing nowhere MUST open the inbox with Support selected (FR-003); it is not kept as a dead control and does not become a separate page. The tab carries no unread-count badge, matching the existing tabs, whose unread signalling is per-conversation in the list and in the sidebar inbox total (FR-004, FR-013). (chosen by agent)
- Q: By what mechanism are support conversations segregated from ordinary ones, is segregation one-way or bidirectional, and which conversations count as support conversations when there are three or more participants? -> A: Web-only segregation with bidirectional effect, under a direct-conversation rule. The existing conversation list payload already contains every participant's user identifier and the designated-only listing already returns the designated active members, so a support conversation for the viewer can be decided in the web app by intersecting the other participant's identifier with that set; no new API behaviour is needed to satisfy the body's criteria, and a server change (a list filter, a participant flag, or a stored classification marker) would expand this web-scoped issue for semantics the body does not require — a participant flag alone would not fix pagination or time-stability, and a stored marker would need migration and creation-path decisions. The spec therefore takes no API change (see Out of Scope). Segregation is bidirectional because the body's first paragraph asks to "segregate user-to-user communication from user-to-support communication": support conversations are excluded from Messages just as ordinary ones are excluded from Support (FR-006). Only direct conversations count (FR-005): exactly one other participant, who is a user and currently designated. Multi-participant conversations are never support conversations, which keeps group chats — out of scope per the body — in Messages even when a participant is designated, and keeps a designated member's own ordinary direct conversations in Messages from their point of view, since classification looks at the other participant, not at the viewer. (chosen by agent)
- Q: The server paginates conversations before any client-side classification, so how complete must each section's first page be, and what happens to links naming a conversation beyond the fetched pages? -> A: Each section must present its own first 20 matching conversations within the current search and archived filter, fetching further server pages until 20 matches are collected or the filtered list is exhausted, with no fixed page cap (FR-010). A fixed cap could leave a conversation in neither section, violating the partition in FR-006, so the server-reported total is the only bound. A link naming a conversation must classify that conversation and open it in its own section regardless of the link's tab selection and regardless of the conversation's position in the list pages (FR-011); this preserves the existing notification-link behaviour, which always selects the Messages tab and would otherwise lose support conversations when they are excluded from Messages. (chosen by agent)
- Q: What happens to a conversation's section when designation changes over time — is classification time-stable from creation, or does it follow the current designation? -> A: Classification follows the current designation at each load (FR-008). Designating a member pulls their pre-existing direct conversations into Support; removing the designation, suspending the member, or removing their membership moves those conversations back to Messages; read and respond rights are unaffected either way. A time-stable marker would require an API change with migration and creation-time semantics that no criterion in the body requires, and the body scopes this issue to the web paths, so stability is deferred with the marker. (chosen by agent)
- Q: What exactly does Support compose offer, who can use it without `member:read`, when is the Support section shown to members without `message:create`, and what do the empty states say? -> A: "Simplified" means the recipient source is restricted, per the parent wording: exactly one recipient chosen only from the designated-only listing (excluding the member themselves), with the message body required and the optional subject kept with its existing behaviour; the full member list is never fetched in this form, so a member with `message:create` but without `member:read` can start a conversation with a designated support user (FR-014, FR-015). Exactly one recipient keeps Support-started conversations direct, matching the body's singular "a designated support user" and the direct-conversation rule; multi-recipient support conversations are deferred with Groups. The Support tab itself is shown to every member who can open the inbox area, matching the unconditional Messages and Notifications tabs and the existing always-available treatment of inbox messaging; a member without `message:create` cannot obtain the designated-only listing, so for them no designated users are available: Support shows the no-support-users empty state, compose offers nobody, classification falls back to ordinary for every conversation, and no error is shown (FR-017, FR-019). Two empty states are distinguished: no designated users available (compose offers nobody) versus designated users available but no support conversations in the current filter (compose still offers them) (FR-017, FR-018). (chosen by agent)

## Assumptions

- The designated-only listing exists as specified for #2005: it requires `message:create`, returns only active designated members of the workspace with minimal identity (identifier, display name, avatar URL), and returns an empty list when none are designated. Conversation creation already permits a creator without `member:read` to start a conversation whose other participants are all designated. These were verified in the code at the base of this issue's branch and are consumed unchanged.
- The existing conversation list returns, for each conversation the member participates in, the participants' user identifiers and supports the existing archived, search, ordering, and pagination behaviour; lists are workspace-scoped. Verified at the same base.
- The first-page size of 20 and the newest-activity ordering are the existing Messages list contract and are kept for both conversation sections.
- Links naming a conversation, including the notification links that select the Messages tab, already exist and keep their form; FR-011 states only how the inbox area responds to them.
