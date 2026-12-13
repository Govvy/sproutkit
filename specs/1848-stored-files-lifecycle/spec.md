# Feature Specification: Stored files table, migration, and file lifecycle helpers

**Issue**: #1848  **Status**: Clarified  **Areas**: api-domain

## User Scenarios and Testing

### User Story 1 - Register an upload and mark it ready with adapter-reported metadata (Priority: P1)

Application code records a file in a workspace before or alongside writing its object through the storage adapter. Registration creates a pending record. Once the object exists in storage, completing the record fills in its size, content type, and SHA-256 digest from the adapter's own metadata for that key and marks the record ready. A ready record is the record later download authorization and cleanup read, instead of listing the storage bucket.

**Independent test**: Against the in-memory storage driver and a scratch database, register a pending record, write an object through the adapter, and complete the record; then inspect the record and compare its metadata with the adapter's metadata for the key.

**Acceptance scenarios**:
1. Given an existing workspace and a valid unused key, When a record is registered, Then a pending record exists for that workspace and key with creation and update timestamps, no size, content type, or digest yet, and the supplied owner reference and creator when given.
2. Given a pending record whose object was written through the adapter, When the record is completed, Then it is ready and its size, content type, and SHA-256 digest equal the adapter's metadata for that key.
3. Given a pending record with no stored object, When completion is attempted, Then completion fails and the record remains pending.
4. Given an already ready record, When completion is repeated, Then the call succeeds and the record is unchanged.

### User Story 2 - Workspace isolation is enforced by the helpers (Priority: P1)

Every file belongs to exactly one workspace. Service-layer helpers that read or mutate a record require the workspace context and enforce it: a record addressed through a different workspace is indistinguishable from an absent record, so no helper path can read, complete, or delete another workspace's file. HTTP membership and permission checks remain the responsibility of the later endpoint layer; this issue adds no HTTP surface.

**Independent test**: Register and complete a file in one workspace, then attempt get, list, complete, and delete for it through a second workspace and confirm each attempt fails as absent and the record and object are unchanged.

**Acceptance scenarios**:
1. Given a ready file in workspace A, When it is fetched or listed through workspace B, Then it is not returned.
2. Given a pending file in workspace A, When completion or deletion is attempted through workspace B, Then the attempt fails as absent and the record stays pending with any object untouched.
3. Given files in two workspaces, When one workspace's files are listed, Then only that workspace's files are returned.

### User Story 3 - Deleting a file or its owner removes the object and the record (Priority: P1)

Deleting a file through the helpers removes its storage object through the adapter and removes its record. Deleting by owner reference removes every file of that owner in the workspace, which is the cleanup path a later owning-record deletion (such as a message deletion) will call. If removing the object through the adapter fails, the error propagates and the record remains so the deletion can be retried.

**Independent test**: Complete files belonging to different owners and to no owner in one workspace, delete one file directly and the rest by owner, and confirm via the adapter and the table that exactly the intended objects and records are gone.

**Acceptance scenarios**:
1. Given a ready file, When it is deleted in its workspace, Then its object is gone from storage and its record no longer exists.
2. Given a pending file, or a ready file whose object is already absent, When it is deleted, Then the call succeeds and the record no longer exists.
3. Given several files with one owner reference plus files with other owners and files with no owner, When files are deleted by that owner reference in that workspace, Then each of that owner's objects and records is removed and all other files are untouched.
4. Given a storage failure while deleting an object, When deletion is attempted, Then the error propagates and the record still exists.

### User Story 4 - Deleting a workspace removes its file records (Priority: P2)

Deleting a workspace removes every stored-file record belonging to it, whatever their status or owner, and leaves other workspaces' records untouched. This bulk path removes records only; any objects it leaves in storage become orphaned objects for the later cleanup job to sweep. Explicit file and owner deletion through the helpers (User Story 3) remains the path that removes objects immediately.

**Independent test**: Create pending, ready, owned, and unowned files in a workspace and a file in a second workspace, delete the first workspace, and confirm no record of the first workspace remains while the second workspace's record is intact.

**Acceptance scenarios**:
1. Given pending and ready files in a workspace, When the workspace is deleted, Then no stored-file record for that workspace exists afterwards.
2. Given a file in a second workspace, When the first workspace is deleted, Then the second workspace's record is unchanged.

### User Story 5 - Abandoned uploads are findable without a request context (Priority: P2)

A later cleanup job, running with no request, user, or workspace context, must be able to find abandoned uploads. A pending record older than a given instant is abandoned; ready records are never abandoned. The table must support that query across all workspaces and must support looking a record up by its key across all workspaces, as internal service-layer capabilities only.

**Independent test**: Create pending records before and after a chosen instant in two workspaces and a ready record before that instant, then run the abandoned-upload query at that instant and a global by-key lookup.

**Acceptance scenarios**:
1. Given pending records created before and after an instant in different workspaces and a ready record created before it, When pending records older than the instant are queried, Then exactly the older pending records are returned.
2. Given a record in any workspace, When it is looked up by key through the internal capability, Then that record is returned.

## Requirements

