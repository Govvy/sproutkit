# Feature Specification: Orphan and abandoned-upload cleanup scheduled job

**Issue**: #1851  **Status**: Clarified  **Areas**: api-events, api-domain, api-http

## User Scenarios and Testing

### User Story 1 - Unattended scheduled cleanup (Priority: P1)

An operator deploys the system and relies on storage hygiene to happen without anyone invoking it: a global scheduled job runs on its own, with no request, user, or workspace context, and keeps the object store and the file records consistent with each other.

**Independent test**: In a development deployment, trigger one run of the job with no caller context and confirm the run succeeds and is recorded as a successful run, without any user being signed in and without any workspace being selected.

**Acceptance scenarios**:

1. Given a fresh deployment, When the job's first scheduled occurrence arrives, Then the job runs on the default schedule with no request, user, or workspace context and the run is recorded.
2. Given the job definition, When an operator inspects it, Then it is a global job, enabled by default, on the daily default schedule, editable through the existing job-administration conventions.

### User Story 2 - Sweep removes exactly the three stale categories (Priority: P1)

Storage drifts out of sync with the file records over time: objects are left with no record, records point at objects that no longer exist, and uploads interrupted mid-request leave records stuck in the pending state. The scheduled job removes each category and leaves every live file untouched, so operators do not have to reconcile storage by hand and legitimate uploads are never collateral damage.

**Independent test**: Seed a mixed fixture containing one orphan object, one ready record whose object is gone, one expired pending upload whose object exists, one expired pending upload whose object never arrived, one ready record with its object present, and one young (not yet expired) pending upload. Run the job once and confirm exactly the first four are gone and the last two are intact.

**Acceptance scenarios**:

1. Given an object with no file record, When the job runs, Then the object is deleted from storage.
2. Given a ready record whose object is gone, When the job runs, Then the record is deleted.
3. Given a pending record older than the expiry window whose object exists, When the job runs, Then the object is deleted and then the record is deleted.
4. Given a pending record older than the expiry window whose object never arrived, When the job runs, Then the record is deleted without error.
5. Given a ready record with its object present, or a pending record younger than the expiry window, When the job runs, Then both the object and the record remain untouched.

### User Story 3 - Failures are visible and never delete live files (Priority: P1)

Storage and database failures are routine (permission changes, outages, transient errors), and a cleanup job that guesses under failure would destroy live user files. The job must therefore fail closed: when it cannot tell what is stale, it deletes nothing and reports failure; when an individual item cannot be handled safely, that item is kept and the run is reported as failed. Each run logs how much of each category it removed, so an operator can see both the effect of a run and that a run failed.

**Independent test**: Run the job against fixtures where the storage listing fails, and separately where inspecting or deleting one item is refused. Confirm the listing-failure run deletes nothing and is recorded as failed, and the refused-item run keeps that item, still removes the other stale items, logs the counts, and is recorded as failed.

**Acceptance scenarios**:

1. Given the storage listing or a database query fails while the job is determining what is stale, When the run ends, Then no object and no record has been deleted in that run and the run is recorded as failed.
2. Given one candidate item whose inspection or deletion is refused or transiently fails, When the job runs, Then that item (object and/or record) is kept, the remaining candidates are still handled, the removed and skipped counts are logged, and the run is recorded as failed.
3. Given a successful run, When an operator reads the run's log, Then it shows the counts removed per category and the skipped counts, with no storage credentials and no signed URLs anywhere in the log.

## Requirements

