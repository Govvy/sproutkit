# Tasks: #1957 web i18n setup

Spec: `specs/1957-web-i18n-setup/spec.md`.

## Phase 1 — Tests first

- [x] T001 [AC-2, AC-4] apps/web/e2e/i18n.spec.ts — locale order, `lang`/`dir`, switch without reload; confirmed failing on `origin/dev`.
- [x] T002 [AC-2] apps/web/src/i18n/resolve.test.ts, pseudo.test.ts — unit tests.

## Phase 2 — Implementation

- [x] T003 [AC-1] apps/web/package.json — add `i18next`, `react-i18next`.
- [x] T004 [AC-1, AC-3, AC-4] apps/web/src/i18n/index.ts — catalogs, pseudo-locale, init, missing-key handler, document attributes.
- [x] T005 [AC-2] apps/web/src/i18n/resolve.ts, LocaleSync.tsx — resolution and live switching.
- [x] T006 [AC-1] apps/web/src/main.tsx, App.tsx, types.ts — wiring and `Workspace.default_locale`.
- [x] T007 [AC-1] apps/web/src/pages/NotFoundPage.tsx, locales/en/common.json — working example.
- [x] T008 [AC-3] apps/web/e2e/fixtures.ts — missing-key fixture; proved with a deliberate missing key.
- [x] T011 [AC-2] apps/web/src/contexts/WorkspaceContext.tsx — `default_locale` in the selected-workspace change check; LocaleSync resets to the browser language on sign-out.

## Phase 3 — Polish

- [x] T009 [polish] docs/architecture/CONVENTIONS.md — CONV-FE-08.
- [x] T010 [polish] `npm run build`, `npm test`, `npm run test:e2e`; `git status --short` holds only intended files.
