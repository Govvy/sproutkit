# Feature Specification: Search users by last name

**Issue**: #2044  **Status**: Clarified  **Areas**: api-http

## User Scenarios and Testing

### User Story 1 - Administrator finds a user by last name (Priority: P1)

An administrator manages users across the deployment and searches the user list by email, first name, or display name. A user's displayed name shows only the initial of the last name, so entering the full last name currently returns nothing. The administrator needs the same search to find the user when given the last name.

**Independent test**: With a user whose first name is distinct from their last name, search the administrator user list using only the full last name and confirm that user is returned; repeat with a partial, differently-cased fragment of the last name.

**Acceptance scenarios**:

1. Given a user with a stored last name, When the administrator user list is searched for that full last name, Then the user is returned.
2. Given a user with a stored last name, When the administrator user list is searched for a case-insensitive fragment of that last name, Then the user is returned.
3. Given a user with no stored profile name, When the administrator user list is searched by email or display name, Then the user is still returned exactly as before.

### User Story 2 - Member finds a conversation by a participant's last name (Priority: P2)

A workspace member searching their conversation list by a participant's name can currently match only the initial of the participant's last name, not the full last name. The member needs the participant's full last name to return the conversation, as it already does for a first name.

**Independent test**: With a conversation that has another participant whose last name is distinct from their first name, search the conversation list using only that participant's full last name and confirm the conversation is returned; confirm a fragment of the last name also returns it.

**Acceptance scenarios**:

1. Given a conversation with a participant who has a stored last name, When the conversation list is searched for that full last name, Then the conversation is returned.
2. Given the existing title and message-preview search, When the conversation list is searched for text matching only the title or preview, Then the conversation is still returned as before.

### User Story 3 - Auditor finds audit entries by the actor's last name (Priority: P2)

A person reviewing audit activity searches by actor name or email. The actor's displayed name shows only the initial of the last name, so searching by the full last name currently misses that actor's entries, in both the workspace audit log and the deployment-wide audit log. The auditor needs both searches to match the actor's last name.

**Independent test**: With audit entries recorded by an actor who has a stored last name, search each audit log using only that last name and confirm the actor's entries are returned with a matching total count.

**Acceptance scenarios**:

1. Given audit entries by an actor with a stored last name, When the workspace audit log is searched for that full last name, Then that actor's entries in the workspace are returned.
2. Given audit entries by an actor with a stored last name, When the deployment-wide audit log is searched for that full last name, Then that actor's entries are returned.
3. Given an audit search term that matches no actor, action, or other searched field, When either audit log is searched, Then the result remains empty with a total count of zero, as before.

## Requirements

- **FR-001**: The administrator user search MUST return a user whose stored last name contains the search term, in addition to the fields it already matches.
- **FR-002**: The administrator user search MUST return a user whose stored first name contains the search term, in addition to the fields it already matches.
- **FR-003**: The conversation list search MUST return a conversation when a participant's stored first or last name contains the search term, in addition to the title, message-preview, and participant display-name matches it already makes.
- **FR-004**: The workspace audit log search MUST return entries whose actor's stored first or last name contains the search term, in addition to the fields it already matches.
- **FR-005**: The deployment-wide audit log search MUST return entries whose actor's stored first or last name contains the search term, in addition to the fields it already matches.
- **FR-006**: On every in-scope search, a user or actor with no stored profile name MUST remain findable by the fields matched today, and MUST NOT be excluded or duplicated because a profile name is absent.
- **FR-007**: Existing search semantics MUST be preserved on every in-scope search: matching is a case-insensitive substring of a single field; multiple administrator search terms remain combined so that each term must match; a term that matches several fields of the same user or actor returns that user or actor once, including in the total count; and on searches that already treat wildcard characters literally, the last-name match MUST treat them literally as well.
- **FR-008**: The workspace-wide search over people MUST continue to match first and last names exactly as it does today.

## Acceptance Criteria

- **AC-1**: Searching the administrator user list for a user's full last name returns that user. (covers FR-001)
- **AC-2**: Searching the administrator user list for a partial, differently-cased fragment of a user's last name returns that user. (covers FR-001, FR-007)
- **AC-3**: Searching the administrator user list for a user's first name, and separately for a fragment of their email, returns that user as before. (covers FR-002, FR-007)
- **AC-4**: Supplying two administrator search terms, one matching the first name and one matching the last name of the same user, returns that user; supplying a second term matching neither field returns no such user. (covers FR-007)
- **AC-5**: Searching the administrator user list for a wildcard character returns no user whose names or email do not literally contain it. (covers FR-007)
- **AC-6**: A user with no stored profile name is returned by an email or display-name search, appears once, and is counted once in the total. (covers FR-006)
- **AC-7**: A single administrator search term that matches both a user's last name and another searched field of the same user returns and counts that user once. (covers FR-006, FR-007)
- **AC-8**: Searching the conversation list for a participant's full last name returns that participant's conversation. (covers FR-003)
- **AC-9**: Searching the conversation list for text matching only a conversation title or message preview returns that conversation as before. (covers FR-003)
- **AC-10**: Searching the workspace audit log for an actor's full last name returns that actor's entries in the workspace. (covers FR-004)
- **AC-11**: Searching the deployment-wide audit log for an actor's full last name returns that actor's entries. (covers FR-005)
- **AC-12**: Searching the workspace-wide people search for a member's last name continues to return that member. (covers FR-008)

## Edge Cases

- A search term equal to the initial of a last name keeps matching through the display name, with no change in results.
- A user whose profile exists but whose last name is empty keeps matching by email and display name, and never matches a last-name term.
- One term containing both a first and a last name separated by a space does not match across the two name fields; it matches only if a single searched field contains the whole term.
- A participant who is not a user does not become searchable by name through the conversation list search.
- An audit search term that is not an identifier keeps behaving as a text search, with no error.
- An empty or whitespace-only search term keeps its current behaviour on every surface; this change adds no new handling for it.

## Out of Scope

- Adding a name search to lists that offer none today, such as the workspace member list and the support-user list; those lists gain no search parameter from this change.
- Changing how a user's display name is formed or shown anywhere.
- Changing the workspace-wide search, which already matches first and last names.
- Changing wildcard handling on searches that do not currently escape wildcards; their existing behaviour is preserved.
- Matching a first-and-last-name phrase within a single term across separate fields.
- Searching any other profile field, such as biography or location, by name.
- Any change to sign-in, registration, or profile editing rules.

## Clarifications

- Q: Must a single term written as a full name match across the first-name and last-name fields? -> A: No. A term remains a substring of one field; two separate administrator terms can match different fields because terms are combined. (chosen by agent — the workspace-wide people search already behaves this way, matching each name field separately)
- Q: Which neighbouring searches that already match users by name are in scope? -> A: The conversation list participant search and both audit log searches are in scope; lists with no name search today are not. (chosen by agent — each in-scope search already matches a user's displayed name and has the same defect; the member and support-user lists expose no name search to fix)
- Q: Must users without a stored profile name keep being found, once only? -> A: Yes, on every in-scope search. (chosen by agent — searches that already tolerate a missing profile row treat it as the model; the administrator user search must not start excluding such users)
- Q: Does the last-name match change how wildcard characters are treated? -> A: No. Searches that already treat wildcards literally keep doing so for the last-name match; other existing wildcard behaviour is unchanged. (chosen by agent — preserving each surface's current matching rules)
- Q: Is the last-name match a substring match, or only a prefix or whole-name match? -> A: A case-insensitive substring match, the same as the email and first-name matches today. (chosen by agent — every affected search already matches by case-insensitive substring)
