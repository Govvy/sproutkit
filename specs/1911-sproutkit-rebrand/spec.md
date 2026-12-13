# Spec: Rebrand to SproutKit

Status: Clarified. Supersedes the earlier user-visible-only draft (which used
a different capitalisation of the brand): the owner product decision of
2026-12-03 (issue #1911) replaces it where they disagree.

## Brand form

`SproutKit`, capital S and K, one word, everywhere. Slugs and code
identifiers use the lowercase form `sproutkit` (`SPROUTKIT` where the
convention is uppercase, e.g. the NATS stream).

## Scope: full depth

README, web title and icon, `package.json` / `pyproject.toml` names,
container and chart names, **and** internal identifiers that encode the old
name: env config paths, storage keys, local data directory names and DB
identifiers. The earlier "identifiers move to a separate milestone" item is
removed.

The logo is vendored into the repo under the new name (README logo, web
logo, favicon). No hotlink to the issue attachment. The GitHub repository
slug rename itself is a maintainer action in GitHub settings; the code
keeps the existing slug `kinged007/saas-template`.

## User stories

- **US-1 Evaluate (P1)**: a new developer opens the README and sees the
  SproutKit name, logo and feature highlights, and can decide whether to
  adopt it.
- **US-2 Adopt consistently (P1)**: every branded surface (README, web app
  title/icon, package metadata, docs) shows SproutKit with no stale old-name
  references.
- **US-3 Migrate an existing checkout (P1)**: a pre-rebrand checkout follows
  the one-time migration in `docs/UPGRADING.md` with no silent data loss.

## Acceptance criteria

- **AC-1**: README opens with the SproutKit name, renders the new logo, and
  highlights all five value propositions (foundation; auth/workspaces/RBAC/
  events/jobs blocks; ready infra; approachable; AI-agent friendly).
- **AC-2**: The running web app shows SproutKit in the browser title/tab
  with the new logo/icon.
- **AC-3**: a case-insensitive search for the old product name in its
  spaced, hyphenated and underscored spellings returns only `CHANGELOG.md`,
  release notes and the migration section.
- **AC-4**: Logo/icon load with no dependency on the external
  issue-attachment URL.
- **AC-5**: Repo slug and package/container/chart/identifier names carry
  the new name per the rename table in `docs/UPGRADING.md` §6.
- **AC-6**: A checkout on the previous tag, after following the migration
  section, starts with its existing local data and sessions intact.

## Out of scope

- Historical records keep the old name (`CHANGELOG.md`, release notes).
- The GitHub slug flip itself (maintainer action, not a code task).

## Conventions touched

- **CONV-DATA-07**: `apps/api/src/settings.py` is a high-impact file and is
  changed by this spec (named here).
- **CONV-CFG-02**: no setting is added or removed; the check still passes
  (every settings field keeps its `.env.example` entry).
- No model changes, so no migration and no `db-check` impact.