- **FR-001**: The system MUST register the cleanup as a global scheduled job in the existing job registry, enabled by default, with a default schedule of daily at 06:00 UTC (`0 6 * * *`). The schedule is the code-owned baseline and remains editable through the existing job-definition conventions.
- **FR-002**: The job MUST run with no request, user, or workspace context, opening its own database session and using the configured storage adapter, and its sweep MUST cover records and objects from all workspaces system-wide rather than a single workspace.
- **FR-003**: The expiry window for abandoned pending uploads MUST be a named deployment setting, settable through the environment variable `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS`, defaulting to 24 hours, documented with its default in the deployment configuration template, and accepting only values of 0 or more. A value of 0 MUST disable the expired-pending category (no pending upload ever expires) while the other two categories still run.
- **FR-004**: A pending upload MUST count as expired only when its status is pending and its creation time is strictly older than the run's start time minus the expiry window. The cutoff MUST be computed once per run from a single run-start instant. A ready record MUST never be treated as an expired pending upload, and a pending record less than or equal to the window old MUST NOT be removed by this category.
- **FR-005**: A record MUST count as dangling only when its status is ready and a fresh storage inspection of its object definitively reports the object absent. Pending records MUST NOT be removed as dangling, regardless of whether their object exists yet, because a young pending record may simply not have stored its object yet; pending records are removed only by the expiry category.
- **FR-006**: An object MUST count as orphaned when it is visible through the configured storage adapter and no file record exists for its key.
- **FR-007**: The job MUST first determine the complete candidate set for all three categories and only then delete anything. If determining candidates fails at any point — the storage listing fails on any page, or a database query fails — the run MUST abort before any deletion in that run, delete no object and no record, and be recorded as failed.
- **FR-008**: The job MUST handle the categories in the order expired pending uploads, then dangling records, then orphan objects. The three categories are disjoint (pending-and-expired, ready-with-object-absent, object-with-no-record), so every removed item MUST be counted in exactly one category.
- **FR-009**: Every deletion MUST re-validate its precondition immediately before deleting, using fresh state rather than only the state seen during candidate determination: an object MUST be deleted only if a fresh lookup at delete time still finds no record for its key; a dangling record MUST still be ready and its object MUST still be definitively absent; an expired-pending record MUST still be pending and still older than the window. This is safe for in-flight uploads because the upload flow registers the file record before it stores the object, so an object being written already has a record and can never pass the fresh no-record check.
- **FR-010**: Removing an expired pending upload MUST delete the object first and the record second. An absent object is a success path, not an error: when the object was never stored or is already gone, the record is still removed. If deleting the object fails, the record MUST remain for the next run and the item MUST be counted as skipped.
- **FR-011**: A dangling record MUST be deleted only on a definitive object-absent result. Refused access, the storage being unavailable, and any transient or ambiguous inspection result MUST keep the record and count the item as skipped; ambiguity MUST never be treated as absence.
- **FR-012**: If deleting an orphan object fails for any reason, the object MUST be kept and counted as skipped; the failure MUST NOT affect the handling of other candidates.
- **FR-013**: A per-item failure (refused or transient inspection or deletion) MUST skip only that item, MUST NOT delete any live file, and MUST NOT stop the remaining candidates from being handled. At the end of the run the job MUST report failure (the run is recorded as failed) whenever at least one item was skipped or the determination phase aborted, and MUST report success only when no item was skipped.
- **FR-014**: Every run MUST log at INFO level the counts removed per category (expired pending uploads, dangling records, orphan objects) and the skipped counts, including on runs that end failed after partial removal. Individual keys are NOT required at INFO level; counts are the required record of what a run removed. Storage credentials and signed URLs MUST NOT be logged at any level.
- **FR-015**: Candidate determination MUST stream through the storage listing and the file records in pages, following the adapter's paginated listing contract, and MUST NOT load the full bucket contents or the full record table into memory as unbounded structures; the retained state during a run is the candidate set and the counts.
- **FR-016**: The job MUST be idempotent: a re-run immediately after a successful run MUST remove nothing, log zero counts, and succeed. The job MUST also remain safe if two runs overlap: fresh preconditions (FR-009), treating an already-removed item as handled, and the object-before-record order (FR-010, FR-012) guarantee that an overlapping run cannot delete a live file or corrupt a category count. Single execution of each claimed run is inherited from the existing job executor and scheduler.
- **FR-017**: Files that are not candidates in any category MUST be untouched: ready records with their object present, pending records younger than the expiry window, and objects that have a record MUST NOT be deleted, modified, or reclassified by a run.

## Acceptance Criteria

- **AC-1**: The cleanup job is registered global, enabled by default, and scheduled daily at 06:00 UTC; one context-free run in a development deployment succeeds with no request, user, or workspace context. (covers FR-001, FR-002)
- **AC-2**: With mixed fixtures — one orphan object, one dangling ready record, one expired pending upload with its object present, one expired pending upload with its object absent, one live ready file, one young pending upload — one run removes exactly the orphan, the dangling record, and both expired pending uploads (object and record), and leaves the live ready file and the young pending upload fully intact. (covers FR-004, FR-005, FR-006, FR-010, FR-017)
- **AC-3**: The run-start cutoff is strict and uses the configured window by default (24 hours): a pending record created exactly at the cutoff is kept, a pending record older than the cutoff is removed, a non-default window value is honoured, and a window of 0 disables expired-pending removal while orphan and dangling removal still happen. (covers FR-003, FR-004, FR-011)
- **AC-4**: When the storage listing fails during candidate determination, or a determining database query fails, the run deletes no object and no record in any category and is recorded as failed. (covers FR-007, FR-013)
- **AC-5**: When inspecting one dangling candidate is refused, deleting one orphan object is refused, and deleting one expired pending upload's object transiently fails, those three items are kept intact, all other candidates are removed, the counts logged reflect exactly what was removed and skipped, and the run is recorded as failed. (covers FR-010, FR-011, FR-012, FR-013, FR-014)
- **AC-6**: Every run logs at INFO level the removed counts per category and the skipped counts, and no run log contains storage credentials or signed URLs. (covers FR-014)
- **AC-7**: A candidate whose precondition no longer holds at delete time is kept: an orphan object that gains a record between determination and deletion is not deleted, a dangling record whose object reappears is not deleted, and a pending record that completes between determination and deletion is not deleted. (covers FR-009)
- **AC-8**: Determination works across multiple storage listing pages: with a listing paginated into more than one page and more records than fit in one page, every candidate is still found and removed, without the comparison depending on loading everything at once. (covers FR-015)
- **AC-9**: A second run immediately after a successful run removes nothing, logs zero removed and zero skipped counts, and is recorded as successful; a run in which nothing is stale logs zeros and succeeds. (covers FR-016)

