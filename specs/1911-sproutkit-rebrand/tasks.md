# Tasks: Rebrand to SproutKit

- [x] T001 Baseline: inventory every old-name hit with case-insensitive grep. [AC-3]
- [x] T002 Vendor logo assets as `apps/web/public/sproutkit-logo.svg`, `sproutkit-icon.svg`, `sproutkit-mascot.png`; delete `logo.svg`, `favicon.svg`. [AC-4]
- [x] T003 README: SproutKit name, mascot render, five value propositions. [AC-1]
- [x] T004 Web title/icons/alt: `index.html` title + icon, `AppLayout`, `LoginPage` srcs + alts. [AC-2]
- [x] T005 Package renames: `pyproject.toml`, `uv.lock`, `apps/web/package.json`, `apps/web/package-lock.json`, root `package-lock.json`. [AC-5]
- [x] T006 Internal identifiers: `settings.py` (+project scaffold) config path and `app_name`, `main.py`/`meta.py` service names, NATS stream + queue group, embedded data dir, `.env.example` files, `alembic.ini`, compose files, `nats.sh`, Helm dir + templates + values, Terraform, TOTP test issuer, web lock key. [AC-5]
- [x] T007 Docs and area file: `ARCHITECTURE.md`, `UPGRADING.md` slug refs + §6 migration, `UPDATE-PATH.md` refs, `AGENTS.md`, `Makefile` echo, `ci.yml` slug check, `.agents/areas/infra-ci.md` Helm path. [AC-5, AC-6]
- [x] T008 Confirming sweep: case-insensitive grep returns only `CHANGELOG.md`, release notes and the migration section. [AC-3]
- [x] T009 Smoke: web build serves the new title/icon from local assets. [AC-2, AC-4]
- [x] T010 Quality gate: `make api-lint api-test db-check web-build web-test` green. [gate]
- [x] T011 Release note listing every renamed path/identifier as `old → new`. [Gate 2]
