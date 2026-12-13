# Feature Specification: Adopter events on NATS: own durable subjects and more than one handler per subject

**Issue**: #1964  **Status**: Clarified  **Areas**: area:api-events

## User Scenarios and Testing

### User Story 1 - Publish and consume an adopter subject on NATS (Priority: P1)
An adopter adds a project workflow on a subject that is not in a template namespace (for example `demo.ping`). With `EVENT_BUS_DRIVER=nats` the event is stored durably and delivered to the project handler, the same as with the in-process driver. Today the publish or subscription has no stream, so the failure first appears in production.
**Independent test**: Start the NATS bus with a project handler on `demo.ping`, publish `demo.ping`, and assert the handler receives the payload (`make api-test-nats`).
**Acceptance scenarios**:
1. Given the NATS driver and a durable handler registered on a subject outside the template namespaces, When an event is published on that subject, Then the handler receives it once.
2. Given the NATS driver and a durable subject with no stream, When the app starts or a publish is attempted, Then the failure is reported loudly and names the subject. It is never silent.

### User Story 2 - React to a template event from project code (Priority: P1)
An adopter registers a project handler on a template subject (for example `workspaces.created`) next to the template handler, without editing template-owned workflow code. Both run once per event on both drivers.
**Independent test**: Register a template handler and a project handler on `workspaces.created`, create a workspace, and assert each handler ran exactly once on the in-process driver and on NATS.
**Acceptance scenarios**:
1. Given two handlers on one subject, When one event is published, Then each handler runs once.
2. Given two handlers on one subject, When the second handler raises, Then the first handler is not run again.
3. Given two handlers on one subject, When both register under the same identity, Then registration fails loudly.

### User Story 3 - Upgrade a deployed NATS stream with a documented step (Priority: P1)
An operator upgrades a deployment whose NATS stream was created by a released template version (`SAAS_TEMPLATE`, v0.1.0 and v0.2.0). The one manual NATS step is the drain-and-delete already required by the rename; the upgrading guide describes it for the new stream and retention, with its recovery and rollback, and the release note names it.
**Independent test**: Follow the upgrading guide step on a stream created the way the released version did, start the new build, and assert the stream is created with the new retention and events are delivered.
**Acceptance scenarios**:
1. Given the released stream has been drained and deleted as documented, When the new build starts, Then it creates the new stream and delivers events.
2. Given a stream with the same name but work-queue retention, When the new build starts, Then it fails loudly with a message that names the stream and the recovery step.
3. Given the new stream already exists, When the build starts again, Then nothing changes.

## Requirements
- **FR-001**: The NATS driver MUST provide durable storage and delivery for a durable subject outside the template namespaces whenever a durable handler is registered on it, without any extra declaration by the adopter.
- **FR-002**: The system MUST allow several durable handlers on the same subject, on both drivers. Each handler MUST have a distinct, stable identity.
- **FR-003**: On the NATS driver each handler MUST have its own durable consumer: it acks independently and is redelivered independently. Replicas MUST share the consumer of a given handler, so one event is processed by one replica per handler.
- **FR-004**: On the in-process driver a failing handler MUST NOT stop or re-run another handler on the same subject.
- **FR-005**: The system MUST reject loudly a second registration with the same subject and the same handler identity.
- **FR-006**: The stream retention MUST allow independent consumers per subject. Events MUST be kept for a bounded age and MUST NOT be discarded by a count limit, so an event published while no consumer exists, or one a slow or failing consumer has not acked, is not dropped before that age.
- **FR-007**: A newly created consumer for a handler added after the stream exists MUST start from new events only. It MUST NOT replay stored history.
- **FR-008**: The upgrade from a released stream MUST be a documented step in the upgrading guide and the release note, with its recovery and rollback. Starting the new build against a stream that has work-queue retention MUST fail loudly, naming the stream and the step. The stream a consumer binds to MUST be reconciled on every start: its subject list MUST stay a minimal set without overlaps, and a rejected reconcile MUST fail with an error that names the subjects and the recovery.
- **FR-009**: A durable subscription on a subject that has no stream and cannot get one MUST fail with an error naming the subject.
- **FR-010**: The rule that every durable subject has exactly one workflow (CONV-EVT-03) MUST be replaced by a rule that every durable subject has at least one workflow and each handler has a distinct identity, with its check updated.
- **FR-011**: The architecture document section on events, the event conventions, the event subject contract text and the upgrading guide (including its stable-surface list and the release note) MUST describe the new behaviour and the upgrade.

