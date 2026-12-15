# Upgrading — taking template updates

There is one supported way to start a project from this template at the
repository root, and one way to update it. §5 covers the variant where the
template lives under a subdirectory (a `git subtree` prefix). Other ways of
starting (an unpinned download, "the latest") are not
supported for updates: linking to "the latest" instead of the pinned seed commit
produces 9–11 add/add conflicts on an unchanged tree only ten commits later
(see `docs/product/UPDATE-PATH.md` §5).

## 1. Seed from the pinned commit

1. Pick a release (see `CHANGELOG.md` / GitHub releases) and record its tag and
   commit SHA. That pair is your seed version — pin it, do not use "latest".
2. Create your project at exactly that tag. Clone the tag and drop the template
   history, then commit:
   ```bash
   git clone --branch vX.Y.Z https://github.com/kinged007/saas-template.git myapp
   cd myapp && rm -rf .git
   git init && git add -A && git commit -m "seed from template vX.Y.Z (<sha>)"
   ```
   GitHub's "Use this template" is not this path: it seeds from the template's
   default branch and offers no ref selector, so it cannot pin a tag. The tag
   archive download is equivalent to the clone above. The seed carries
   `.template-version` with the template's original value — set it to your
   seed tag (`echo 'vX.Y.Z' > .template-version`) and commit it, so the
   path-check script in §2 starts from your seed.
3. Link the template history, read-only — never push to it:
   ```bash
   git remote add template https://github.com/kinged007/saas-template.git
   git remote set-url --push template no-push
   git fetch template --tags
   ```

## 2. Take an update

Each update takes one release tag on its own branch. The preferred path is one
command, run from the template root:

```bash
git checkout -b template-sync/vX.Y.Z
make upstream-pull TAG=vX.Y.Z
```

It stops before any change on a missing `TAG`, a dirty tree, a missing
`template` remote or an unknown tag. Otherwise it fetches the tags, merges the
tag (root checkout) or pulls it as a subtree (§5), writes the tag to
`.template-version`, runs the path report of §3 from the commit before the pull
and runs `make db-check`. It never pushes and creates no commit besides the
merge. Commit `.template-version` yourself afterwards. After a conflict, resolve
it as described below and run the remaining steps by hand.

The commands the target runs are:

```bash
git fetch template --tags
git merge --no-edit vX.Y.Z
```

Merge the **tag**, not `template/vX.Y.Z`: `git fetch --tags` writes the release
to `refs/tags/vX.Y.Z` and does not create a `refs/remotes/template/vX.Y.Z`
branch, so the remote-tracking name does not exist and the merge fails with
"not something we can merge".

The first-ever sync is the one exception: your project and the template share
no history yet, so add the one-time flag
`git merge --allow-unrelated-histories vX.Y.Z`. Every later sync is a plain
merge, because the first sync joined the histories.

The first sync reports an add/add conflict for every file that exists on both
sides with different content (113 for a `v0.1.0` seed merged with `v0.2.0`).
Resolve them by ownership:

- Paths not listed in `TEMPLATE_PATHS` are template-owned. Take the template
  side. This command does it for every conflicted file outside `TEMPLATE_PATHS`:
  ```bash
  excludes=()
  while IFS= read -r p || [ -n "$p" ]; do
    case "$p" in ''|\#*) continue;; esac
    excludes+=(":(exclude)$p")
  done < TEMPLATE_PATHS
  git diff --name-only --diff-filter=U -z -- . "${excludes[@]}" |
    xargs -0 -r sh -c 'git checkout --theirs -- "$@" && git add -- "$@"' _
  ```
- Paths listed in `TEMPLATE_PATHS` are project-owned. The command leaves them
  conflicted. List them with `git diff --name-only --diff-filter=U`, resolve
  each by hand keeping your content, then `git add` it and commit the merge.

Record the tag you just merged — `.template-version` is project-owned
(`TEMPLATE_PATHS`), so template releases never move it and the file only
advances when you advance it:

```bash
echo 'vX.Y.Z' > .template-version
git add .template-version && git commit -m "record template sync vX.Y.Z"
```

The next run of `bash scripts/check-template-paths.sh` with no arguments then
starts from this tag instead of re-reporting releases you already merged.

Then review before you merge to your main branch:

1. Read the release notes for the tag, which are grouped by area (`api` /
   `web` / `db` / `infra`) so you can see what a release touches. The merge
   itself takes the whole tag — there is no slice-taking command, and a manual
   partial port is not a supported update. If a release contains something you
   do not want, merge it anyway and revert that part in a commit of your own,
   which keeps the next merge clean.
