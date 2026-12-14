# Tasks — #2013 notification type registry + types listing

## Phase 1 — Setup and tests (red)

- [ ] T001 [AC-1] apps/api/tests/test_notification_preferences.py — registry unit tests: same key+label no-op (returns key, no duplicate, position unchanged); conflicting label raises ValueError "already registered", original label/order unchanged
- [ ] T002 [AC-2] apps/api/tests/test_notification_preferences.py — startup registry equals exactly the five FR-006 (key,label) pairs in order; "*" absent from NOTIFICATION_TYPES
- [ ] T003 [AC-3,AC-8] apps/api/tests/test_notification_preferences.py — own-route pins: unknown type 422 code notification_preference_invalid detail "unknown type '…'"; "*" as channel type 422; invalid channel 422 (existing :44-49 kept); registered type round-trip (existing :30-43 kept)
- [ ] T004 [AC-4] apps/api/tests/test_notification_preferences.py — GET /types session 200 bare array of {key,label}-only entries in AC-2 order without workspace header; no-auth 401 credentials_missing; ?limit=1 still returns all five
- [ ] T005 [AC-4] apps/api/tests/test_notification_preferences.py — API-key matrix (POST /api/v1/api-keys precedent test_profile_update.py:515-523): notification:read key + matching X-Workspace-ID 200; key without header 400 workspace_header_required; member:read key 403 permission_missing; foreign workspace header 403 api_key_wrong_workspace
- [ ] T006 [AC-6] apps/api/tests/test_notification_preferences.py — snapshot/restore fixture (dict copy, clear+update on teardown) + live-registration test: unique throwaway key appears last in GET /types, PUT /preferences accepts it (200, _prefs shows channel), conflicting label raises; unique zz_throwaway_2013 keys per test
- [ ] T007 [AC-7] apps/api/tests/test_notification_preferences.py — subprocess fresh-interpreter test: top-level register_notification_type("zz_future_service_2013", …) then printed key order is five current + new key last, exit 0
- [ ] T008 [AC-3,AC-6] apps/api/tests/test_profile_update.py — twin-route test: throwaway type registered under restore fixture is writable via PUT /users/{id}/notification-preferences (200, visible in target own GET /preferences); existing unknown channel/type 422 tests (:315,:330) keep passing
- [ ] T009 [AC-5] apps/api/tests/test_notifications_requested.py — delivery ungated: _deliver(_payload(type="zz_unregistered_2013", ghost uuid)) creates one row (_count with type), upsert_channels same type raises ValueError unknown type

## Phase 2 — Implementation

- [ ] T010 [AC-1,AC-2] apps/api/src/services/notifications.py — replace KNOWN_TYPES (:26-34) with NOTIFICATION_TYPES dict + register_notification_type(key,label) mirroring register_permission semantics (same-label no-op returning key, conflict ValueError "notification type {key} already registered", insertion order) + five import-time registration calls with FR-006 labels in order; DIGEST_EXCLUDED_TYPES/DIGEST_TYPE unchanged, delivery section untouched
- [ ] T011 [AC-3] apps/api/src/services/notifications.py — upsert_channels :569 consults live NOTIFICATION_TYPES; error messages/bodies unchanged (unknown type before invalid channel); no snapshot
- [ ] T012 [AC-4] apps/api/src/api/routes/notifications.py — import NOTIFICATION_TYPES; add GET /types after get_preferences (:114) with get_current_user + resolve_auth_principal + require_key_permission(NOTIFICATION_READ), no workspace/db deps, bare [{key,label}] built at call time; update KNOWN_TYPES comment :130
- [ ] T013 [AC-3] apps/api/src/api/routes/profiles.py — comment only at :206 (KNOWN_TYPES → registry); behaviour unchanged

## Phase 3 — Polish (gate + smoke)

- [ ] T014 [polish] targeted gate — cd apps/api && uv run pytest tests/test_notification_preferences.py tests/test_notifications_requested.py tests/test_profile_update.py tests/test_roles.py -q -p no:cacheprovider (full-app ASGI smoke via conftest LifespanManager; AC-7 subprocess import smoke)
- [ ] T015 [polish] full gate — make api-lint (Makefile:198-199 / ci.yml:30) and make api-test (Makefile:195-196 / ci.yml:90) and make db-check (Makefile:145; no migration expected); git diff review: no KNOWN_TYPES references remain (grep), no delivery-section hunks, no snapshot, no deps/permissions.py changes
