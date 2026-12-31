# SproutKit

<img src="apps/web/public/sproutkit-mascot.png" alt="SproutKit mascot" width="240" />

A production-ready foundation for building products: a FastAPI + SQLAlchemy
backend and a Refine.dev (React) frontend, with workspaces, RBAC, invitations,
API keys, notifications, an event bus and framework-level scheduled jobs.

- **A solid foundation** — a tested, multi-tenant base you can adopt and grow
  into your own product, not a barebones starter.
- **Modular building blocks** — auth, workspaces, RBAC, invitations, API
  keys, notifications, events and scheduled jobs, each behind a stable seam.
- **Ready-to-use infrastructure** — embedded-Postgres dev stack, Docker
  images, a Helm chart and Terraform for production-like deploys.
- **Developer-focused, but approachable** — `make dev` runs the whole stack
  from the terminal; the docs explain every subsystem.
- **AI-agent friendly** — `AGENTS.md`, area maps and documented conventions
  (`docs/architecture/CONVENTIONS.md`) so agents can work in the repo safely.

- **apps/api** — FastAPI backend (auth, workspaces, members, roles, invitations, API keys, notifications, scheduled jobs, events, WebSocket)
- **apps/web** — Refine.dev frontend with shadcn/ui (Radix + Tailwind) components
- **infra** — Dockerfiles, Helm chart, Terraform (for production / prod-like testing)

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## What's here

- **Multi-tenant workspaces** — every resource is workspace-scoped; JWT auth
  plus `X-Workspace-ID` on every request
- **RBAC** — first-class roles with a permission catalog, enforced server-side
  on every workspace-scoped route; default `owner` / `admin` / `editor` /
  `viewer` roles
- **Members & invitations** — invite by email, accept/decline/revoke, role
  changes; email invitations work for unregistered users
- **API keys** — per-user keys with assignable permissions for machine access
- **Notifications** — persisted per user, pushed in realtime over WebSockets
- **Scheduled jobs** — framework-level scheduler with DB-backed definitions,
  cron schedules, missed-run policy, atomic execution, per-run params
  snapshots, and captured run logs; global and per-workspace jobs
- **Event-driven core** — domain events over an in-process bus (dev) or NATS
  JetStream (prod), with an immutable audit trail
- **Encrypted secret store** — Fernet-encrypted values at rest, behind an
  interface so a vault adapter can replace the DB implementation

## Start your project from a release

SproutKit is meant to be the base of your own project, in its own repository.
Seed it from a release tag, not from `main` or "latest": the update steps in
[docs/UPGRADING.md](docs/UPGRADING.md) start from that pin, and §1 there explains
why.

```bash
# Pick a tag from https://github.com/kinged007/saas-template/releases
git clone --branch vX.Y.Z https://github.com/kinged007/saas-template.git myapp
cd myapp && rm -rf .git
echo 'vX.Y.Z' > .template-version
git init && git add -A && git commit -m "seed from template vX.Y.Z (<sha>)"
git remote add template https://github.com/kinged007/saas-template.git
git remote set-url --push template no-push
git fetch template --tags
```

Then run it with the Quick start below. To take a later release, follow
[docs/UPGRADING.md §2](docs/UPGRADING.md#2-take-an-update)
(`make upstream-pull TAG=vX.Y.Z`). GitHub's "Use this template" button cannot
pin a tag, so it is not a supported way to start.

To work on SproutKit itself instead, clone this repository and see
[Contributing](#contributing).

## Quick start (development — all terminal, no docker)

The dev stack is self-contained: the API embeds PostgreSQL (via `pgserver`,
real Postgres 16 binaries, data in `~/.local/share/sproutkit/pgdata`) and
consumes events asynchronously in-process. Switching to NATS JetStream is a
single env var swap (`EVENT_BUS_DRIVER=nats`).

**Prerequisites:**

- **`make` and `curl`.** Every command below is a `make` target. macOS: `xcode-select --install`.
  Debian/Ubuntu: `sudo apt-get install make curl`.
- **Node.js >= 22.18**, for `apps/web` only; the API needs no Node. `make setup` installs Node
  when none is found. With an older Node, `make setup` warns and `make dev` stops before
  installing the web app, naming the version it needs.
- **Python 3.12**, for `apps/api`. You do not install it yourself: `uv` (installed by
  `make setup`) fetches the version pinned in `apps/api/.python-version`.

```bash
make setup  # one-time: installs uv + Node.js if missing (tries fnm, then apt, then nvm)
make dev    # install deps, migrate, seed, then run api (:8000) + web (:5173)
```

If :8000 or :5173 is already taken (e.g. another checkout's dev server), pick
other ports — the API, the Vite proxy and the cookie origin all follow:

```bash
make dev API_PORT=8010 WEB_PORT=5273   # open http://localhost:5273
```

Or run each step individually:

```bash
make api-install  # uv sync --extra dev in apps/api (API tooling: ruff, pytest)
make api-migrate  # alembic migrations (starts embedded postgres automatically)
make api-seed     # demo users + workspaces
make api          # uvicorn on :8000 (or $API_PORT)
make web          # vite dev on :5173 (or $WEB_PORT; open http://localhost:5173)
```

OpenAPI docs: http://localhost:8000/docs

Demo logins (from `make api-seed`): all seeded users share the password
`password` — e.g. `admin@example.com` / `password` (`admin@example.com` is the dev superuser).

## Env

Copy `apps/api/.env.example` → `apps/api/.env` and `apps/web/.env.example` → `apps/web/.env`.
`DATABASE_URL` unset = embedded Postgres; set it to use a managed database.

## Tests

```bash
make api-test     # pytest (sqlite, in-process event bus, no docker required)
make api-test-nats  # pytest incl. real-NATS integration (skips if NATS is down)
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md): what can be contributed, how to claim
an issue, the checks to run, and the branch rules. Short version: pull
requests target `dev`, never `main`, and the maintainer merges them after
review.

## Production-like stack (optional, docker)

NATS JetStream runs as a plain docker container (no docker compose needed):

```bash
make nats-up       # start NATS JetStream (also: nats-down / nats-status / nats-logs)
make api-migrate   # alembic migrations (embedded postgres or DATABASE_URL)
EVENT_BUS_DRIVER=nats NATS_URL=nats://localhost:4222 make api
```

With a remote docker daemon (`DOCKER_HOST=tcp://…`) the published ports live on
the daemon's host — `scripts/nats.sh` prints the right `NATS_URL` to use.