- **FR-001**: Every stored-file record MUST have a system-generated unique identifier, MUST belong to exactly one workspace through a required workspace reference (a record without a workspace MUST NOT be storable), and MUST carry the storage key of its object and a status of pending or ready.
- **FR-002**: A ready record MUST carry a size, a content type, and a SHA-256 digest, each filled from the storage adapter's metadata for the object's key at completion time, never from caller-supplied values. While a record is pending these three fields MUST be absent. The adapter's etag MUST NOT be stored.
- **FR-003**: A storage key MUST be unique across all records, regardless of workspace; registering a key that is already registered MUST fail. Registration MUST reject keys the storage interface rejects (empty, leading-slash, containing a parent-directory segment, or over the interface's maximum length).
- **FR-004**: A record MAY carry an owner reference made of an owner type and an owner identifier naming the owning record inside the record's workspace; the two parts MUST be present together or absent together. The owner reference MUST NOT replace the workspace reference for authorization or workspace deletion. A record MUST carry the identifier of the user who created it when there is one; it is absent for files created by jobs, scripts, or other system actors.
- **FR-005**: Every record MUST have creation and update timestamps, set when the record is registered and kept current on completion and every later mutation. No separate expiry or completion timestamp is required: abandonment is defined by pending status plus creation time.
- **FR-006**: The system MUST provide a register capability that creates a pending record for an existing workspace and a valid, unused key, with optional owner reference and creator. It MUST fail without creating a record when the workspace does not exist, the key is invalid or already registered, or the owner reference is half present.
- **FR-007**: The system MUST provide a complete capability that marks a pending record ready, filling size, content type, and SHA-256 digest from the adapter's metadata for its key. Completing a record whose object is absent MUST fail and leave the record pending. Completing an already ready record MUST succeed and leave it unchanged.
- **FR-008**: The system MUST provide workspace-scoped read capabilities: fetch a record in a given workspace, and list a workspace's records with optional filtering by owner reference and by status. Records of other workspaces MUST NOT be returned.
- **FR-009**: The system MUST provide a delete capability for one file in its workspace that removes the object through the adapter and then removes the record. A missing object MUST NOT make deletion fail. When the adapter removal fails, the error MUST propagate and the record MUST remain. The same capability discards a pending file whose object may never have been written.
- **FR-010**: The system MUST provide a delete-by-owner capability that, for a given workspace and owner reference, removes every matching record and its object through the adapter, whatever the record's status. Records of other owners, records with no owner, and records of other workspaces MUST NOT be affected.
- **FR-011**: Deleting a workspace MUST remove all of its stored-file records, of every status and owner, and no record of that workspace may survive it. Objects left in storage by this bulk path are orphans for the later cleanup job; immediate object removal is required only on the explicit file and owner deletion paths of FR-009 and FR-010.
- **FR-012**: The system MUST provide internal, non-workspace capabilities for later system actors: query pending records created before a given instant across all workspaces, and look a record up by key across all workspaces. These MUST NOT be exposed as a way for a workspace caller to read another workspace's files.
- **FR-013**: These capabilities MUST be service-layer only: this issue adds no HTTP endpoints, request or response schemas, interface changes, settings, or permission strings. Every workspace-scoped capability MUST require the workspace context and enforce it for reads and mutations alike. Membership and permission checks for HTTP callers belong to the later endpoint issue and follow the existing permission catalog conventions. Capabilities MUST remain callable with no request or user context when the workspace (or, for FR-012, the query instant) is supplied explicitly.
- **FR-014**: Register, complete, and delete mutations MUST emit audit entries through the existing audit publication pattern when an actor is supplied, and MUST succeed with no actor supplied.
- **FR-015**: The table MUST be added by one new migration generated from the models with a 14-digit timestamp revision identifier, reviewed for nullability and defaults. The schema MUST support lookup by workspace, the unique key, owner reference within a workspace, and the pending-status-with-creation-time query of FR-012. Upgrading and downgrading MUST both run cleanly on SQLite and PostgreSQL, there MUST be exactly one template migration head afterwards, and models MUST match migrations.

## Acceptance Criteria

- **AC-1**: One generated migration with a 14-digit timestamp revision identifier creates the table; upgrade and downgrade run cleanly on SQLite and PostgreSQL; exactly one template head exists and models match migrations afterwards (covers FR-015).
- **AC-2**: Registering a file for an existing workspace with a valid unused key creates a pending record with its workspace, key, timestamps, and any supplied owner reference and creator, and with no size, content type, or digest; registering with a nonexistent workspace, an invalid or duplicate key, or a half-present owner reference fails and creates no record (covers FR-001, FR-003, FR-004, FR-005, FR-006).
- **AC-3**: After the object is written through the adapter, completing its pending record makes it ready with size, content type, and SHA-256 digest equal to the adapter's metadata for that key; completing a record with no stored object fails and leaves it pending; repeating completion on a ready record succeeds with the record unchanged (covers FR-002, FR-007).
- **AC-4**: A file fetched, listed, completed, or deleted through a workspace other than its own behaves as absent and leaves the record and object unchanged; fetching and listing in its own workspace return it, and a workspace listing contains only that workspace's files (covers FR-008, FR-013).
- **AC-5**: Deleting a ready file in its workspace removes its object through the adapter and its record; deleting a pending file or a file whose object is already absent succeeds and removes the record (covers FR-009).
- **AC-6**: When the adapter fails to remove an object during deletion, the error propagates and the record still exists afterwards (covers FR-009).
- **AC-7**: Deleting by owner reference in a workspace removes the objects and records of every file with that owner reference there, and leaves files of other owners, files with no owner, and files of other workspaces untouched (covers FR-004, FR-010).
- **AC-8**: Deleting a workspace removes all of its stored-file records of every status and owner, leaves another workspace's records unchanged, and any objects it leaves in storage are left for the later orphan sweep (covers FR-011).
- **AC-9**: Querying pending records older than a given instant across workspaces returns exactly the pending records created before that instant, excluding ready records and newer pending records; looking a record up by key through the internal capability returns it regardless of workspace (covers FR-012).
- **AC-10**: Register, complete, and delete performed with a supplied actor emit audit entries through the existing pattern; the same operations with no actor succeed, with the creator absent on registration (covers FR-013, FR-014).

## Edge Cases

- A zero-byte object completes as a ready record with size zero and the digest of empty content.
- Two concurrent registrations of the same key produce exactly one record; the other registration fails.
- Completing a record that is deleted concurrently MUST NOT resurrect the record; the completion fails as absent.
- If the object at a key is overwritten between writing and completion, completion records the adapter's current metadata for that key, because a key has exactly one record and one object.
- If removing one object's storage fails partway through a delete-by-owner, the error propagates, files already removed stay removed, and the remaining files stay untouched for a retry or the later cleanup job.
- The same content stored for two workspaces is stored under two different keys by the later endpoint layer; this table never deduplicates across workspaces, because a duplicate key registration fails regardless of workspace.
- Malformed workspace or record identifiers are rejected the way existing identifier handling rejects them, with no partial writes.

## Out of Scope

- Upload and download HTTP endpoints, per-consumer size and type limits, content-type sniffing of request bodies, and expiring download addresses (a later sibling issue).
- Message attachments, deleting a message's files from the message side, and avatar uploads (a later sibling issue); only the owner-reference cleanup capability they will call is in scope here.
- The cleanup job itself: its registration, schedule, bucket listing, orphan and dangling-record removal, and expiry execution (a later sibling issue). Only the pending-age and by-key query capabilities it will read are in scope here.
- Deleting objects left behind by the bulk workspace-deletion path; those are orphans for the cleanup job.
- Presigned direct-to-storage uploads and server-side encryption options.
- Any web interface, new settings, or new permission strings.
- Migrating or backfilling any existing stored objects; none exist yet.

## Clarifications

- Q: Is the owner shape workspace-only or a generic owner reference? -> A: Every record MUST belong to exactly one workspace through a required workspace reference, which is the authorization and workspace-deletion anchor at this layer. In addition, a record MAY carry an optional generic owner reference (owner type plus owner identifier, both or neither) naming an owning record inside that same workspace, such as a message in a later issue. The owner reference exists so owner deletion can find and remove its files; it never substitutes for the workspace reference, and cross-workspace access is denied at the helper level regardless of owner (chosen by agent).
- Q: Which lifecycle states and fields exist, and what makes an upload abandoned? -> A: Exactly two states, pending and ready. Registration creates pending; completion fills size, content type, and SHA-256 digest from the adapter's metadata and makes the record ready. Deleting or discarding a file is an action that removes the record (and its object), not a further state, so there are no discarded or deleted states. Keys are unique across all records, timestamps are always present, and no expiry or completion column is added: an abandoned upload is a pending record whose creation time is older than the cleanup job's window, which is exactly the status-plus-creation-time predicate of FR-012. The adapter's etag is not stored (chosen by agent).
- Q: What happens to rows and objects when an owning record is deleted? -> A: No stored-file row may survive its workspace, and explicit file or owner deletion through the helpers removes the object through the adapter together with the record. The bulk workspace-deletion path removes records only, per the existing service-level cascade convention for workspace tables (the schema-level mechanism is the plan's choice); objects it leaves behind are orphans that the later cleanup job sweeps. A future message deletion must go through the delete-by-owner helper, so its objects are removed immediately (chosen by agent).
- Q: Who may call the helpers, and where are permission checks? -> A: The helpers are service-layer capabilities only, callable with explicit workspace context and, for the internal queries, with no request or user context at all. Workspace scoping is enforced inside the helpers for reads and mutations; workspace membership and permission checks for HTTP callers belong to the later endpoint issue, follow the existing permission catalog conventions, and add no new permission strings here. Mutations emit audit entries when an actor is supplied and otherwise succeed without one (chosen by agent).
- Q: What migration shape is required? -> A: One generated template migration with a 14-digit timestamp revision identifier, created from the models and reviewed for nullability and defaults. It must upgrade and downgrade cleanly on SQLite and PostgreSQL, leave exactly one template head, and keep models matching migrations (chosen by agent).
