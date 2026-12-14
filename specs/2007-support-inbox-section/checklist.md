# Checklist — #2007 Support section in Inbox

- [x] CHK001 Is every AC in spec.md (AC-1..AC-17) measurable as written? Yes — each names an observable surface (tab/URL, list membership, thread action, request spy, empty-state text) exercised by a named test in plan.md.
- [x] CHK002 Does every FR have a task? Yes — FRs map to ACs in spec.md, and every AC-1..AC-17 appears as the bracketed trace on ≥1 task in tasks.md (AC-17 on T005/T022, AC-14 on T019/T031 surface).
- [x] CHK003 Is every task traced to an AC or a polish purpose? Yes — T001–T035 carry [AC-n]; T036–T037 are marked [Polish].
- [x] CHK004 Are all named files/functions/lines confirmed with ls/grep/read? Yes — see "Files confirmed" table in plan.md (InboxPage gates, ComposeDialog schema/props/fetch, AppLayout L105, types, i18n catalog, mockApi windowing, support-users endpoint).
- [x] CHK005 Is the no-API-change claim verified? Yes — support-users endpoint (`members.py:104-129`), participant ids in the list serializer (`services/conversations.py:310-376`), creation exception, and unread-count source were read; plan.md Data section states None.
- [x] CHK006 Is the pagination bound stated with no fixed cap and a worst-case request count? Yes — server-reported total is the only bound (D1/D2); worst case `ceil(total/20)` sequential requests stated in Risks for both fill (AC-9) and deep-link scan (AC-15).
- [x] CHK007 Is designated-fetch failure semantics decided? Yes — D5/FR-019: any failure settles to an empty designated set, no error shown, all conversations ordinary in Messages, until a later load succeeds.
- [x] CHK008 Does the deep-link design preserve manual tab behaviour? Yes — D4 pending-id cleared on manual tab/row clicks; classification override applies only to pending named selections and compose-created conversations.
- [x] CHK009 Are new UI texts covered by en catalog keys with generated pseudo-locale? Yes — 7 `common.inbox.support_*` keys listed in D7/T005; `en-XA` is generated in `i18n/index.ts` so no manual pseudo edits or parity test exist to update.
- [x] CHK010 Does compose restriction cover source, single recipient, and no-member fetch? Yes — D6/T032/T033: support-users only, members query disabled in support mode, single-select + schema max(1), payload unchanged.
- [x] CHK011 Is the sidebar unread total proven unaffected? Yes — separate `conversations/unread-count` query (AppLayout L125-133) over a server count that ignores classification; regression asserted in T012.
- [x] CHK012 Is rollback free of data migration? Yes — revert-only; `?tab=support` falls back to Messages via existing validation; no persisted references to the new keys.
- [x] CHK013 Does the test plan include the repo smoke run and gate commands with sources? Yes — targeted Playwright spec as smoke; `npm run build` / `npm test` / `npm run test:e2e` from apps/web/package.json, CI web matrix (.github/workflows/ci.yml), Makefile web-test-e2e.