2. Inspect what changed since what you run:
   `git diff <previous-tag>..<tag>`. For the ownership-filtered view with
   renames announced explicitly, run:
   `bash scripts/check-template-paths.sh <previous-tag> <tag>`
   (skips the project-owned paths in `TEMPLATE_PATHS`:
   `apps/*/src/project/**`, `apps/api/alembic/project_versions/**`,
   `apps/api/tests/project/**`, `apps/web/e2e/project/**`, `docs/project/**`,
   `.env`, `.template-version`).
   Then verify loudly with the four commands in §3 before merging.
3. Renames are announced in the release-note line (a silent rename breaks
   imports with exit 0 — see `docs/product/UPDATE-PATH.md` §3). If the notes
   announce one, update your imports to the new path.
4. If the release adds migrations, they use timestamp ids (`YYYYMMDDHHMMSS`,
   `docs/product/DECISIONS.md` D-04), so a template migration and one of yours
   never share an id. `db-check` below expects exactly two heads — the
   `template` head (`apps/api/alembic/versions/`) and your `project` head
   (`apps/api/alembic/project_versions/`) — so two heads is the passing
   state, not a conflict. Do not merge the branches into one linear history:
   the merged revision is a single head carrying both labels, which fails
   `db-check` check 1 below; see `docs/MIGRATIONS.md`.
