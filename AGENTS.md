# sproutkit — Project Context

**Stack:** FastAPI + SQLAlchemy in `apps/api`; Refine + Vite + TypeScript in `apps/web`.

**Where to look:** `docs/ARCHITECTURE.md` (models, events, request flow),
`docs/architecture/CONVENTIONS.md` (the `CONV-*` rules), `CONTRIBUTING.md`.

**Size:** route, model and file counts are not kept here, because a copied count drifts.
Measure them when you need them, e.g.
`git grep -cE "@router\.(get|post|put|patch|delete)\(" -- apps/api/src` and
`git grep -c "__tablename__" -- apps/api/src`.

**Widely imported (change carefully):** `apps/api/src/settings.py`,
`apps/api/src/db/session.py`, `apps/api/src/models/workspace.py`,
`apps/api/src/services/workspaces.py`, `apps/web/src/types.ts`.

**Env:** no variable is required to start. With `DATABASE_URL` unset the API runs on
embedded Postgres (README).

## Process

Fleet: `docs/FLEET.md` applies only to the jigz fleet — the setup that delegates work through GitHub labels (`agent:*`). It is the single source for those labels and for the fleet workflows; read it before adding, removing, or renaming an `agent:*` label. If no jigz fleet is configured for this repository, ignore `docs/FLEET.md` and the fleet-labelled enforcement below entirely.

Template admission rules: `docs/product/ADMISSION.md`.

Public contributors (people and agents) follow `CONTRIBUTING.md`: PRs target `dev`, the maintainer merges. Fleet labels and loops are the maintainer's personal automation and are not part of contributing — contributors ignore them.

Build only work that belongs to a started milestone (`docs/product/ADMISSION.md` Gate 0),
security fixes, and fixes that restore documented behaviour. Assess anything else and leave
it deferred — do not implement it.

## Enforced rules

"Fleet" rows (jigz only — ignore them without a jigz configuration) run only when the repository variable `FLEET_WORKFLOWS` is `true` (`docs/FLEET.md`, Opt in).

| Rule | Check | Active |
|---|---|---|
| API lint and format (`ruff check`, `ruff format --check`) | `api-lint` | always |
| API tests pass | `api-test` | always |
| One template head and one project head; models match migrations; check-constraint names | `db-check` | always |
| Script-enforceable `CONV-*` rules (CONV-AUTH-03, EVT-02, EVT-05, EVT-06, DATA-03, DATA-04, DATA-06) | `conventions-check` | always |
| Web type check and build | `web-build` | always |
| Web unit tests run and pass | `web-test` | always |
| Web end-to-end tests pass | `web-e2e`, `e2e` | always |
| Template-owned files changed (advisory in derived projects; script self-test in the template repository) | `template-paths` | always |
| Tracked `.ts`, `.tsx`, `.py`, `.sh` and `.md` files end with a newline | `trailing-newline` | always |
| A PR body has one `Area:` line with the value api, web, db or infra | `merge_queue.py` (gate 6) | fleet |
| A commit on `dev` has one valid `Area:` line and a `Release-note:` line, or is a revert | `branch-guard` | fleet |
| Branch model: `dev` takes single-parent commits, `staging` takes merges of `dev`, `main` takes merges of `staging` | `branch-guard` | fleet |
| A PR into `main` comes from the same-repository `staging` branch | `source-guard` | fleet |
| Fleet labels used in `.agents/` are documented in `docs/FLEET.md` | `label-contract` | fleet |
| The `branch-guard`, `source-guard` and release-notes scripts pass their self-tests | `branch-guard-test`, `source-guard-test`, `release-notes` | fleet |
| The merge-queue script tests pass | `merge-queue-test` | fleet |
| 14-digit migration ids, renames listed in the release note, `CONV-*` IDs, admission verdict | review only | n/a |

## Architecture conventions

`docs/architecture/CONVENTIONS.md` holds the normative rules (events, API, auth, data, web, config), each with an ID `CONV-<AREA>-NN` and a check. Build agents list the IDs a change touches in the plan; reviewers give a verdict per ID. A deviation needs an entry in `docs/product/DECISIONS.md`.

## Dev stack ports

`make dev` runs api on :8000 and web on :5173 by default. If those ports are
taken (e.g. another checkout's dev server), override them for that run:

```bash
USE_SQLITE=1 make dev API_PORT=8010 WEB_PORT=5273   # open http://localhost:5273
```

`API_PORT` / `WEB_PORT` also work on `make api` and `make web`. `scripts/dev.py`
passes the chosen web origin to the API as `CORS_ORIGINS` / `FRONTEND_URL` (the
default :5173 stays allowed), and `apps/web/vite.config.ts` proxies `/api/` and
`/ws` to `API_PORT`. No other port configuration is needed. The allowlisted dev
origin is the web origin on both loopback names (`localhost` and `127.0.0.1`,
since vite serves both) — open either and the session holds.

## Migrations

Models are the source of truth; migrations are generated, reviewed, committed.
After changing any model, generate the migration (`make db-new` assigns a
14-digit UTC timestamp revision id per `docs/product/DECISIONS.md` D-04):

```bash
cd apps/api && uv run alembic upgrade heads   # migrate to the current heads first: autogenerate diffs the live database
make db-new m="acme orders"   # → 20261118104500_acme_orders.py
```

Review the diff (watch for accidental drops, wrong nullability, missing server_default),
commit the file.
`make db-check` (also in CI) fails on multiple heads or models≠migrations.
Full workflow: `docs/MIGRATIONS.md`.

---

## Frontend

**Skill:** `refine-dev` (itechmeat-llm-code-refine-dev) is installed for opencode (`~/.agents/skills/itechmeat-llm-code-refine-dev/SKILL.md`) and Claude Code (`.claude/skills/itechmeat-llm-code-refine-dev/SKILL.md`). Load it for Refine.dev API details, but the rules in `docs/architecture/CONVENTIONS.md` and existing repo patterns take precedence over the skill's generic guidance (e.g. it assumes Mantine; this repo uses shadcn/ui).

**Stack (apps/web):** Refine **v5** (`@refinedev/core`, `@refinedev/react-router`) + custom `dataProvider` (wraps `@refinedev/simple-rest`) + `accessControlProvider` + sonner `notificationProvider`. shadcn/ui components in `src/components/ui/`; refine primitives (views, buttons, layout) in `src/components/refine-ui/`. Forms use `@refinedev/react-hook-form` + `react-hook-form` + `zod` + `@hookform/resolvers`.

**Refine rules and known non-compliant pages:** `docs/architecture/CONVENTIONS.md`, area FE (`CONV-FE-*`), access control (`CONV-AUTH-05`) and Known deviations.

**Dev notes:** Vite's proxy rule is `"/api/"` (trailing slash) — a bare `"/api"` prefix would also swallow SPA routes like `/api-keys` and `/api-keys/create`, forwarding them to the backend as 404s on hard refresh. Frontend validation: `npm run build` (runs `tsc --noEmit` first) and `npm test` (`node --test`, stdlib only). Testable logic lives in a plain `.ts` module — `node --test` cannot load `.tsx` or resolve the `@/` alias, so its runtime imports are relative with the `.ts` extension (`../lib/role-cap.ts`); share types with `import type`, which type stripping erases and which may use `@/` (CONV-FE-07). CI runs both (`web-build`, `web-test` jobs) on Node 24. No web lint script.
