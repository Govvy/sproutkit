# Feature Specification: Storage interface, env-selected factory, local + in-memory drivers with contract tests

**Issue**: #1846  **Status**: Clarified  **Areas**: none (no area label on the issue; storage paths are not yet owned in the area index)

## User Scenarios and Testing

### User Story 1 - Application code stores and retrieves objects through one interface (Priority: P1)

Application code, including jobs and scripts that run with no request, user, or workspace context, stores and retrieves objects through one storage interface. A write carries bytes or a stream of chunks; reads stream back incrementally and never buffer the whole object in memory. The same code works unchanged against the local-filesystem driver and the in-memory driver.

**Independent test**: Run the same write, streaming read, inspect, copy, list, and delete script against both drivers and compare the outcomes.

**Acceptance scenarios**:
1. Given either driver, When an object is written from bytes and then from a chunk stream, Then reading it back returns the same bytes with the same size, content type, and digests.
2. Given an object that does not exist, When it is read or inspected, Then a not-found error is raised; When it is deleted, Then the call succeeds anyway.
3. Given a stored object, When an expiring download address is requested, Then the object downloads before the expiry, the download carries the requested filename when one is given, and the download fails after the expiry.

### User Story 2 - The operator selects the backend with one setting (Priority: P1)

An operator selects the storage backend for a deployment with a single driver-selection setting, following the same env-selected driver pattern the secret store and the email sender already use. An unsupported value fails fast at startup and names the supported options.

**Independent test**: Build the storage handle with each supported setting value and with an unsupported value, and observe which driver is produced and what error the unsupported value raises.

**Acceptance scenarios**:
1. Given the setting names a supported driver, When the storage handle is built, Then operations run against that driver.
2. Given the setting names an unsupported driver, When the storage handle is built, Then construction fails immediately with an error naming the supported options.

### User Story 3 - A future driver proves itself against the shared contract (Priority: P2)

A contributor adding a later driver runs one shared contract suite, unchanged, against the new driver and gets a pass/fail signal for whether the driver honours the interface.

**Independent test**: Run the shared contract suite against the local driver and the in-memory driver without modification.

**Acceptance scenarios**:
1. Given the shared contract suite, When it runs against each of the two drivers, Then every case passes on both with no driver-specific branching in the suite.

## Requirements

- **FR-001**: The system MUST expose one async storage interface with: put (accepting bytes or a chunk stream, returning the key, size, content type, SHA-256 digest, and etag of the stored object), get (an async iterator yielding the object in chunks incrementally, released by exhausting the iteration), open (an async context manager inside which the object is read in chunks, with the underlying resource released when the context exits, even if reading did not finish), head and exists, idempotent delete, delete by prefix, paginated list, copy, signed_url (expiring, with an optional download filename), and public_url (under a configurable base URL). Streaming reads MUST NOT buffer the whole object in memory. The default chunk size is 64 KiB when the caller does not choose one.
- **FR-002**: The system MUST run I/O that would block in a thread pool so driver operations do not stall the event loop.
- **FR-003**: The system MUST reject keys containing `..`, keys with a leading `/`, empty keys, and keys longer than the configured maximum (1024 characters by default), on every operation that takes a key.
- **FR-004**: The system MUST raise typed errors in these situations: not-found when reading, inspecting, copying from, or signing an absent key (both drivers; delete of an absent key is not an error); access-denied when the underlying store refuses access for permission reasons (the local driver maps the operating-system permission refusal to this error); storage-unavailable when the underlying store cannot be used at all, such as the local driver's configured directory cannot be created or accessed, or another underlying failure that is neither permission nor not-found. The in-memory driver MUST NOT raise access-denied or storage-unavailable during normal operations, so those two mappings are verified on the local driver and are not asserted by the shared contract cases.
- **FR-005**: The system MUST support one configurable global prefix applied to keys, and a content-addressed helper that derives a key of the form `<prefix>/<sha256>.<ext>` so identical content yields identical keys.
- **FR-006**: The system MUST build the storage handle from a single driver-selection setting following the existing env-selected driver pattern (documented default: the local driver). An unsupported value MUST fail at build time with an error naming the supported options.
- **FR-007**: The local driver MUST persist objects under a configurable directory and MUST serve expiring download addresses through the API itself (app-signed, expiring after a configurable lifetime, default 900 seconds), so the same calling code works when a later driver serves presigned addresses instead. A signed address MUST honour the optional download filename, MUST stop working after expiry, and public_url MUST compose the configurable base URL with the key. The in-memory driver MUST expose the same signed_url and public_url operations with the same shapes.
- **FR-008**: The system MUST provide one shared contract suite that runs unchanged against the local and in-memory drivers.
- **FR-009**: The interface MUST be callable with no request, user, or workspace context, so jobs and scripts can use it directly.