## Edge Cases

- Empty storage and/or empty file table: the run succeeds, removes nothing, and logs zero counts.
- Storage unconfigured or unreachable at run start: determination fails, the run is recorded as failed, and nothing is deleted.
- A pending record whose workspace no longer exists but which is past the window: it is expired by the global sweep like any other expired pending upload.
- A ready record whose object was deleted outside the system (for example by hand in the bucket): it is dangling and its record is removed on the next run.
- Clock movement during a run: the single per-run cutoff (FR-004) keeps the expiry boundary consistent for the whole run; a clock jump cannot make the window shrink mid-run.
- A long run that exceeds the standard job timeout during the deletion phase: deletions already completed stay completed, the run is recorded as failed, and the next run finishes the remainder idempotently; a timeout during determination deletes nothing.
- Objects not visible through the configured adapter (for example outside its configured key prefix) are never listed and never touched.
- Incomplete multipart-origin leftovers that are not visible as stored objects are internal to the storage backend and are not this job's concern.

## Out of Scope

- Server-side bucket lifecycle rules or storage-provider expiry policies; this job is the only cleanup mechanism added.
- Aborting or cleaning incomplete multipart uploads inside the storage backend.
- Recording a per-item audit entry or event for each removal; the counts-only run log (FR-014) is the required record.
- Repairing dangling records by re-storing their objects, or completing abandoned pending uploads instead of removing them.
- Any change to the upload flow, the pending/ready record lifecycle, the storage adapter contract, or the stored-file schema.
- New HTTP endpoints, user notifications, or changes to how operators view or edit job definitions beyond registering this job.

## Clarifications

- Q: What expiry window applies to abandoned pending uploads, and how is it configured? -> A: 24 hours by default, settable through the environment variable `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS` and documented with its default as a deployment setting; 0 disables the expired-pending category. 24 hours because a normal pending record lives only within a single upload request (registered, stored, and completed in that request), so anything still pending after a day comes from an interrupted request; a day is far longer than any single upload can legitimately take, yet short enough that abandoned objects do not accumulate. (chosen by agent)
- Q: What is the default schedule, and how does its cadence relate to the expiry window? -> A: Daily at 06:00 UTC, following the existing daily global cleanup jobs (04:00 and 05:00 precedents) and staggered after them. Daily granularity means an abandoned upload is removed between 24 and 48 hours after creation, which is sufficient because no category is user-visible or latency-sensitive, and a daily bucket listing costs far less than an hourly one. (chosen by agent)
- Q: In what order do the three categories run, and what happens when determination or an individual item fails? -> A: Determination for all three categories completes before any deletion; any listing or database failure during determination aborts the run with zero deletions and a failed run. Deletion then runs expired pending, dangling, orphans, each item re-validated immediately before deleting (fresh no-record check for objects, definitive absence for dangling records, still-pending-and-still-expired for pending uploads). Per-item refused or transient failures skip only that item, keep the item, and fail the run; ambiguity is never treated as absence. (chosen by agent)
- Q: How does the sweep handle large buckets and tables without loading them into memory? -> A: Determination streams the adapter's paginated listing and the records page by page; the full bucket and the full table are never materialised. Retained state is only the candidate set plus the counts. (chosen by agent)
- Q: What does a run log, and what execution context and guarantees does it rely on? -> A: Counts only at INFO level: removed per category plus skipped counts, logged even on partially-failed runs, with no keys required at INFO and credentials or signed URLs never logged. The job runs global with no request, user, or workspace context on its own session; re-runs are idempotent, overlapping runs are safe via the fresh checks and idempotent deletion, and single execution per claimed run is inherited from the existing executor and scheduler. (chosen by agent)