5. A `v0.2.0` database upgrades with `make api-migrate` alone; the template keeps
   the no-op revision `20261122221005` for it (`docs/MIGRATIONS.md`, "The v0.2.0
   bridge revision"). Only a database created from untagged `dev` after #1931
   records `20261201125644`; run `cd apps/api && uv run alembic stamp --purge heads`
   once if it has the `demo_widgets` table.

### Releasing the template

Maintainers: when cutting a release tag, append the new tag to
`scripts/upgrade-tags.txt`. CI job `upgrade-check` (`make upgrade-check`)
upgrades each listed tag to the current tree, so a tag missing from the list
is not tested.

## 3. Verify

Run all four before merging `template-sync/vX.Y.Z` into your main branch.
Each must exit 0 — exit 0 means the project still builds and still migrates:

```bash
make db-check    # exactly two heads (template + project); models match migrations
make api-test    # backend tests
make web-build   # type-check + frontend build
make web-test    # frontend unit tests
```

A failure that names a file is the update stopping loudly, which is the
contract (`docs/product/VISION.md` §4, guarantee 1). Fix it on the sync
branch, re-run the four, then merge the branch and delete it.

## 4. Stable surface

The following are the template's stable API. A change that breaks any of them
requires a major version bump **and** an entry in this file saying what moved
and what adopters must do:

- the `register*` hooks (`apps/api/src/project/__init__.py`, loaded via `apps/api/src/extensions.py`),
- `EXTENSION_MODULES` (env var read by `apps/api/src/extensions.py`, the API extension loader),
- `TEMPLATE_PATHS` (repo-root ownership manifest read by `scripts/check-template-paths.sh`),
- the `src/project/index.ts` exports,
- `job_registry` (`apps/api/src/jobs/registry.py`),
- `WorkflowRegistry.register(subject, handler, *, fanout=False, name=None)` (`apps/api/src/events/factory.py`; several handlers per subject, `name` optional),
- `EventBus.subscribe(subject, handler, *, fanout=False, name="default")` and the rest of `EventBus` (`apps/api/src/events/bus.py`).

The web workspace settings registry is called from `apps/web/src/project/workspaceSettings.ts`,
which `src/project/index.ts` imports for its side effect. `apps/*/src/project/**` is
project-owned, so a template update does not touch your copy of either file. An
existing project adds the file and the line `import "./workspaceSettings";` to its own
`apps/web/src/project/index.ts` once, to use `workspaceSettings.register()`. The change is
additive; projects that do not register a tab need no action.

The post-login landing hook is `projectLandingPath` in
`apps/web/src/project/landing.ts`, typed `ProjectLandingHook | null` and shipped as `null`.
Set it to a sync or async function returning a same-origin path to change where sign-in
lands and what `/` shows for signed-in users; leaving it `null` keeps the current
behaviour. An existing project adds the stub file once, with the annotated `null` export;
no other action is needed to keep current behaviour.

Project route and menu entries (`projectRoutes`, `projectMenuItems` in
`apps/web/src/project/index.ts`) take an optional `access` field:
`"workspace"`, `"user"` or `"public"`. Omitting it — or setting any other value — means
`"workspace"`, today's behaviour: a signed-in user holding no workspace is redirected
home. `"user"` requires a sign-in but no workspace and renders inside the signed-in frame
with the workspace context available. `"public"` renders outside the signed-in frame at
its absolute path and needs no session. Route paths are relative to the `/` layout
(`"my-page"`); the public bucket renders them absolute. A menu item's `access` decides who
sees the entry, independently of its page: `"user"`/`"public"` items stay visible to a
user holding no workspace, and for a user holding one the item's named permission still
decides visibility. The change is additive; existing projects need no action. The demo
route and menu entries shipped in `src/project/index.ts` are seed examples: replace or
remove them when building a real project.

## 5. Importing and updating as a subtree (monorepo prefix)

When the template lives under a subdirectory of a larger repository (for
example a monorepo with the template in `app/`), import and update it with
`git subtree` under a prefix instead of the root merge in §2:

```bash
git remote add template https://github.com/kinged007/saas-template.git
git remote set-url --push template no-push
git fetch template --tags
git subtree add --prefix=app vX.Y.Z --squash
```

Each update pulls one release tag into the same prefix. The preferred path is
`make upstream-pull TAG=vX.Y.Z` from the template root (`app/`); it detects the
prefix, runs the pull below, records the tag in `app/.template-version`, runs
the path report on the project commits before and after the pull and runs
`make db-check`. The commands it runs are:

```bash
git fetch template --tags
git subtree pull --prefix=app template vX.Y.Z --squash
```

Merge the update PR with a merge commit: squash or rebase merges lose the
subtree's split marker, so the next `git subtree pull` cannot find its base.

Review a subtree update with the project commits before and after the pull —
not the template tags. A template tag's tree is rooted at the template root
and cannot be compared against the prefixed project tree, so passing one
fails loudly:

```bash
bash app/scripts/check-template-paths.sh <commit-before-the-pull> HEAD
```

That report lists the template-owned files the update touched (skipping the
`TEMPLATE_PATHS` project-owned paths under the prefix) and announces
renames. Record each pulled tag in `app/.template-version` as in §2, and run
the verify commands in §3 unchanged from the template root (`app/`). Under a
prefix the bare (no-argument) run cannot resolve the recorded tag, so always
pass the two project commits explicitly as above.

## 6. One-time migration: `saas-template` → `sproutkit` names

The rebrand release (`v0.3.0`) renames every identifier that encoded the old
product name. There is no code migration: merge the release tag as in §2, then
apply the moves below once. Nothing is renamed silently — this table is the
complete list.

| Old | New | What moves |
|---|---|---|
| `saas-template-api` (PyPI/package, `APP_NAME`, health payloads) | `sproutkit-api` | Reinstall the API (`make api-install`); update any `APP_NAME` override |
| `saas-template-web` (npm package) | `sproutkit-web` | Reinstall the web app (`make web-install`) |
| `~/.local/share/saas-template/pgdata` (embedded Postgres) | `~/.local/share/sproutkit/pgdata` | Stop the stack, `mv` the directory, restart |
| `~/.config/saas-template/.env` (config-file path) | `~/.config/sproutkit/.env` | Move the file if you use it |
| Database `saas_template` (compose, Helm, Terraform defaults) | `sproutkit` | Rename the role and database (`ALTER ROLE`/`ALTER DATABASE ... RENAME TO sproutkit`) or dump and restore; sessions and data carry over |
| Compose volumes `saas-template_saas_template_pg` / `saas-template_saas_template_nats` (dev: `<project>_saas_template_pg`) | `sproutkit_sproutkit_pg` / `sproutkit_sproutkit_nats` | Stop the old stack first, then move the data before the first `up` on the new stack (dump from the old project stack and restore into the new one, or copy with `docker run --rm -v <old>:/from -v <new>:/to` while postgres is stopped); a copied PGDATA still owns role/database `saas_template`, so start only `postgres` and rename the role and database before the full `up` — otherwise the new stack mounts empty volumes and the data looks missing |
| NATS stream `SAAS_TEMPLATE`, server/queue `saas-template*` (and a dev-only `SPROUTKIT` created with work-queue retention) | `SPROUTKIT` with limits retention and a 7-day age bound, `sproutkit*` | Required before the first start of the new API build. The old consumers run inside the old API process, so the old API must keep running until the old stream is drained. The `nats` CLI is not in the NATS server image; run it from `natsio/nats-box`: Compose `docker run --rm --network <compose network> natsio/nats-box nats -s nats://nats:4222 <command>`, Kubernetes `kubectl run nats-box --rm -it --image=natsio/nats-box -- nats -s nats://<release>-saas-template-nats:4222 <command>`. Order: (1) take the old API out of traffic but leave it running (its scheduler still publishes `jobs.*` events, which the old consumers handle); (2) wait until `nats consumer report SAAS_TEMPLATE` (for a dev work-queue stream, `SPROUTKIT`) shows 0 unprocessed and 0 ack pending for every consumer; messages that exhausted `max_deliver` stay in the stream and in `nats stream info` `Messages`, never reach 0, and are dropped with the stream, so inspect them with `nats stream view SAAS_TEMPLATE` first and republish any you need by hand; (3) stop the old API; (4) `nats stream rm SAAS_TEMPLATE -f` (and `nats stream rm SPROUTKIT -f` for a work-queue `SPROUTKIT`); (5) start the new build, which creates `SPROUTKIT` and one durable consumer per handler, shared by the replicas through a deliver group. Events still in the old stream when it is deleted are lost. If the step is skipped, `start()` fails with a message naming the stream and this section (it does not convert the stream). Retention now keeps events for 7 days whether acked or not, with no count or size bound: size the NATS volume for 7 days of traffic. A handler that fails for more than 7 days loses the expired events. Rollback: stop the new build, then delete `SPROUTKIT` (required: an older build otherwise cannot reconcile the limits stream, and an older build that does start replays up to 7 days of retained events, which sends duplicate emails and webhooks), then start the older build; events not yet processed are lost unless republished by hand |
| Web lock key `saas-template:auth-refresh` | `sproutkit:auth-refresh` | No action: lock names are ephemeral |
| TOTP issuer `SaaS Template API` | `SproutKit API` | No action: the issuer is display-only; existing enrollments keep working |
| Helm chart `infra/helm/saas-template`, release/secret names | `infra/helm/sproutkit` | Selectors (`app.kubernetes.io/name`) are immutable, so delete the old workloads first with `kubectl delete deployment <release>-saas-template-api <release>-saas-template-web <release>-saas-template-nats && kubectl delete statefulset <release>-saas-template-postgres` (PVCs created from the StatefulSet `volumeClaimTemplates` are kept), wait until the old pods are gone (`kubectl wait --for=delete pod -l app.kubernetes.io/name=saas-template` or check `kubectl get pods`) so no old pod keeps the `ReadWriteOnce` Postgres PVC attached, then `helm upgrade` pointed at the new chart path (the app is down between the delete and the end of the upgrade); to keep the existing Postgres PVC on the same release, set `fullnameOverride` to the old fullname (`<release>-saas-template`) so the `data-<fullname>-postgres-0` claim is reused — otherwise the renamed StatefulSet provisions a fresh empty claim and the old data stays orphaned on the previous PVC; a reused PVC still owns role/database `saas_template` (Postgres skips initdb on an existing `PGDATA`), so start only Postgres, then rename the role and database to `sproutkit` before the API starts (or keep `saas_template` in `databaseUrl`) |

Keep using the old config path, data directory or database name and the app
still starts, but on the new names: the app reads and writes only the new
paths, so the old data looks missing rather than broken. Move the data as
above and verify with §3 — a checkout on the previous tag, after following
this section, starts with its existing local data and sessions intact.

## 7. From `v0.2.0` to `v0.3.0`

Each per-release section is one list in execution order. It starts with a
"before you pull" step that names the project-owned paths the release adds and
what to move, then the merge (§2), then the one-time steps. A step that depends
on another section names it by section and step, and the section 6 rows are
named at the step where they run, so the list is followed top to bottom.

Each item names the changelog entry it comes from (`CHANGELOG.md`, `[0.3.0]`).

1. Before you pull: `v0.3.0` adds three project-owned paths to `TEMPLATE_PATHS`:
   `apps/api/tests/project/**`, `apps/web/e2e/project/**` and `docs/project/**`.
   Template updates no longer touch them. Move your own API tests, web e2e specs
   and project docs into these directories on your branch and commit them before
   you merge. The release adds `apps/api/tests/project/__init__.py`,
   `apps/web/e2e/project/README.md` and `docs/project/README.md`; if one of them
   conflicts, keep your content (§2, project-owned paths).
2. Merge the tag as in §2, including the review items 1 to 5, and record it in
   `.template-version`.
3. Drain and delete the old NATS stream first, as in the NATS row of §6 (steps 1
   to 4): keep the old API build running and out of traffic until every
   consumer is drained, then stop it and delete the stream.
4. Apply the other one-time moves in the §6 table (SproutKit rename): data
   directory, config file, database and role, Compose volumes, Helm chart. The
   rows with "No action" need nothing.
5. Run `make api-install` and `make web-install` (renamed packages, Python 3.12
   pin in `apps/api/.python-version`, Node 24 in `.nvmrc`).
6. Add `import "./workspaceSettings";` to `apps/web/src/project/index.ts` if you
   register workspace settings tabs (§4).
7. Upgrade the database with `make api-migrate`, then check it with
   `make db-check` (§2 review item 5 covers the `v0.2.0` bridge revision).
8. Run the four commands in §3.
9. Deploy the new build. It creates the `SPROUTKIT` stream on its first start.
