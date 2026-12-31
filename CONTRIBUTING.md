# Contributing

This guide is for everyone who wants to change this repository: people and
coding agents. It is the whole contribution process. There are no labels to
apply, no queue to join, and no internal tooling to learn — the maintainer's
own automation exists on this repository, but it is not part of contributing
and nothing below depends on it.

How a change gets in, in one paragraph: open an issue or a pull request (PR)
against the `dev` branch, pass the checks in
[docs/product/ADMISSION.md](docs/product/ADMISSION.md), and the maintainer
reviews and merges it. Sections below give the details.

## What can be contributed

ADMISSION.md is the test every change must pass. In plain terms:

- **Bug fixes** that restore behaviour documented in the README, `docs/`, or a
  test: welcome. Open an issue (or go straight to a PR) describing the wrong
  behaviour and the documented behaviour it should match.
- **Security fixes**: welcome, outside the milestone rule below. Keep exploit
  detail out of the public issue; describe the impact and the fix.
- **Documentation fixes**: welcome any time, including fixing a doc that no
  longer matches the code.
- **New features**: built only when they belong to a milestone the maintainer
  has started. Milestones are started by the maintainer, in order. An issue
  for a new feature is still welcome — it will be assessed against the
  admission gates and, if it passes but its milestone has not started, it
  stays open as deferred work instead of being built. Do not build a new
  feature before checking milestone status (next section). A change that is a
  domain feature (orders, invoices, chat, and similar product features) is
  not accepted at all: this template ships plumbing every multi-tenant SaaS
  needs, not product features.
- **Changes to `VISION.md`, `ADMISSION.md`, or `DECISIONS.md`**, new capability
  areas, licence/visibility/naming, adding a dependency the template needs, and
  exceptions to a gate: maintainer
  decisions. Ask on the issue or PR with the question, the options, your
  recommendation, and the gate involved.

The five gates (milestone, scope, update safety, shape, quality) and the
verdicts (Accept, Accept with conditions, Defer, Reject, Maintainer) are
defined in [docs/product/ADMISSION.md](docs/product/ADMISSION.md). Read that
file before proposing a feature.

## Set up

```bash
make setup   # one-time: installs uv and Node.js if missing
make dev     # install, migrate, seed, then run api (:8000) and web (:5173)
```

If ports 8000/5173 are taken, pass others: `make dev API_PORT=8010 WEB_PORT=5273`
and open `http://localhost:5273`. Seeded logins and per-step commands are in
the README "Quick start" section.

## Find and claim work

1. Browse the repository's open issues.
2. Check the issue's milestone. With the GitHub CLI:
   `gh issue view <n> --json milestone -q '.milestone.title'`. A milestone is
   started when its description begins with `Status: started` (the maintainer
   sets that line when starting a milestone; every other milestone begins with
   `Status: not started`). If a milestone description has no `Status:` line,
   treat it as not started and ask on the issue. If the issue has no milestone,
   or its milestone is not started, a feature issue will be deferred, not
   built — a bug fix or security fix still proceeds.
3. Comment on the issue saying you would like to work on it. The maintainer
   may assign it to you. An issue labelled `in-progress` already has someone
   working on it; ask there before starting duplicate work. An issue labelled
   `backlog` is deferred — do not build it until the maintainer says the
   milestone has started.

Labels starting with `agent:` belong to the maintainer's own automation.
Contributors cannot apply them and do not need them. Ignore them.

When you open an issue, include: what you expected, what happens instead,
steps to reproduce (for a bug), and — for a feature — which milestone it
belongs to and why it is plumbing rather than a domain feature.

## Make the change

- Branch from `dev`. Any branch name works; `<area>-<issue>-<slug>` (for
  example `api-123-rate-limit`) keeps things readable.
- One area per PR: `api`, `web`, `db`, or `infra`. If a change must span
  areas, say why in the PR.
- Do not put template behaviour in project-owned paths: `apps/*/src/project/**`,
  `apps/api/alembic/project_versions/**`, `apps/api/tests/project/**`,
  `apps/web/e2e/project/**`, `docs/project/**`. Adopters own those files. The
  template ships demo seams there (Gate 3 in ADMISSION.md); changing a demo
  seam is allowed, but say so in the PR — it is a seam change, not a routine
  edit.
- Follow [docs/architecture/CONVENTIONS.md](docs/architecture/CONVENTIONS.md).
  If your change touches a `CONV-*` rule, name its ID in the PR.
- After changing a model under `apps/api/src/models/`, generate the migration
  and review it:

  ```bash
  make db-new m="describe the change"   # creates the migration file
  make db-check                          # one head per chain; models match migrations
  ```

- Add or adjust tests that state behaviour an adopter can observe. In
  `apps/web`, unit-tested logic lives in a plain `.ts` module (see the
  Frontend section of [AGENTS.md](AGENTS.md)).
- Update every doc your change makes untrue, in the same PR.

## Run the checks

Run the checks for the area you touched before opening the PR. CI runs all of
them on the PR.

```bash
make api-lint       # ruff lint and format (apps/api, scripts/dev.py)
make api-test       # pytest (apps/api)
make db-check       # migration heads; models match migrations
make web-build      # type-check and production build (apps/web)
make web-test       # web unit tests (apps/web)
make web-test-e2e   # web end-to-end tests (apps/web)
```

Do not open a PR with failures your change caused. Fix the cause, not the
check.

## Open the pull request: target `dev`, never `main`

This repository has three long-lived branches:

| Branch | What it is | Do contributors merge into it? |
| --- | --- | --- |
| `dev` | Integration branch. All new work lands here, by squash merge, one commit per PR. | Yes — this is the only target for contributor PRs. |
| `staging` | Promotion step. The maintainer merges verified `dev` commits into it. | No. |
| `main` | Default branch and the release branch. It moves only when the maintainer merges `staging` into it. | No. |

`main` is the repository's default branch, so GitHub's web UI proposes it as
the PR base. Change the base to `dev` before opening the PR. A PR into
`staging` or `main` will be retargeted or closed.

Fill in the PR template. In particular, the PR body must contain exactly one
`Area:` line and one `Release-note:` line:

- `Area:` — one of `api`, `web`, `db`, `infra`.
- `Release-note:` — one line an adopter reads to decide whether to take the
  change: what changed, for whom, and anything they must do. List every
  rename, move, or deletion under `apps/` as `old/path → new/path` (or
  `removed`). The maintainer copies these lines into the squash commit, so
  they must be in the PR body, not only in a commit message.

Reference the issue in the PR body (for example `Fixes #<n>`).

## After you open the PR

1. CI runs the checks above on the PR head.
2. The maintainer reviews the PR. Address feedback with new commits on the
   same branch; do not close and reopen the PR.
3. When the PR is approved, the maintainer squash-merges it into `dev`.
   Contributors do not merge their own PRs and never push directly to `dev`,
   `staging`, or `main` — including for urgent fixes, which follow the same
   path, started by hand.
4. From `dev`, changes reach adopters by promotion: `dev` → `staging` →
   `main`. That step is run by the maintainer; a merge into `dev` is not yet
   a release.

If a PR waits with no review, comment on it asking for a review and link the
checks you ran.

## Coding agents

An agent contributing here follows the same rules as a person: read
[AGENTS.md](AGENTS.md), `docs/architecture/CONVENTIONS.md`, and
`docs/product/ADMISSION.md`; claim work by commenting on the issue; branch
from `dev`; open the PR against `dev` with the `Area:` and `Release-note:`
lines; the maintainer merges. Do not apply `agent:` labels, do not push to a
long-lived branch, and leave no dev processes running when you finish.
