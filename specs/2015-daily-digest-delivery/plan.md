# Plan — #2015 route daily digest through notification delivery code

Spec: `specs/2015-daily-digest-delivery/spec.md` (Clarified, AC-1..AC-12, FR-001..FR-011).
Base: `e586bbb` on `auto/2015` (spec commit, based on `origin/dev` `8f2fdf8`, which includes
merged #2012/#2014).
Area: `area:api-events` (`.agents/areas/api-events.md` read; area context present, not missing).
Conventions touched/deviated: `CONV-EVT-01` (deviated by the direct call, decisions 1/8;
deviation recorded per decision 8, tasks T012/T013).
Revise round 2 (plan-check F1/F2): deviation-record tasks added. D-ID D-13 verified next-free
against `origin/dev` `7828fdb` at revise time (DECISIONS tail ends at D-12, header range
`D-07 to D-12`); the builder re-checks the next free D-ID on rebased dev at build time.

## Approach

### Decisions

1. **Delivery operation: `NotificationService.send_daily_digests(self) -> int`, session via the
   existing constructor (AC-1, AC-2, AC-7, FR-001, FR-002, FR-007).**
   `NotificationService.__init__(session, bus=None)` already exists
   (`services/notifications.py:98-100`) and stores `self._session`. The new method takes no
   parameters and returns the successful-send count for the job's completion log line. No
   frontend-URL parameter: the method reads `settings.frontend_url` itself via a lazy import,
   exactly as `_deliver_one` does (`services/notifications.py:370,392`) and as the current
   `_digest_unsub_url` does (`jobs/builtin.py:114,128`). The job constructs
   `NotificationService(session)` with no bus: the digest creates no row and fans out nothing,
   so a bus would be unused (`create` is the only bus user, `services/notifications.py:145-154`,
   and the digest never calls it). Direct invocation with the job session — no
   `notifications.requested` publish, per spec Clarifications Q1 (publishing was rejected: it
   would create a row per recipient, send a single-notification email, resolve per-type
   channels, and require a workspace the global digest does not have).
2. **The loop moves verbatim into the method (AC-2, AC-3, AC-4, AC-5, FR-003..FR-008).**
   Nothing is redesigned; the moved code is today's handler body with `session` replaced by
   `self._session`:
   - Selection: `NotificationPreference.user_id` where `type == DIGEST_TYPE` (`"*"`,
     `services/notifications.py:22`) and `digest_enabled IS True`, materialised with
     `.scalars().all()` before looping (today `jobs/builtin.py:157-168`; materialisation first
     preserves the "opted-in set read at run start" edge case across the per-recipient commits
     below). No `ORDER BY` is added — today has none.
   - Per user: `session.get(User, user_id)`; skip when missing, `not user.is_active`, or no
     email (`jobs/builtin.py:170-172`; `User` at `models/workspace.py:19,25,29`).
   - Items: unread (`acknowledged_at IS NULL`), `type.not_in(DIGEST_EXCLUDED_TYPES)`
     (`("conversation_message",)`, `services/notifications.py:23`), `created_at DESC`,
     `.limit(50)` (`jobs/builtin.py:173-188`). No items → `continue` (`:189-190`), **before**
     any unsubscribe lookup (FR-004).
   - Content: `items = [{"title": n.title, "body": n.body} ...]` (`:191`) passed to
     `digest_email(user.email, items=items, unsubscribe_url=unsub)` (`:193`;
     `email/templates.py:86-121` — subject `Your daily digest: N unread notification(s)`,
     title/body list, optional unsubscribe block; signature `items` required,
     `unsubscribe_url=""` default).
   - Send/count: `ok = await send_email(...)`; `sent += 1` only when `ok` (`:193-195`).
   - Unsubscribe URL: reuse the existing delivery method `token_for(user_id, DIGEST_TYPE)`
     (`services/notifications.py:629-643`) instead of copying `_digest_unsub_url`. Evidence of
     identity: `token_for` does the same sentinel select-or-create (`:631-640`), the same
     `ensure_token()` (`:641`, model at `models/core.py:55-58`), the same unconditional
     `await self._session.commit()` (`:642` vs `jobs/builtin.py:127`) — then
     `unsubscribe_url_for(token, "all", settings.frontend_url)` (`services/notifications.py:51-53`,
     the same call as `jobs/builtin.py:128`). The helper in `builtin.py` has exactly one caller
     (the handler, `:192`), so it is deleted with the handler rewrite. This keeps the
     commit-on-that-session behaviour (FR-007) at the same point: only for a recipient who
     passed the items check and is about to be attempted.
   - No `resolve_channel` call (per-type channels must not gate the digest, FR-003), and no
     `create`/`create_many` call — so no new notification row, no realtime fan-out, and no
     per-item immediate email can occur (AC-6, FR-006).
3. **Lazy imports inside the method, mirroring `_deliver_one` (AC-1, AC-8, AC-11).**
   `User`, `send_email`, `digest_email`, and `settings` are imported inside the method body,
   as `_deliver_one` imports `User` (`services/notifications.py:326`) and
   `send_email`/`notification_email`/`settings` inside the function (`:368-370`), and as the
   current handler imports them (`jobs/builtin.py:149-152`). Two consequences the plan relies
   on: (a) no module-load change in `services/notifications.py` (its top level imports only
   events/models/serializers, `:13-17`); (b) the test monkeypatch point stays
   `src.email.factory.send_email` — existing digest tests patch that attribute
   (`tests/test_notification_preferences.py:188,230`), **not** `src.jobs.builtin.send_email`
   (the handler's import is function-local, so patching the factory module is what works
   today, per the factory docstring "Single monkeypatch point for tests",
   `email/factory.py:44-49`). Existing tests therefore need no patch-target changes for the
   move itself.
4. **Job handler becomes a thin delegate; registration and logs unchanged (AC-1, AC-7,
   FR-002).** `notifications_daily_digest` (`jobs/builtin.py:148-197`) is rewritten to:
   emit the preserved start line `logger.info("digest starting (run %s)", ctx.run_id[:8])`
   (today `:154`, before the session opens), open `async with ctx.session()` as today
   (`JobContext.session()` at `jobs/registry.py:68-75` returns `SessionFactory()`), call
   `sent = await NotificationService(session).send_daily_digests()`, then emit the preserved
   completion lines `logger.info("digest completed — %d email(s) sent", sent)` and
   `print(f"digest completed — {sent} email(s) sent")` (today `:196-197`, em-dash included).
   Start/completion logs stay in the job, on the `src.jobs.builtin` logger: FR-002 assigns
   exactly those lines to the job, and the count is known from the return value. The service
   import is function-local, matching this file's existing pattern (`:113,152,417`).
   The `JobSpec` registration (`jobs/builtin.py:131-147`: key `notifications.daily_digest`,
   `scope="global"`, schedule `0 7 * * *`, `default_enabled=True`,
   `missed_policy="single"`, `timeout_seconds=300`) is not touched. `_digest_unsub_url`
   (`:111-128`, sole caller `:192`) is deleted, and `NotificationPreference` is removed from
   the top-level import (`:19`); `Notification` (`:243-245`, retention cleanup) and `select`
   stay.
5. **Failure split preserved by adding no try/except (AC-5, FR-008).** The moved loop has no
   per-user try/except today, and none is added. The isolation of a failed send comes solely
   from `send_email`'s contract: it catches every `Exception` from building/sending and
   returns `False` (`email/factory.py:44-55`, one `message` parameter, no unsubscribe
   headers — the unsubscribe link is template content), so `ok is False` → not counted, loop
   continues. Any exception raised elsewhere — selection, item query, `token_for`,
   `digest_email` construction (evaluated as the call argument, before `send_email` runs), or
   a raising send — propagates out of the method and aborts the run, exactly as today:
   already-sent digests stay sent (email is irreversible), the completion line is never
   emitted, and no rollback of sent mail is attempted. Rejected alternative:
   `_deliver_one`-style `try: sent = await send_email(...) except Exception: sent = False`
   (`services/notifications.py:385-398`). With the real factory that wrapper is dead code
   (the factory never raises except `CancelledError`, a `BaseException` the wrapper's
   `except Exception` would not catch anyway); its only effect would be to swallow
   programming errors in the send path as silent per-user skips, contradicting FR-008's
   "unexpected exception … MUST propagate". This interpretation — "send reports failure"
   means returns `False`; a raising send is an unexpected exception that aborts, as today —
   is flagged in Risks; plan-check round 1 adjudicated this reading confirmed (no finding).
6. **Placement: new method immediately after `_deliver_one`, before `list_for_user`
   (`services/notifications.py:409-411`).** All delivery entry points sit together
   (`deliver_requested` `:257`, `_deliver_one` `:314`), and the insertion is disjoint from
   the #2012 section bodies — neither `deliver_requested` nor `_deliver_one` is edited.
   `DIGEST_TYPE`/`DIGEST_EXCLUDED_TYPES` are already defined in this module (`:22-23`), and
   `Notification`/`NotificationPreference`/`select` are already imported (`:10,16`), so the
   method needs no new module-level imports. `token_for` is defined later in the class
   (`:629`); calling it at runtime is unaffected by definition order.
7. **Repo-wide guard: AST source scan in `test_notifications_requested.py`, following the
   #2012 precedent, with a testable helper and synthetic-offender self-tests (AC-1, AC-10,
   FR-009).** The #2012 guard lives at `tests/test_notifications_requested.py:913-987`:
   `test_guard_no_removed_helper_or_private_delivery_access` (`:916`) walks
   `SRC.rglob("*.py")` (`SRC` at `:30`) with `ast.parse(path.read_text())`, and
   `test_guard_member_handlers_do_not_create_resolve_or_send` (`:940`, extended by #2014 at
   `:957-987`) walks specific handler functions. The #2015 guard extends that style in the
   same file, after those tests:
   - A helper `_delivery_offenders(source: str, rel: str) -> list[str]` parses one source
     string and returns `f"{rel}:{lineno} …"` strings. It tracks the innermost enclosing
     function name while walking. The real-tree test runs it over every `SRC.rglob("*.py")`
     file and asserts no offenders; the synthetic tests feed hand-written source strings.
     (The #2012 precedent has no synthetic self-test; spec US-4/AC-10 require the guard to
     *fail* on a new offender, so detection is proven in-suite, not assumed.)
   - Flagged, for `NotificationPreference`: `ast.Name` id, `ast.Attribute` attr, and
     import bindings (`ImportFrom` alias name or `asname`). Flagged, for `send_email`:
     `ast.Call` to a `Name` id or `Attribute` attr `send_email` (covers both
     `from src.email.factory import send_email` and auth's `email_factory.send_email`,
     `api/routes/auth.py:27,76,241`), plus import bindings of `send_email` (catches an
     aliased import-then-call under a different local name).
   - Allowlist granularity — file-scoped only where the whole module *is* the implementation,
     function-scoped in mixed files:
     - `NotificationPreference`: file-allowed in `services/notifications.py` (delivery code,
       category (a)); file-skipped in `models/core.py` and `models/__init__.py` (the
       definition at `models/core.py:30` is a `ClassDef`, not a `Name` reference, and
       `models/__init__.py:8-12` is a pure re-export import — neither is a read).
     - `send_email`: file-allowed in `services/notifications.py` (category (a), including
       the new digest method and `_deliver_one:386`) and `email/factory.py` (category (b);
       the `def send_email` at `email/factory.py:44` is not a call, so it passes naturally —
       the explicit entry documents why).
     - `send_email` function-allowed only in (`workflows/__init__.py`,
       `on_invitation_created`) — the nested handler at `workflows/__init__.py:258-320`,
       call at `:292`, import at `:271` (category (c)) — and in (`api/routes/auth.py`,
       `_send_verification`) (`:71-80`, call `:76`) and (`api/routes/auth.py`,
       `forgot_password`) (`:223-254`, call `:241`) (category (d)). Function scope matters:
       `workflows/__init__.py` holds ~15 handlers and `auth.py` ~20 routes; a file-scoped
       allowance would let any future handler/route send mail unchecked.
   - Naturally unflagged, by exact-name matching: preference-management code going through
     `NotificationService` (`api/routes/notifications.py`, `api/routes/profiles.py` — verified
     by the inventory below: no `NotificationPreference` name, no `send_email` call) and the
     `NotificationPreferencesUpdate` request schemas (different name). Tests are not scanned
     (scan root is `SRC`, as in the precedent).
   - Post-migration inventory the guard must pass on (verified by AST scan of
     `apps/api/src` at `e586bbb`): `NotificationPreference` appears only in
     `services/notifications.py`, `jobs/builtin.py` (the offender being removed:
     import `:19`, `_digest_unsub_url :117-124`, selection `:160-162`), `models/core.py`
     (class def), `models/__init__.py` (re-export). `send_email` calls appear only in
     `services/notifications.py:386`, `jobs/builtin.py:193` (removed), `workflows/__init__.py:292`,
     `api/routes/auth.py:76,241`, plus the definition `email/factory.py:44`.
