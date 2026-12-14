# Feature Specification: Serialized identity unlink guard

**Issue**: #2036  **Status**: Clarified  **Areas**: area:api-domain

## User Scenarios and Testing

### User Story 1 - Concurrent unlinks cannot strand an account (Priority: P1)

A signed-in user with no effective password and exactly two linked identities issues both unlink requests at the same time, from the same or different application replicas. Exactly one request succeeds. The other is refused as a last-sign-in-method violation. The account always keeps at least one sign-in method, whichever request wins.

**Independent test**: Create a passwordless account with two linked identities. Issue the two unlink requests concurrently and repeatedly. Assert exactly one success and one last-method refusal, and exactly one identity remaining after both settle, with no server error.

**Acceptance scenarios**:

1. Given a passwordless account with exactly two linked identities, When both identities are unlinked concurrently, Then exactly one unlink succeeds, the other is refused as the last sign-in method, and exactly one identity remains.
2. Given a passwordless account with exactly two linked identities, When the concurrent unlinks settle in either order, Then the account is never left with zero sign-in methods.

### User Story 2 - Normal unlink still works (Priority: P1)

A signed-in user unlinks an identity while another sign-in method remains, or while an effective password remains. The unlink succeeds exactly as it does for sequential requests, including when a concurrent unlink is also in flight but a sign-in method still remains afterwards.

**Independent test**: With three identities, unlink two concurrently and confirm both succeed and one remains. With one identity and an effective password, unlink it and confirm success and no identities remain.

**Acceptance scenarios**:

1. Given an account with three linked identities and no effective password, When two identities are unlinked concurrently, Then both succeed and the third remains.
2. Given an account with one linked identity and an effective password, When that identity is unlinked, Then it succeeds and the password remains a sign-in method.
3. Given an account with two linked identities and an effective password, When both identities are unlinked concurrently, Then both may succeed and the password remains a sign-in method.

### User Story 3 - Duplicate concurrent unlink of one identity (Priority: P2)

The same identity is unlinked twice concurrently. One request succeeds and the other reports that the linked account is not found, matching the sequential outcome for an already-removed identity. Neither request produces a server error.

**Independent test**: Issue two concurrent unlink requests for the same identity. Assert one success, one not-found outcome, and no remaining copy of that identity.

**Acceptance scenarios**:

1. Given one linked identity, When the same identity is unlinked twice concurrently, Then exactly one request succeeds, the other returns the not-found outcome for a missing linked account, and the identity is gone.

## Requirements

- **FR-001**: The system MUST serialize concurrent unlink decisions for one account so that the last-sign-in-method check and the removal it guards are decided against the same account state, across concurrent requests in different processes or application replicas.
- **FR-002**: The system MUST refuse to remove an account's last effective sign-in method. An identity is the last effective method only when no other identity remains and no effective password remains.
- **FR-003**: A password counts as an effective remaining method only when a password is set and password sign-in is enabled. A set password with password sign-in disabled does not count.
- **FR-004**: When concurrent unlink requests target different identities and removing both would strand the account, exactly one MUST succeed and each other MUST be refused as the last sign-in method.
- **FR-005**: When concurrent unlink requests target the same identity, exactly one MUST succeed and the other MUST receive the not-found outcome for a missing or foreign linked account.
- **FR-006**: Sequential unlink outcomes MUST NOT change: success when a method remains, last-method refusal for the sole effective method, and not-found for a missing or another account's identity.
- **FR-007**: The system MUST write exactly one audit record for each successful unlink, recording the provider of the removed identity, and MUST write no audit record for a refused unlink.
- **FR-008**: A refused unlink MUST NOT remove any identity, change the password state, or otherwise alter the account.

## Acceptance Criteria

- **AC-1**: Given a passwordless account with exactly two identities, when both are unlinked concurrently, then exactly one succeeds, the other is refused as the last sign-in method, exactly one identity remains, and no server error occurs. (covers FR-001, FR-002, FR-004)
- **AC-2**: Given a passwordless account with exactly one identity, when it is unlinked sequentially, then it is refused as the last sign-in method and the identity remains. (covers FR-002, FR-006)
- **AC-3**: Given an account with three identities and no effective password, when two are unlinked concurrently, then both succeed and one identity remains; sequentially, unlinking one identity while another remains also succeeds. (covers FR-001, FR-006)
- **AC-4**: Given one linked identity, when the same identity is unlinked twice concurrently, then exactly one succeeds, the other returns the not-found outcome, the identity is gone, and no server error occurs. (covers FR-005)
- **AC-5**: Given one identity with a set password and password sign-in enabled, when the identity is unlinked, then it succeeds; given a set password with password sign-in disabled, when the sole identity is unlinked, then it is refused as the last sign-in method and the identity remains. (covers FR-003)
- **AC-6**: Given two identities and an effective password, when both identities are unlinked concurrently, then both may succeed, no identities remain, the password remains, and neither is refused solely because of the concurrency. (covers FR-001, FR-003)
- **AC-7**: For each successful unlink there is exactly one audit record naming the removed identity's provider and no other identity details; for each refused unlink there is no audit record, including the losing request in AC-1 and AC-4 refusals. (covers FR-007)
- **AC-8**: Given sequential requests, unlinking a missing or another account's identity returns the existing not-found outcome, unlinking the sole effective method returns the existing last-method refusal, and unlinking with a remaining method returns success, with the same error codes as before this change. (covers FR-006, FR-008)

## Edge Cases

- Concurrent unlinks of two of three identities: both succeed because one identity remains afterwards.
- Concurrent unlinks where one request carries an effective password as the remaining method: the password is re-evaluated for each request, so neither request is refused for concurrency alone.
- Two concurrent requests for the same identity where that identity is the sole effective method and no password is effective: neither removes it; the sequential last-method refusal applies and the identity remains.
- A concurrent link adds a method while unlinks are in flight: linking is unchanged by this work and can only increase the methods remaining; a refusal issued before that link commits is acceptable and must not strand the account.
- Repeated concurrent attempts after one refusal: each new attempt is decided against the settled state, so unlinking the remaining sole identity is still refused.

## Out of Scope

- Changing the last-sign-in-method definition, the existing error outcomes, or sequential unlink behaviour.
- Changing how identities are linked, how passwords are set or changed, or account deletion.
- A database schema change or a new sign-in method.
- Recovery flows for accounts already stranded before this change.

## Clarifications

- Q: Which locking or transaction mechanism must be used? -> A: The spec fixes only the observable contract. The plan chooses the mechanism from the codebase's actual transaction model and states how it is proven on the production database engine and what the test database can and cannot prove. (chosen by agent)
- Q: Does a concurrently losing request for the same identity get a last-method refusal or a not-found outcome? -> A: Not-found, matching the sequential outcome after the first removal. (chosen by agent)
- Q: Should protection hold only within one application process? -> A: No. Concurrent requests may run in different replicas, so the observable guarantee must hold across processes. (chosen by agent)
- Q: What happens to audit records for refused concurrent requests? -> A: None. Exactly one audit record per successful unlink only. (chosen by agent)
