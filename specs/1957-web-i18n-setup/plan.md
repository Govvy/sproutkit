# Plan: Web i18n setup with pseudo-locale

Source: `specs/1957-web-i18n-setup/spec.md`.

## Approach

1. **Dependencies.** `i18next` and `react-i18next` (approved by the maintainer 2026-12-03, D-09). No other package.
2. **`src/i18n/index.ts`.** Collects `locales/*/*.json` with `import.meta.glob({ eager: true })`, nests each file under its domain, adds the generated `en-XA` resources, and initialises i18next with `fallbackLng: "en"`, `supportedLngs` from the folders, `escapeValue: false` (React escapes), and `saveMissing` + `missingKeyHandler` in development only. A `languageChanged` listener sets `<html lang>` and `dir` (`i18n.dir()`). The initial language comes from the browser so the first paint is right before identity loads.
3. **`src/i18n/resolve.ts`.** Pure `resolveLocale()` for the order in FR-004; unit-tested with `node --test` (CONV-FE-07).
4. **`src/i18n/pseudo.ts`.** Pure `pseudoLocalize()` / `pseudoCatalog()`; unit-tested.
5. **`src/i18n/LocaleSync.tsx`.** Renders nothing; mounted inside `AppLayout` (an identity observer in `WorkspaceProvider` wedges the identity query, per `WorkspaceContext.tsx`), reads identity (shared `IDENTITY_QUERY_OPTIONS`) and the active workspace, resolves, and calls `changeLanguage` when the result differs.
6. **Wiring.** `main.tsx` imports `./i18n` before `App`; `App.tsx` mounts `<LocaleSync />` inside `AppLayout`; `types.ts` gains `Workspace.default_locale`.
7. **Example.** `NotFoundPage` moves to `common.not_found.*` so the setup is exercised by real UI.
8. **Test enforcement.** `e2e/fixtures.ts` gains an auto fixture that fails a test on any `[i18n] missing key` console error.
9. **Docs.** CONV-FE-08 in `docs/architecture/CONVENTIONS.md`.

Conventions touched: CONV-FE-07 (pure modules with `.ts` relative imports and `node --test`; `Workspace` type in `types.ts`), CONV-FE-08 (new). `types.ts` is high-impact (12 importers): the change adds one optional field, so no importer changes. No API, data or config change.

## Files to change

- `apps/web/package.json`, `apps/web/package-lock.json` — two dependencies.
- `apps/web/src/i18n/index.ts`, `resolve.ts`, `resolve.test.ts`, `pseudo.ts`, `pseudo.test.ts`, `LocaleSync.tsx`, `locales/en/common.json` (new).
- `apps/web/src/main.tsx`, `apps/web/src/App.tsx`, `apps/web/src/types.ts`, `apps/web/src/pages/NotFoundPage.tsx`.
- `apps/web/src/contexts/WorkspaceContext.tsx` — `default_locale` joins the fields that refresh the selected workspace, so a changed default applies without a switch.
- `apps/web/e2e/fixtures.ts`, `apps/web/e2e/i18n.spec.ts` (new).
- `docs/architecture/CONVENTIONS.md`.

## Test plan

- AC-1: `npm run build`, `npm test`, `npm run test:e2e` (full suite; `routing.spec.ts` still sees "Page not found").
- AC-2: `e2e/i18n.spec.ts` switches workspace and asserts `lang` changes while a `window` marker set before the switch survives (no reload).
- AC-3: `e2e/fixtures.ts` missing-key fixture; proved by temporarily pointing a `t()` call at a missing key and seeing `routing.spec.ts` fail with the logged key, then reverting.
- AC-4: `e2e/i18n.spec.ts` asserts `lang`/`dir` for `en` and `en-XA`.
- Sign-out: `e2e/i18n.spec.ts` asserts `lang` returns to the browser language on `/login`.
- Unit: `resolve.test.ts` (each fallback step, base-language match), `pseudo.test.ts` (accents, length, placeholders).
- Baseline: `e2e/i18n.spec.ts` fails on `origin/dev`.

## Risks

- **R-1** Bundle size: two small libraries plus eager catalogs. Recorded upgrade path in `index.ts`.
- **R-2** A third-party console error starting with `[i18n] missing key` would fail tests. The prefix is specific to this handler.
- **R-3** The text extraction issue adds many keys; a missing one shows up only in specs that render it. The CI check issue (hard-coded text and catalog keys) closes that gap.

## Rollback

Revert the PR. No data or API change.