8. **Docs: the ARCHITECTURE exception plus the CONV-EVT-01 deviation record (AC-12, FR-011).**
   Three records, because `CONVENTIONS.md:8-10` makes that file prevail over
   `ARCHITECTURE.md` on rules, `:22-24` requires a DECISIONS entry naming the rule ID and
   reason for any rule-breaking change ("Without the entry the change is not mergeable";
   changing DECISIONS.md needs the maintainer, ADMISSION §5 item 1), and `:355-356` requires
   a DECISIONS entry to add a Known deviation:
   (a) `docs/ARCHITECTURE.md:145-154` ("Domain services notify users only through
   `notifications.requested` …"): append the digest exception — the scheduled daily digest
   job invokes `NotificationService.send_daily_digests` directly with the job session; it
   publishes no `notifications.requested` request and creates no notification row. The
   event-contract table row for `notifications.requested` (`docs/ARCHITECTURE.md:202`)
   describes that subject itself and stays accurate — no edit.
   (b) `docs/product/DECISIONS.md` entry D-13 (next free ID; inserted after D-12, before
   `## Open — not decided`), in the D-10/D-12 format (`**Accepted:** pending — accepted when
   the maintainer merges the PR that adds it`, Decision, Means citing the Known-deviations
   row): the direct invocation deviates from `CONV-EVT-01` (`CONVENTIONS.md:38-44`) because
   publishing per recipient would create a notification row, require a workspace and
   resolve per-type channels (spec Clarifications Q1), while the digest is a global, no-row
   aggregate owned by delivery code and invoked directly by the job; no row is created. The
   header status range (`DECISIONS.md:7`) is extended `D-07 to D-12` → `D-07 to D-13`.
   (c) A Known-deviations row under `CONV-EVT-01` in `CONVENTIONS.md` citing D-13 (tasks
   T012/T013; T011 stays as (a)). See Risks for the maintainer gate and PR-body requirement.

## Files confirmed

All confirmed with `ls`/`grep`/read or an AST inventory script at `e586bbb`:

- `apps/api/src/jobs/builtin.py` — top imports (`:14-19`, `NotificationPreference` at `:19`
  used only by digest code; `Notification` also at `:243-245`), `_digest_unsub_url`
  (`:111-128`: sentinel select-or-create, `ensure_token()`, commit `:127`,
  `unsubscribe_url_for(token, "all", settings.frontend_url)` `:128`), `JobSpec` (`:131-147`),
  handler `notifications_daily_digest` (`:148-197`: lazy imports `:149-152`, start log `:154`,
  selection `:157-168`, user skip `:170-172`, items `:173-188`, empty skip `:189-190`, items
  dict `:191`, unsub `:192`, send/count `:193-195`, completion log+print `:196-197`).
  Sole callers of `_digest_unsub_url`: `:192` only. No other file references
  `notifications_daily_digest` except the two digest tests.
- `apps/api/src/services/notifications.py` (742 lines) — imports (`:10,16`), `DIGEST_TYPE` /
  `DIGEST_EXCLUDED_TYPES` (`:22-23`), `unsubscribe_url_for` (`:51-53`),
  `NotificationService.__init__` (`:98-100`), `deliver_requested` (`:257-312`),
  `_deliver_one` (`:314-409`: `resolve_channel` `:328`, `off` return `:329-330`, `create`
  `:356-365`, lazy email imports `:368-370`, send with try/except `:385-399`),
  `resolve_channel` (`:565-573`, not used by the digest), `token_for` (`:629-643`, the
  `_digest_unsub_url` equivalent), `set_digest`/`digest_enabled` (`:604-627`).
  Insertion point after `_deliver_one` (`:409`), before `list_for_user` (`:411`).
- `apps/api/src/email/factory.py` — `send_email(message) -> bool` (`:44-55`): builds sender,
  returns `False` on any `Exception` (logged, `:52-54`), `True` on success; never raises
  `Exception`. One parameter; no unsubscribe-header parameter.
- `apps/api/src/email/templates.py` — `digest_email(to, *, items, unsubscribe_url="")`
  (`:86-121`): subject/text/html built from item dicts' `title`/`body`, unsubscribe block only
  when a URL is given. Unchanged.
- `apps/api/src/jobs/registry.py` — `JobContext` (`:56-75`, `session()` at `:68-75` returns
  `SessionFactory()`), `JobSpec` (`:82-93`). `job_registry.get(key)` precedent for asserting a
  spec: `tests/test_observability.py:305`, `tests/test_storage_cleanup_job.py:641`.
- `apps/api/src/models/core.py` — `NotificationPreference` class (`:30-58`, `ensure_token`
  `:55-58`, `digest_enabled` column `:52`); `Notification` (`:61+`, `created_at` from
  `TimestampMixin` server default `db/base.py:59-62` — tests set it explicitly for ordering).
  `apps/api/src/models/__init__.py` re-export (`:8-12`). `User`
  (`models/workspace.py:19,25,29`).
- Allowlisted senders: `workflows/__init__.py` `on_invitation_created` (`:258-320`, nested in
  `build_workflows` `:91-578`; import `:271`, call `:292`); `api/routes/auth.py`
  `_send_verification` (`:71-80`, `email_factory.send_email` `:76`) and `forgot_password`
  (`:223-254`, call `:241`), module imported as `email_factory` (`:27`).
- Guard precedents: `tests/test_notifications_requested.py:913-987`
  (`test_guard_no_removed_helper_or_private_delivery_access` `:916` — `SRC.rglob` AST walk,
  file exclusion by resolved path `:929`, `self` exception `:932`;
  `test_guard_member_handlers_do_not_create_resolve_or_send` `:940` — function-scoped walks,
  #2014 `on_conversation_message` section `:957-987`). `SRC` defined `:30`.
- Tests: `tests/test_notification_preferences.py` — digest tests
  `test_digest_skipped_when_disabled` (`:174-212`) and
  `test_digest_sends_unread_summary_when_enabled` (`:215-288`), both calling the handler
  directly with a `JobContext` (`:207-211,280-284`) and patching
  `factory.send_email` (`:188,230`); the enabled test asserts one message, recipient,
  title/body presence, `conversation_message` absence (`:285-288`) but not the unsubscribe URL
  or log lines. `caplog` with `logger="src.jobs.builtin"` precedent:
  `tests/test_api_key_expiry.py:362,375,387`. No-email precedent: `user.email = ""` commits
  (`tests/test_notification_preferences.py:470`, `test_notifications_requested.py:322,452,490`).
  No scheduler-driven digest test exists; the direct-handler pattern is the established one
  for this job (contrast `run_job_via_scheduler`, `tests/conftest.py:300`, used by storage /
  api-key jobs).
- `docs/ARCHITECTURE.md:145-154` (the "only through `notifications.requested`" paragraph);
  `docs/architecture/CONVENTIONS.md:38-44` (`CONV-EVT-01`), no digest mention anywhere in
  `CONVENTIONS.md`. `.agents/areas/api-events.md` covers `jobs/**`, `services/notifications.py`,
  `email/**`, `workflows/**`.
- Deviation-record targets (verified on `origin/dev` `7828fdb` at revise time):
  `docs/product/DECISIONS.md` D-10 (`:160-172`) and D-12 (`:193-206`) precedent entries
  (Accepted pending / Decision / Means, Means citing the Known-deviations row); header
  status range `:7` reads `D-07 to D-12` (tail is D-12; `## Open — not decided` at `:210`);
  `docs/architecture/CONVENTIONS.md` Known deviations table `:353-368` (row format
  `| Rule | Deviation |`; CONV-EVT-02 row `:360` is the EVT-area precedent; no CONV-EVT-01
  row today); deviation requirement `:22-24`; new-deviation requirement `:355-356`.

## Data and contract changes

None. No schema or migration (models untouched; the sentinel-row get-or-create via
`token_for` is existing behaviour on the existing table). No API change. Job contract
unchanged: same key `notifications.daily_digest`, cron `0 7 * * *`, global scope,
default-enabled, missed policy, timeout (`jobs/builtin.py:131-147` not edited). No new
notification row, event, or audit for the digest (AC-6). No new dependency, settings change,
or env var (`settings.frontend_url` is read exactly as today). Persisted-data effect of a run
is identical to today: possibly a created `unsubscribe_token` on the sentinel preference row
for attempted recipients, committed on the job session.

## Test plan

Tests are written first (Phase 1) and fail against the current code where they assert the
migration (guard real-tree test fails on `jobs/builtin.py` today; behaviour tests pass before
and after except the abort/no-token/log assertions added for the moved code path — all run
through the job handler, per FR-010). All digest tests extend
`tests/test_notification_preferences.py` at the existing digest section (`:174-288`), keep the
direct-handler `JobContext` pattern, and keep patching `src.email.factory.send_email`.

- **AC-2/AC-8 (content + unsubscribe), AC-3 (exclusion):** strengthen
  `test_digest_sends_unread_summary_when_enabled`: assert the message text carries
  `Unsubscribe:` with `token=<token>&type=all` (cross-checked against the sentinel row's
  token after the run), and that following that link (`GET /api/v1/notifications/unsubscribe`
  with the extracted token, `type=all`) leaves `digest_enabled` false via `_prefs` — the
  "working unsubscribe link" assertion. Existing assertions (one message, recipient,
  both titles present, `chat` absent) stay.
- **AC-3 (limit/order, no token lookup):** new test — opted-in user with 55 unread included
  items with explicit increasing `created_at` and one `body=None` item: the single email lists
  exactly the newest 50 titles in descending order (oldest five absent), the `body=None` item
  appears by title. New test — opted-in user whose unread items are all excluded types (or
  none): no message, and the sentinel preference row's `unsubscribe_token` is still `None`
  after the run (no lookup/creation occurred, FR-004).
- **AC-4 (skips):** matrix through the job — digest-disabled receives none (existing
  `test_digest_skipped_when_disabled`); sentinel row for a missing user id (created via
  `set_digest` for a random uuid, no `User` row) receives none; `is_active=False` user
  receives none; `email=""` user receives none; opted-in user with per-type channel `off`
  (`upsert_channels(..., {"member_joined": "off"})` + `set_digest(True)`) still receives the
  digest listing that type's item (per-type channels do not gate, FR-003).
- **AC-5/AC-9 (failed send):** fake `send_email` returning `False` for one recipient and
  `True` for another (keyed by `msg.to`, order-independent): both attempted, exactly one
  message recorded as sent to the succeeding recipient, caplog on `src.jobs.builtin` shows
  `digest completed — 1 email(s) sent` and no completion line counting the failure.
- **AC-5 (unexpected abort):** fake `send_email` raising `RuntimeError` for a named target
  recipient: `pytest.raises(RuntimeError)` around the handler call; attempt-list invariants
  (order-independent): the target is the last attempt, every earlier attempt succeeded and is
  in the sent list, no recipient after the target was attempted, `digest starting` is in
  caplog and `digest completed` is not. (Injection via the fake send pins today's no-swallow
  behaviour; with the real factory this path is unreachable because it returns `False`.)
- **AC-6/AC-9 (no new row, one message):** in the enabled/failed-send tests, count
  `Notification` rows for the recipient before/after the run — unchanged — and assert exactly
  one captured message per eligible recipient (no per-item immediate emails).
- **AC-7 (registration + logs):** assert `job_registry.get("notifications.daily_digest")`
  has the unchanged key/schedule `0 7 * * *`/`global`/`default_enabled`/`missed_policy`/
  `timeout_seconds=300`; caplog asserts exact start line `digest starting (run rrrrrrrr)`
  (run_id `"r"*32`) and completion line with the returned count, including the zero case
  (`0 email(s) sent` when nobody is opted in, extending the disabled test).
- **AC-10/AC-1 (guard), in `tests/test_notifications_requested.py`:** real-tree scan test
  passes on the migrated source; synthetic tests — (a) `NotificationPreference` name
  reference in an unlisted module → offender naming that rel path and line; (b) `send_email`
  call in an unlisted function → offender; (c) `email_factory.send_email` attribute call
  outside `_send_verification`/`forgot_password` → offender; (d) `send_email` call inside a
  synthetic `on_invitation_created` in `workflows/__init__.py` source → no offender; (e) aliased
  import binding in an unlisted module/function — `from src.email.factory import send_email as
  mail` (and the aliased `NotificationPreference` import form) → offender naming that rel path
  and line (pins the import-binding detector branch claimed in decision 7).
- **AC-11 (regression):** existing digest/preference suites pass unchanged in patch targets;
  run `test_notification_preferences.py`, `test_notifications_requested.py`,
  `test_conversation_message_durable.py`, `test_conversation_message_live.py` (the #2014
  no-immediate-email rule) as the targeted set.
- **Smoke (smallest real run):** `cd apps/api && uv run python -c "import src.jobs.builtin,
  src.services.notifications"` — proves both touched modules import and the job registration
  decorator still runs.

## Risks

- **Failure-split interpretation (confirmed by plan-check round 1, no finding).** FR-008/AC-5
  say a failed send (reports failure) is isolated and an unexpected exception *outside the
  send* aborts. The plan reads "reports failure" as `send_email` returning `False` (its only
  failure mode, `email/factory.py:50-55`) and adds no try/except, so a *raising* send also
  aborts — today's behaviour. If the intended reading is `_deliver_one`-style isolation of a
  raising send (`services/notifications.py:385-398`), the change is one try/except in the new
  method and the abort test's injection point moves to `token_for`. Production behaviour is
  identical either way (real factory never raises); only fake/test behaviour differs.
- **CONV-EVT-01 deviation, recorded and maintainer-gated.**
  `docs/architecture/CONVENTIONS.md:38-44` requires side effects to be requested by publishing
  an event; the job instead calls `NotificationService.send_daily_digests` directly (spec
  Clarifications Q1, decision 1). The
  deviation record is tasked, not left to the spec decision alone: DECISIONS entry D-13 (T012,
  D-10/D-12 format, header range extended) plus a Known-deviations row under `CONV-EVT-01`
  (T013), keeping the `docs/ARCHITECTURE.md` exception (T011, FR-011). Per
  `CONVENTIONS.md:22-24` the change is not mergeable without the entry, and changing
  `DECISIONS.md` needs the maintainer (ADMISSION §5 item 1): the PR body Conventions section
  must name the `CONV-EVT-01` deviation and D-13, and merge of that part is maintainer-gated.
  D-13 is the next free ID verified at revise time against `origin/dev` `7828fdb` (tail D-12);
  the builder re-checks on rebased dev.
- **Token-commit point.** `token_for` commits unconditionally (`services/notifications.py:642`),
  as `_digest_unsub_url` did (`jobs/builtin.py:127`). Mid-loop commits expire ORM objects;
  the moved code is safe because user ids and per-user item lists are materialised lists
  before each commit — preserved by moving the loop without restructuring it. Do not
  "stream" the selection query.
- **Guard evasion residuals (same class as precedents).** Exact-name AST matching does not
  catch `getattr(factory, "send_" + "email")` or a bound alias assigned from an allowed
  import in an allowed file. Import-binding flagging covers the realistic alias path
  (import under another name in an offender file). This matches the #2012 guard's limits.
- **Selection order is unspecified** (no `ORDER BY` today or after). Tests must not assume
  recipient order: key fakes by recipient address and assert attempt-list invariants, as in
  the abort/failed-send tests above.

## Rollback

Revert the implementation commit (code, guard tests, docs together). No migration, schema,
config, or data backfill exists to undo; job registration is unchanged, so the reverted
direct-send handler resumes on the same schedule. Sentinel `unsubscribe_token` values created
by digest runs are ordinary preference-row data written by today's code path too — reverting
keeps them harmlessly. There is no queued digest state to drain (cron-invoked, no durable
per-digest queue). Revert between runs; a run in flight at revert time finishes on the old
code in that process.
