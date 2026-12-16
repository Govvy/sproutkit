# Product decisions

> Settled decisions about what the template is and how it changes. Reviewers cite these by
> ID. Changing one needs the maintainer
> ([ADMISSION.md §5](ADMISSION.md#5-what-needs-the-maintainer)).
>
> **Status:** Proposed. D-01 to D-06 are already agreed; D-07 to D-13 are accepted by merging the PR
> that adds each. This file becomes their canonical record when merged. Open items are at the
> bottom and are **not** decided.

---

## D-01 — A base to build on, not a product

**Accepted:** 2026-11-17

**Decision:** The template is a starting base. Adopters copy it — by download or "Use this
template" — and build their own product on top. It deploys as-is: sign-up, workspaces and
member messaging all work, so the plumbing can be exercised and tested end to end. That
surface is a test bed. It is not a product, and it does not gain end-user features.

**Means:** VISION §1–§2 and P4. Proposals that make the demo surface more useful to an end
user are rejected.

---

## D-02 — Adopters get full flexibility

**Accepted:** 2026-11-17

**User story:** *As an adopter, I can change anything in the template — redesign the UI,
restructure navigation, rewrite core flows — and still choose which parts of each template
update to bring into my project.*

**Decision:** No part of the template is off-limits to change. Updates are delivered in
pieces, split first into frontend and backend and then by feature, so an adopter takes only
what they want.

**Means:** P3 (ownership, not hooks) and update guarantee 3 (takeable in pieces).

---

## D-03 — No core package with extension hooks

**Accepted:** 2026-11-17 · follows from D-02

**Decision:** The template is not shipped as an importable core package customised through
hooks. It covers too much ground for hooks to anticipate every change an adopter will make,
so the hook set would become the boundary of what adopters can do — the limitation D-02
rules out.

**Means:** ADMISSION Gate 3. Edit points are kept few, small, stable and documented instead.

**Clarified:** project seams are not the hooks this decision rules out. A seam — `register*`
functions and plain-data exports in project-owned files (ADMISSION Gate 3) — adds adopter
resources alongside template behaviour, and the template runs unchanged without it. A
hook or override layer that wraps or replaces template behaviour is what D-03 rejects.
The shipped demos under `apps/*/src/project/**` are seams, not exceptions.

---

## D-04 — Migration ids are timestamps with a slug

**Accepted:** 2026-11-17

**Decision:** Every new migration's revision id is a timestamp, and its filename is
`<timestamp>_<short_slug>.py` (for example `<timestamp>_acme_orders.py`). Independently
authored timestamps do not collide; sequential numbers do, because the template and every
adopter count from the same last number.

Tested against real Alembic on this repository before adoption: with sequential ids a
template/project collision is **unrecoverable** (`alembic merge heads` fails with "Duplicate
head revisions"); with timestamp ids it is **recoverable** with one `alembic merge heads`.
Evidence: [UPDATE-PATH.md §4](UPDATE-PATH.md#4-migration-ids-collide).

**Means:** the filename format is already set by `file_template` in `apps/api/alembic.ini`;
only the id changes. Existing migrations `0001`–`0020` are not renumbered.

**Format:** fourteen digits, `YYYYMMDDHHMMSS` in UTC — for example
`20261118104500_acme_orders.py`. A ten-digit id (`YYYYMMDDHH`) is one hour wide, so two
migrations created in the same hour would share it, which is the unrecoverable case this
decision exists to remove. Fourteen digits narrows the window to one second. Width accepted
2026-11-18. The one exception is the squashed release baseline, which `make db-squash` writes as `alembic/versions/0001_<slug>.py` with `revision = "0001"` (see `docs/MIGRATIONS.md`).

`make db-new` generates these ids (see `AGENTS.md`, Migrations).

---

## D-05 — Updatable first, then features

**Accepted:** 2026-11-18 · **Superseded by [D-08](#d-08--focus-is-set-by-milestones-vision-is-static)**

**Decision:** Until the first release, work goes into making the template updatable. New
feature development resumes after it.

**Means:** the phase was recorded in VISION §7 and ADMISSION Gate 0. That work is now the
milestone `00 - Make it updatable` (D-08).

---

## D-06 — The documentation decides; only the short list escalates

**Accepted:** 2026-11-18

**Decision:** VISION and ADMISSION are the shared reference for contributors, reviewers and
coding agents. A change that is consistent with them is accepted by applying them; it does
not need individual sign-off. Only the items in ADMISSION §5 go to the maintainer.

**Means:** the reviewer's verdict line is the record of each decision.

---

## D-07 — Changes reach `main` only by promotion

**Accepted:** 2026-11-23

**Decision:** Work flows through three branches. Fleet PRs are squash-merged into `dev`, one
commit per PR carrying `Area:` and `Release-note:` lines. A scheduled promotion verifies a
frozen `dev` SHA with full CI and e2e and merges it into `staging` with a merge commit. The
maintainer merges `staging` into `main` through one promotion PR, optionally after a
click-through. `main` is the default branch, is never rewritten, and moves only by a
promotion PR; there is no direct push, including for hotfixes. Urgent fixes use the same path
started by hand.

**Means:** the maintainer reviews one promotion per cadence instead of every PR. ADMISSION §5
reads "the maintainer merges every promotion into `main`". Release slices (VISION §4.3) are
read from `git log`. The design and enforcement are in [docs/FLEET.md](../FLEET.md). The promotion
workflow and its cadence are tracked in issue #1873.

---

## D-08 — Focus is set by milestones; VISION is static

**Accepted:** 2026-12-01

**Decision:** The current focus is the set of started milestones. Each milestone is a GitHub
milestone and one issue in the project plan; the issue's status says whether the milestone is
started (`todo`, `in_progress`) or not (`backlog`). The maintainer starts a milestone.
`VISION.md` states the vision and does not record the current focus. The first milestone is
`00 - Make it updatable`.

**Means:** ADMISSION Gate 0 admits a change that belongs to a started milestone, a security
fix, or a fix restoring documented behaviour. Work in a milestone that is not started is
assessed and deferred (`backlog`), not built. The public record of "started" is the first
line of the milestone's GitHub description (`Status: started`); the plan issue's status
mirrors it for the maintainer and is not the record contributors rely on. This replaces D-05.

---

## D-09 — Localisation is plumbing, built first

**Accepted:** 2026-12-03

**Decision:** Localisation is plumbing (P4): almost every B2B SaaS needs it and none
differentiates on it. The API and the web app both support more than one language. The
milestone `00b - Localisation` is ordered after `00 - Make it updatable` and before
`01 - Messaging & Notifications`, so string extraction lands before the first release and
before milestones 01–05 add their user-facing text. The template ships English and a
pseudo-locale; adopters add other languages.

**Means:** ADMISSION Gate 1 lists localisation as plumbing. Once `00b - Localisation` is done,
a change that adds user-facing text without using the message catalogs fails Gate 2 and is
returned with that condition. Adding a language is a documented edit point. The
dependencies the milestone needs are approved separately (ADMISSION §5).

---

## D-10 — The designated-support listing has a fixed order and no client query

**Accepted:** 2026-12-13

**Decision:** `GET /members/support-users` deviates from CONV-API-02: it does not parse the
query with `parse_query` or apply it with `apply_query`, and it returns the whole designated
set with no pagination. The order is fixed by the server (display name, then user id, on the
name shown to the caller), so there is no client-selectable sort or filter for the query
machinery to apply. The route still returns a JSON array and sets `X-Total-Count`.

**Means:** the deviation is recorded under CONV-API-02 in
[CONVENTIONS.md](../architecture/CONVENTIONS.md) Known deviations, alongside the
conversations list, which also builds its list queries without `apply_query`.

---

## D-11 — The linked-identities listing has a fixed order and no client query

**Accepted:** 2026-12-14

**Decision:** `GET /auth/oauth/identities` deviates from CONV-API-02: it does not parse the
query with `parse_query` or apply it with `apply_query`, and it returns the caller's whole
linked set with no pagination. The order is fixed by the server (linked date, then id), so
there is no client-selectable sort or filter for the query machinery to apply. The route
still returns a JSON array and sets `X-Total-Count`. `parse_query`'s default limit would
silently truncate the list.

**Means:** the deviation is recorded under CONV-API-02 in
[CONVENTIONS.md](../architecture/CONVENTIONS.md) Known deviations, alongside the
conversations list and the designated-support listing (D-10), which have the same shape.

---

## D-12 — The notification-types listing has a fixed order and no client query

**Accepted:** 2026-12-14

**Decision:** `GET /notifications/types` deviates from CONV-API-02: it does not parse the
query with `parse_query` or apply it with `apply_query`, and it returns the whole registry
with no pagination. The order is fixed by the server (registration order), so there is no
client-selectable sort or filter for the query machinery to apply. The route still returns
a JSON array and sets `X-Total-Count`.

**Means:** the deviation is recorded under CONV-API-02 in
[CONVENTIONS.md](../architecture/CONVENTIONS.md) Known deviations, alongside the
conversations list, the designated-support listing (D-10) and the linked-identities
listing (D-11), which have the same shape.

---

## D-13 — The scheduled daily digest calls delivery code directly

**Accepted:** 2026-12-14

**Decision:** the scheduled daily digest job deviates from CONV-EVT-01: instead of
publishing a `notifications.requested` request, the job calls
`NotificationService.send_daily_digests` directly with the job session. Publishing per
recipient would create a notification row, require a workspace and resolve per-type
channels, while the digest is a global, no-row aggregate owned by delivery code and
invoked directly by the job; no row is created.

**Means:** the deviation is recorded under CONV-EVT-01 in
[CONVENTIONS.md](../architecture/CONVENTIONS.md) Known deviations.

---

## Open — not decided

### O-1 — Repository visibility

Measured 2026-12-16: `private: false`, `visibility: public`, `is_template: false`. The
repository is public, so it can be adopted and D-01 can be met. "Use this template" is
still unavailable until the template flag is set.

**Status (2026-12-16): visibility decided — public.** The template flag remains open:
setting it is a maintainer decision (ADMISSION §5, repository visibility).