## Acceptance Criteria

- **AC-1**: Writing bytes and writing a chunk stream both round-trip through the interface on both drivers, returning the correct key, size, content type, SHA-256 digest, and etag (covers FR-001).
- **AC-2**: Streaming reads via get exhaust without an explicit close and via open release the resource on context exit, neither buffering the whole object; head/exists, idempotent delete, delete by prefix, paginated list, and copy behave identically on both drivers (covers FR-001).
- **AC-3**: A blocking driver operation does not stall the event loop while it runs (covers FR-002).
- **AC-4**: Keys containing `..`, keys with a leading `/`, empty keys, and over-length keys are rejected on both drivers; a missing key raises not-found on read/inspect/copy/sign; a permission refusal and an unusable backing directory on the local driver raise access-denied and storage-unavailable respectively; the in-memory driver raises neither of those two during normal operations (covers FR-003, FR-004).
- **AC-5**: A configurable global prefix is applied to stored keys, and the content-addressed helper yields the same key for the same content and a different key for different content (covers FR-005).
- **AC-6**: The factory builds the matching driver for each supported setting value, defaults to the local driver when unset, and an unsupported value errors immediately naming the supported options (covers FR-006).
- **AC-7**: The local driver persists objects under its configured directory across a restart of the handle; app-served signed URLs download the object before expiry, fail after expiry, honour the download filename, and public_url composes the configured base URL with the key (covers FR-007).
- **AC-8**: The shared contract suite passes unchanged on both the local and in-memory drivers, and the interface is exercised successfully with no request, user, or workspace context (covers FR-008, FR-009, and the context-free use in FR-001).

## Edge Cases

- An empty object (zero bytes) round-trips, with the digest of empty content.
- Overwriting an existing key replaces the object completely; concurrent writes to the same key leave one complete value, never an interleaving of two values.
- Delete by prefix with no matching keys, and list past the last page, succeed with empty results.
- A signed URL used exactly at its expiry, or with a tampered signature component, fails.
- A key exactly at the maximum length is accepted; one character over is rejected.
- Copying from an absent key raises not-found; copying onto an existing key replaces the destination.

## Out of Scope

- The S3-compatible driver (a later sibling issue).
- The stored-files record table and its migration (a later sibling issue).
- Upload and download endpoints for application consumers, multipart uploads, and size/type limits (a later sibling issue); only the minimal app-served download path needed for the local driver's expiring URLs is in scope here.
- The first consumer that uses storage (a later sibling issue).
- Orphaned-object cleanup and lifecycle rules.
- CDN signing and any new dependency.

## Clarifications

- Q: What distinguishes `get` from `open`, since both stream? -> A: `get` is an async iterator released by exhausting it; `open` is an async context manager that releases the underlying resource on exit even if reading is unfinished (chosen by agent).
- Q: Which concrete situations raise access-denied and storage-unavailable on each driver? -> A: Local driver: an operating-system permission refusal maps to access-denied, and an uncreatable or inaccessible configured directory (or other non-permission, non-not-found underlying failure) maps to storage-unavailable. The in-memory driver raises neither during normal operations, so the shared contract suite asserts only not-found and the local driver carries the other two mappings (chosen by agent).
- Q: What are the numeric defaults? -> A: Maximum key length 1024 characters, default list page size 100, default signed-URL lifetime 900 seconds, default stream chunk size 64 KiB, and `application/octet-stream` as the default content type when the caller gives none (chosen by agent).
- Q: Which driver is the default when the setting is unset, and how much serving belongs to this issue? -> A: The local driver is the default, matching the local-for-development intent of the parent epic. Only the minimal app-served, expiring download path needed for signed URLs belongs here; full upload/download endpoints belong to the later sibling issue (chosen by agent).