## Acceptance Criteria
- **AC-1**: With the NATS driver, a durable event on a project subject (`demo.ping`) is delivered to its project handler; the test runs against real NATS through `make api-test-nats`. (covers FR-001)
- **AC-2**: With a template handler and a project handler both registered on `workspaces.created`, creating a workspace runs each exactly once on the in-process driver and on NATS. (covers FR-002, FR-003)
- **AC-3**: On NATS, when the project handler fails, it is redelivered and the template handler is not run again; on the in-process driver the failure does not affect the other handler. (covers FR-003, FR-004)
- **AC-4**: Registering the same handler identity twice on one subject raises at registration; registering two different identities on one subject succeeds. (covers FR-002, FR-005)
- **AC-5**: Starting the build against an existing stream with work-queue retention fails with an error that names the stream and the documented step; starting against a fresh server creates a limits-retention stream with an age bound and no count bound; a second start changes nothing; a project subject covered by a later wildcard is reconciled without error. Tests against real NATS cover each case. (covers FR-006, FR-008)
- **AC-6**: An event published after a fresh stream is created and before its consumers exist is delivered to them; a consumer created later on an existing stream, for a new handler, does not receive events published before its creation. (covers FR-006, FR-007)
- **AC-7**: A durable subscription on a subject the stream cannot cover raises an error that names the subject. (covers FR-009)
- **AC-8**: The wiring test asserts that a subject can carry several handlers, and CONV-EVT-03 states the new rule with a passing check. (covers FR-010)
- **AC-9**: The architecture document section 6, the event conventions, the subject contract text, and the upgrading guide describe the new behaviour; the upgrading guide section 6 stream row is correct for the new stream, retention and age bound (drain, delete, recovery, rollback), and the PR carries a release-note line. (covers FR-008, FR-011)

## Edge Cases
- Several replicas of the same handler share one consumer; adding a second handler does not cause double delivery to the first.
- A deployment that skipped the documented step fails loudly at start; it never loses events silently.
- A handler that fails for longer than the age bound loses its events when they expire; the guide states the bound.
- A handler is registered without a usable name (a lambda or a partial): registration fails and asks for an explicit name.
- A later wildcard covers a stored exact subject: the subject list is reduced to a non-overlapping set; stored messages stay.
- A handler registered on a transient (fan-out) subject keeps the existing rule: durable subscriptions on transient subjects are rejected; fan-out handlers may also be several.
- A handler subject that overlaps a template namespace is covered by it and does not create a second binding.
- Subscriptions registered before the bus connects are still buffered; their subjects are known when the stream is configured.
- A handler that fails every delivery stops after the existing maximum delivery count; other handlers on the subject are unaffected.
- Unconsumed stored events are bounded by age, so a subject with no handler cannot keep events past that age.

## Out of Scope
- Event schema registry or versioning.
- Changing the existing template handlers, including the webhook fan-out chained inside them.
- Exactly-once processing: handlers remain at-least-once and must tolerate redelivery (CONV-EVT-07).
- Replaying history to a newly added handler.
- Persistent storage settings of the NATS server itself.
- Automatic conversion of a deployed stream: the released stream is drained and deleted by hand (UPGRADING section 6).

## Clarifications
- Q: Retention policy: limits or interest? -> A: Limits with a bounded age. Interest retention drops an event published while no consumer exists, including during startup and rolling deploys, which is a silent loss (docs/product/VISION.md P2, update guarantee 1). (chosen by agent)
- Q: Is the stream conversion automatic or a documented manual step? -> A: A documented manual step. The released stream is `SAAS_TEMPLATE` (v0.1.0, v0.2.0); `SPROUTKIT` was never released, and docs/UPGRADING.md section 6 already requires draining and deleting the old stream by hand before the next release. The step is folded into that row, which the issue AC allows ("or the step is in docs/UPGRADING.md and the release note"). A start against a work-queue stream fails loudly (VISION update guarantees 1 and 2). (decided by the lead from the issue ACs and UPGRADING section 6)
- Q: Which retention bound? -> A: Age only, no count bound. Under limits retention a count bound also discards acked and unacked messages once reached, which is a silent drop (VISION P2). (chosen by agent)
- Q: How does an adopter declare project subjects: settings prefixes or derived from registered handlers? -> A: Derived from the registered durable handlers; no second declaration. The in-process driver needs none, so the same code behaves the same on both drivers; a missing declaration cannot cause a production-only failure (issue user story; docs/product/VISION.md P3 and docs/product/DECISIONS.md D-02). (chosen by agent)
- Q: Does a handler added later replay stored events? -> A: No, it starts from new events. Replaying up to the retention window would re-send emails and notifications on a deploy (docs/product/VISION.md P2). (chosen by agent)
- Q: Is this one PR or does it need splitting? -> A: One PR. One area (api-events), one purpose (the NATS bus and registry stay consistent), and the retention change cannot ship without the multi-handler change that needs it (issue triage: `size:m`, `risk:high`). (chosen by agent)
