# Plan: Workspace default locale

Source: `specs/1951-workspace-default-locale/spec.md`.

## Approach

One nullable column, one migration, one new optional field on the existing workspace update path. No new route, no new permission.

1. **Supported list.** New module `apps/api/src/core/locales.py` holds `SUPPORTED_LOCALES = ("en", "en-XA")`. It is the one place the API lists locales (FR-008); MUN-95 derives it from the shipped catalogs.
2. **Model.** `Workspace.default_locale: Mapped[str | None] = mapped_column(String(35), nullable=True)`. 35 is the BCP 47 length that RFC 5646 §4.4.1 asks implementations to support. No server default: `NULL` is "no default".
3. **Migration.** `make db-new m="workspace default locale"` after migrating a scratch database to heads; review that it is a single `add_column` / `drop_column`. `add_column` of a nullable column needs no batch mode on SQLite; `drop_column` on SQLite ≥ 3.35 works without batch mode, and the existing `0016`–`0020` migrations show the dialect rules used here.
4. **Schema.** `WorkspaceUpdate.default_locale: str | None = None` with a `field_validator` that raises `PydanticCustomError("unsupported_locale", ...)` for a string outside the list. `None` passes (it clears).
5. **Route.** `update_workspace` passes `default_locale` to the service only when `"default_locale" in body.model_fields_set`, so an omitted field is not a clear.
6. **Service.** `WorkspaceService.update_workspace` gains a keyword `default_locale` with a module sentinel default meaning "unchanged". On a change it sets the column and adds `{"from", "to"}` to the existing `workspace.updated` audit details.
7. **Serializer.** `workspace_to_dict` adds `"default_locale": w.default_locale`. Every workspace read uses it (FR-006).

Conventions touched: CONV-DATA-01 (no id columns added), CONV-DATA-02 (model change ships with a generated migration, `make db-check`), CONV-DATA-03 (14-digit revision id from `make db-new`), CONV-DATA-05 (service commits, route maps errors), CONV-DATA-07 (`apps/api/src/models/workspace.py` is high-impact, see below), CONV-API-01 (additive field within `v1`), CONV-API-03 (`PATCH` still returns 200 and the entity), CONV-API-04 (no new error mapping in the route; 403 from `require_permission`, 422 from validation).

CONV-DATA-07: `src/models/workspace.py` is imported by 13 files (`grep -rn "models.workspace" apps/api/src`). The change adds a nullable column and touches no existing attribute, so no importer changes. Adopters' migrations: the template branch gains one revision after `0020`; a project branch that depends on `template@head` is unaffected. `.env`: no change.

## Files to change

- `apps/api/src/core/locales.py` (new) — `SUPPORTED_LOCALES`.
- `apps/api/src/models/workspace.py` — `default_locale` column.
- `apps/api/alembic/versions/<14-digit>_workspace_default_locale.py` (generated) — add/drop column.
- `apps/api/src/schemas/api.py` — `WorkspaceUpdate.default_locale` and validator.
- `apps/api/src/api/routes/workspaces.py` — pass the field when set.
- `apps/api/src/services/workspaces.py` — store and audit it.
- `apps/api/src/services/serializers.py` — return it.
- `apps/api/tests/test_workspaces.py` — tests below.
- `docs/ARCHITECTURE.md` — one line on the Workspace entity.

## Data and contract changes

- New nullable column `workspaces.default_locale VARCHAR(35)`.
- Workspace responses gain `default_locale` (`string | null`). Additive within `v1`.
- `PATCH /workspaces/{id}` accepts `default_locale`. Additive.

## Test plan

- AC-1: `make db-check` (Postgres scratch upgrade, autogenerate-empty, SQLite scratch upgrade). Plus an explicit downgrade-then-upgrade of the new revision on a scratch SQLite file and the scratch Postgres.
- AC-2: pytest — editor and viewer get 403 and the value stays; admin gets 200.
- AC-3: pytest — `"xx"`, `"de"`, `""`, `"EN"`, `1` get 422; the string cases carry `detail[0].type == "unsupported_locale"`; value unchanged.
- AC-4: pytest — new workspace reads `null`; set `en` → returned by `PATCH`, `GET /workspaces/{id}` and `GET /workspaces`; omit → unchanged; `null` → cleared; audit `workspace.updated` details carry `default_locale` from/to.
- Gate: `make api-lint`, `make api-test`, `make db-check` (from `Makefile`, as in `.github/workflows/ci.yml`). Web is untouched.

## Risks

- **R-1** The pseudo-locale tag chosen here differs from the one MUN-98 picks. Mitigation: recorded in the spec; the list is one constant.
- **R-2** A migration on `workspaces` locks the table briefly on Postgres. Adding a nullable column with no default is a metadata-only change on Postgres 11+.
- **R-3** Another template migration merges first and creates two template heads. Mitigation: `make db-check` fails; repoint `down_revision` (docs/MIGRATIONS.md).

## Rollback

Revert the PR and run `alembic downgrade` of the one revision; the column drop loses only stored defaults.
