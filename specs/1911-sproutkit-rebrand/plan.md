# Plan: Rebrand to SproutKit (full depth)

Spec: `specs/1911-sproutkit-rebrand/spec.md` (Clarified). Owner product
decision 2026-12-03 is folded in: brand form `SproutKit`, vendored logo,
full depth including internal identifiers, migration doc, Gate-2 release
note.

## Approach

Mechanical rename plus three hand-written pieces (README header, migration
section, release note). Display names become `SproutKit`; slugs become
`sproutkit` (`SPROUTKIT` for the NATS stream). Logo assets live in the one
place the web app already serves (`apps/web/public/`): a SproutKit wordmark,
a sprout-mark icon, and the vendored mascot PNG that the README references
by relative path. Old public assets are deleted. The Helm chart directory is
moved with `git mv` so history follows.

No behaviour change: identifier renames are value swaps (defaults, names,
keys). No schema change, so no alembic migration. TOTP issuer changes with
`settings.app_name` and is display-only. The web lock key is ephemeral.
Rollback is a plain revert plus moving local data back per the migration
section.

## Tasks per phase

- Phase 1 (setup/baseline): T001 old-name inventory grep.
- Phase 2 (assets): T002 vendor logo assets under the new name.
- Phase 3 (implementation): T003 README, T004 web title/icons/alt,
  T005 package renames, T006 internal identifiers, T007 docs and area file.
- Phase 4 (polish): T008 confirming grep sweep, T009 smoke build, T010
  quality gate, T011 release note.
- Total: 11 tasks. All files are disjoint per task, so order is free.

## Risks

- The mascot PNG (1254px) is heavy for a sidebar logo, so the app uses the
  SVG wordmark and the PNG only in the README.
- Stale browser-cached titles/icons in upgraded deployments (new icon
  filename forces a refetch).
- Adopters on old local paths must follow the migration section; the app
  reads only the new paths after upgrade.

## Quality gate and area context

Gate commands come from `AGENTS.md`: `make api-lint`, `make api-test`,
`make db-check`, `make web-build`, `make web-test`, plus the
trailing-newline rule. Area context present and used:
`.agents/areas/docs-agents.md` (owns README/docs/specs) plus the areas
index; spillover into web-app/api/infra files confirmed by grep. The
infra-ci area file's Helm path is updated as part of T007.
