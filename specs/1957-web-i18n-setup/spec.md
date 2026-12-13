# Feature Specification: Web i18n setup with pseudo-locale

**Issue**: #1957  **Status**: Clarified  **Areas**: area:web-app  **Milestone**: `00b - Localisation` (D-09)

## User Scenarios and Testing

### User Story 1 - One way to write translatable text (Priority: P1)

An adopter adds a screen and writes its text with `t("<domain>.<feature>.<name>")` and an entry in `locales/en/<domain>.json`. The text then appears in every supported locale, including the pseudo-locale.

**Independent test**: The not-found page reads its text from the catalog; with the pseudo-locale active it shows accented text.

**Acceptance scenarios**:

1. Given no saved locale and an English browser, When a signed-in user opens an unknown URL, Then "Page not found" shows and `<html lang="en" dir="ltr">`.
2. Given a saved user locale `en-XA`, When the page renders, Then the title is pseudo text and `<html lang="en-XA">`.
3. Given the user locale `en` and the workspace default `en-XA`, When the page renders, Then English shows (user wins).
4. Given no user or workspace locale and an `en-XA` browser, When the page renders, Then pseudo text shows.

### User Story 2 - Locale changes apply in place (Priority: P1)

1. Given two workspaces where only the second has `default_locale: "en-XA"`, When the user switches to it, Then `<html lang>` becomes `en-XA` with no page reload.

### User Story 3 - Missing keys are loud in development (Priority: P1)

1. Given a component that calls `t()` with a key not in the `en` catalog, When it renders in development, Then `[i18n] missing key "<key>"` is logged as an error and the e2e test that renders it fails.
2. In a production build, the same call shows the `en` text (or the key when `en` has none) and logs nothing.

## Requirements

- **FR-001**: The web app MUST initialise `i18next` with `react-i18next` before the first render.
- **FR-002**: Catalogs MUST be loaded from `src/i18n/locales/<lng>/<domain>.json` with no code change per language or domain; the domain is the first key segment.
- **FR-003**: The pseudo-locale `en-XA` MUST be generated from `en` (accented, bracketed, ~30% longer, placeholders kept).
- **FR-004**: The active locale MUST resolve as saved user locale → active workspace `default_locale` → `navigator.languages` (exact, then base language) → `en`, using only supported locales.
- **FR-005**: A change in any input MUST switch the language without a reload.
- **FR-006**: `<html lang>` and `dir` MUST follow the active locale.
- **FR-007**: A missing key MUST log an error in development and fail the e2e test that renders it; production MUST fall back to `en` silently.
- **FR-008**: The web conventions MUST document the usage.

## Acceptance Criteria

- **AC-1**: The app starts with the setup in place and all existing tests are green (FR-001, FR-002).
- **AC-2**: Switching locale re-renders without a page reload (FR-004, FR-005).
- **AC-3**: A missing key logs an error in dev and fails tests (FR-007).
- **AC-4**: `<html lang>` and `dir` follow the active locale (FR-006).

## Decisions made in this spec

- **Key format:** `<domain>.<feature>.<name>`, prefix-free, as proposed on the milestone tracker; the domain is the catalog file name.
- **Pseudo tag:** `en-XA`, the same tag the API accepts (#1951).
- **One namespace:** domains are nested under the default `translation` namespace so a key is one string and no `ns` option is needed. Lazy loading per domain is a recorded upgrade path in `src/i18n/index.ts`.
- **Where tests fail:** `node --test` cannot load `.tsx`, so the missing-key failure is enforced in the Playwright fixture, which every e2e spec already uses.
- **Workspace default:** read from `Workspace.default_locale` in `/auth/me` (#1951). Until #1951 merges the field is absent and the step is skipped.

## Out of Scope

- Moving existing text into catalogs, beyond the not-found page used as the working example.
- The language picker and saving `locale` (separate issue).
- `Intl` formatting, RTL CSS.
