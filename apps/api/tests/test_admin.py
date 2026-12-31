"""Admin surface: superuser-only user lookup, disable, workspace list, audit, flags."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select

from src.api.crud import QuerySpec, apply_query
from src.db.session import SessionFactory
from src.models.audit import AuditLogEntry
from src.models.core import Notification
from src.models.user_profile import UserProfile
from src.models.workspace import Role, User, Workspace
from src.services.notifications import NotificationService
from tests.conftest import (
    auth_headers,
    create_workspace,
    login,
    register_user,
    register_user_with_names,
    wait_for_audit_action,
    ws_headers,
)


async def _superuser_client(app_client):
    client = app_client
    await register_user(client, "plain@example.com")
    tokens = await register_user(client, "root@example.com")  # SUPERADMIN_EMAIL
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    assert me.json()["is_superuser"] is True
    return client, tokens


async def test_admin_routes_require_superuser(app_client):
    client = app_client
    await register_user(client, "plain@example.com")
    plain = await login(client, "plain@example.com")
    for method, url in [
        ("get", "/api/v1/admin/users"),
        ("get", "/api/v1/admin/workspaces"),
        ("get", "/api/v1/admin/audit"),
    ]:
        resp = await client.request(method, url, headers=auth_headers(plain))
        assert resp.status_code == 403, (method, url, resp.text)


async def test_admin_user_lookup_and_disable(app_client):
    client, tokens = await _superuser_client(app_client)
    ws = await create_workspace(client, tokens, "Acme")

    resp = await client.get("/api/v1/admin/users?search=plain@", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    users = resp.json()
    assert any(u["email"] == "plain@example.com" for u in users)
    assert resp.headers["X-Total-Count"]
    # First-name search still returns the user (display name "Test U.").
    first = await client.get("/api/v1/admin/users?search=Test", headers=auth_headers(tokens))
    assert first.status_code == 200, first.text
    assert any(u["email"] == "plain@example.com" for u in first.json())
    # LIKE wildcards match literally: "%" appears in no email.
    wild = await client.get("/api/v1/admin/users?search=%", headers=auth_headers(tokens))
    assert wild.status_code == 200, wild.text
    assert wild.json() == []
    target = next(u for u in users if u["email"] == "plain@example.com")

    detail = await client.get(f"/api/v1/admin/users/{target['id']}", headers=auth_headers(tokens))
    assert detail.status_code == 200, detail.text
    assert detail.json()["email"] == "plain@example.com"
    assert isinstance(detail.json()["workspaces"], list)

    disable = await client.patch(
        f"/api/v1/admin/users/{target['id']}",
        json={"is_active": False},
        headers=auth_headers(tokens),
    )
    assert disable.status_code == 200, disable.text
    assert disable.json()["is_active"] is False

    # Disabled user can no longer log in.
    relogin = await client.post(
        "/api/v1/auth/login", json={"email": "plain@example.com", "password": "Password123!"}
    )
    assert relogin.status_code in (401, 403), relogin.text

    # Re-enable restores access.
    enable = await client.patch(
        f"/api/v1/admin/users/{target['id']}",
        json={"is_active": True},
        headers=auth_headers(tokens),
    )
    assert enable.status_code == 200, enable.text
    relogin2 = await client.post(
        "/api/v1/auth/login", json={"email": "plain@example.com", "password": "Password123!"}
    )
    assert relogin2.status_code == 200, relogin2.text
    assert ws["id"]


async def test_admin_user_search_by_last_name(app_client):
    client, tokens = await _superuser_client(app_client)
    await register_user_with_names(client, "zelda@example.com", "Zelda", "Marigoldzz")

    full = await client.get("/api/v1/admin/users?search=Marigoldzz", headers=auth_headers(tokens))
    assert full.status_code == 200, full.text
    assert [u["email"] for u in full.json()] == ["zelda@example.com"]

    # Partial, differently-cased fragment of the last name.
    frag = await client.get("/api/v1/admin/users?search=ARIGOLD", headers=auth_headers(tokens))
    assert frag.status_code == 200, frag.text
    assert [u["email"] for u in frag.json()] == ["zelda@example.com"]


async def test_admin_user_search_terms_and_missing_profile(app_client):
    client, tokens = await _superuser_client(app_client)
    # Two terms, one per name field (AC-4); email contains neither name.
    await register_user_with_names(client, "alderuser@example.com", "Alderzz", "Birchzz")

    two_terms = await client.get(
        "/api/v1/admin/users",
        params=[("search", "Alderzz"), ("search", "Birchzz")],
        headers=auth_headers(tokens),
    )
    assert two_terms.status_code == 200, two_terms.text
    assert [u["email"] for u in two_terms.json()] == ["alderuser@example.com"]

    excluded = await client.get(
        "/api/v1/admin/users",
        params=[("search", "Alderzz"), ("search", "zzz-no-such-term")],
        headers=auth_headers(tokens),
    )
    assert excluded.status_code == 200, excluded.text
    assert all(u["email"] != "alderuser@example.com" for u in excluded.json())

    # Email also contains the last name: one term matching several fields (AC-7).
    await register_user_with_names(client, "fernmarigoldzz@example.com", "Fern", "Marigoldzz")

    single = await client.get("/api/v1/admin/users?search=Marigoldzz", headers=auth_headers(tokens))
    assert single.status_code == 200, single.text
    assert [u["email"] for u in single.json()] == ["fernmarigoldzz@example.com"]
    assert single.headers["X-Total-Count"] == "1"

    # User with no profile row: still found once by email/display name (AC-6).
    noprof_tokens = await register_user_with_names(
        client, "noprofilezz@example.com", "NoProfFirstzz", "NoProfLastzz"
    )
    me = await client.get("/api/v1/auth/me", headers=auth_headers(noprof_tokens))
    assert me.status_code == 200, me.text
    display_name = me.json()["display_name"]
    async with SessionFactory() as session:
        await session.execute(delete(UserProfile).where(UserProfile.user_id == me.json()["id"]))
        await session.commit()

    for term in ("noprofilezz@", display_name):
        found = await client.get(
            "/api/v1/admin/users", params={"search": term}, headers=auth_headers(tokens)
        )
        assert found.status_code == 200, (term, found.text)
        assert [u["email"] for u in found.json()] == ["noprofilezz@example.com"], term
        assert found.headers["X-Total-Count"] == "1", term


async def test_admin_cannot_disable_self(app_client):
    client, tokens = await _superuser_client(app_client)
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    resp = await client.patch(
        f"/api/v1/admin/users/{me.json()['id']}",
        json={"is_active": False},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 409, resp.text


async def test_admin_workspace_list_and_flags_gate_invites(app_client):
    client, tokens = await _superuser_client(app_client)
    ws = await create_workspace(client, tokens, "Acme")

    resp = await client.get("/api/v1/admin/workspaces", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    row = next(w for w in resp.json() if w["id"] == ws["id"])
    assert row["member_count"] == 1

    flags = await client.patch(
        f"/api/v1/admin/workspaces/{ws['id']}/flags",
        json={"flags": {"invites_enabled": False}},
        headers=auth_headers(tokens),
    )
    assert flags.status_code == 200, flags.text
    assert flags.json()["flags"]["invites_enabled"] is False

    # Invitation creation now refuses.
    roles = await client.get(
        "/api/v1/roles", headers={**auth_headers(tokens), "X-Workspace-ID": ws["id"]}
    )
    role_id = next(r["id"] for r in roles.json() if r["name"] == "editor")
    invite = await client.post(
        "/api/v1/invitations",
        json={"email": "new@example.com", "role_id": role_id},
        headers={**auth_headers(tokens), "X-Workspace-ID": ws["id"]},
    )
    assert invite.status_code == 409, invite.text
    assert "disabled" in invite.text

    # Re-enable restores invites.
    await client.patch(
        f"/api/v1/admin/workspaces/{ws['id']}/flags",
        json={"flags": {"invites_enabled": True}},
        headers=auth_headers(tokens),
    )
    invite2 = await client.post(
        "/api/v1/invitations",
        json={"email": "new@example.com", "role_id": role_id},
        headers={**auth_headers(tokens), "X-Workspace-ID": ws["id"]},
    )
    assert invite2.status_code == 201, invite2.text


async def test_admin_user_update_rejects_non_bool(app_client):
    client, tokens = await _superuser_client(app_client)

    resp = await client.get("/api/v1/admin/users?search=plain@", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    target = next(u for u in resp.json() if u["email"] == "plain@example.com")

    for bad in ("yes", 1, 0):
        resp = await client.patch(
            f"/api/v1/admin/users/{target['id']}",
            json={"is_active": bad},
            headers=auth_headers(tokens),
        )
        assert resp.status_code == 422, (bad, resp.text)

    detail = await client.get(f"/api/v1/admin/users/{target['id']}", headers=auth_headers(tokens))
    assert detail.status_code == 200, detail.text
    assert detail.json()["is_active"] is True


async def test_admin_flags_reject_non_bool(app_client):
    client, tokens = await _superuser_client(app_client)
    ws = await create_workspace(client, tokens, "Acme")

    for bad in ({"invites_enabled": "yes"}, {"invites_enabled": 1}, {"invites_enabled": 0}):
        resp = await client.patch(
            f"/api/v1/admin/workspaces/{ws['id']}/flags",
            json={"flags": bad},
            headers=auth_headers(tokens),
        )
        assert resp.status_code == 422, (bad, resp.text)

    # Stored flags unchanged after rejected writes.
    ws_list = await client.get("/api/v1/admin/workspaces", headers=auth_headers(tokens))
    row = next(w for w in ws_list.json() if w["id"] == ws["id"])
    assert "invites_enabled" not in row["flags"]


async def test_admin_flags_reject_malformed_workspace_id(app_client):
    """The path param reaches db.get(Workspace, ...) — a bad id must be a 422, not a 500."""
    client, tokens = await _superuser_client(app_client)

    resp = await client.patch(
        "/api/v1/admin/workspaces/not-a-uuid/flags",
        json={"flags": {"invites_enabled": False}},
        headers=auth_headers(tokens),
    )

    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"][0]
    assert detail["type"] == "uuid_parsing", resp.text
    assert detail["loc"] == ["path", "workspace_id"], resp.text


async def test_reads_drop_the_internal_source_event_id(app_client):
    """The dedupe key stays out of both audit reads and the notification list.

    The export has its own test:
    `test_export_audit_details_drop_the_internal_source_event_id`.
    """
    client, tokens = await _superuser_client(app_client)
    headers = auth_headers(tokens)
    ws = await create_workspace(client, tokens, "Dedupe Co")
    user_id = (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]
    async with SessionFactory() as session:
        session.add(
            AuditLogEntry(
                workspace_id=ws["id"],
                resource_type="workspace",
                resource_id=ws["id"],
                action="workspace.renamed",
                details={"source_event_id": "evt-1", "name": "Renamed"},
            )
        )
        await NotificationService(session).create(
            user_id=user_id,
            workspace_id=ws["id"],
            type="test",
            title="Dedupe",
            metadata={"url": "/inbox"},
            source_event_id="evt-2",
        )
        await session.commit()

    for url in ("/api/v1/audit", "/api/v1/admin/audit"):
        resp = await client.get(url, headers=ws_headers(tokens, ws["id"]))
        assert resp.status_code == 200, (url, resp.text)
        details = [e["details"] for e in resp.json() if e["action"] == "workspace.renamed"]
        assert details == [{"name": "Renamed"}], url

    resp = await client.get("/api/v1/notifications", headers=ws_headers(tokens, ws["id"]))
    assert resp.status_code == 200, resp.text
    payloads = [n["payload"] for n in resp.json() if n["title"] == "Dedupe"]
    assert payloads == [{"url": "/inbox"}]


async def test_admin_audit_cross_workspace(app_client):
    import asyncio

    client, tokens = await _superuser_client(app_client)
    ws = await create_workspace(client, tokens, "Widget Co")

    actions: list[str] = []
    scoped = None
    for _ in range(150):
        resp = await client.get("/api/v1/admin/audit", headers=auth_headers(tokens))
        assert resp.status_code == 200, resp.text
        actions = [e["action"] for e in resp.json()]
        if "user.register" in actions and "workspace.created" in actions:
            break
        await asyncio.sleep(0.02)
    assert "user.register" in actions
    assert "workspace.created" in actions
    assert resp.headers["X-Total-Count"]

    # enriched names for readable rows
    scoped = await client.get(
        "/api/v1/admin/audit",
        params={"workspace_id": ws["id"]},
        headers=auth_headers(tokens),
    )
    assert scoped.status_code == 200, scoped.text
    assert {e["workspace_id"] for e in scoped.json()} == {ws["id"]}
    assert scoped.json()[0]["workspace_name"] == "Widget Co"

    # cross-field search: workspace name, user email, action, exact ids
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    for term in ("Widget Co", "root@", "workspace.created", me.json()["id"], ws["id"]):
        found = await client.get(
            "/api/v1/admin/audit", params={"q": term}, headers=auth_headers(tokens)
        )
        assert found.status_code == 200, (term, found.text)
        assert int(found.headers["x-total-count"]) >= 1, term
    empty = await client.get(
        "/api/v1/admin/audit", params={"q": "zzz-no-such-thing"}, headers=auth_headers(tokens)
    )
    assert empty.json() == [] and empty.headers["x-total-count"] == "0"

    # workspace-scoped search: user email, action, actor id (same ?q= contract)
    wsh = ws_headers(tokens, ws["id"])
    for term in ("root@", "workspace.created", me.json()["id"]):
        found = await client.get("/api/v1/audit", params={"q": term}, headers=wsh)
        assert found.status_code == 200, (term, found.text)
        assert int(found.headers["x-total-count"]) >= 1, term
    assert found.json()[0]["actor_email"] == "root@example.com"
    empty = await client.get("/api/v1/audit", params={"q": "zzz-no-such-thing"}, headers=wsh)
    assert empty.json() == [] and empty.headers["x-total-count"] == "0"

    # Last-name search (PC-1): user.register rows have workspace_id=None, so
    # the named actor must also create a workspace for a workspace-scoped row.
    actor_tokens = await register_user_with_names(
        client, "lastauditor@example.com", "Zorba", "Quixersonzz"
    )
    actor_ws = await create_workspace(client, actor_tokens, "Auditor Co")
    await wait_for_audit_action(actor_ws["id"], "workspace.created")

    admin_found = await client.get(
        "/api/v1/admin/audit", params={"q": "Quixersonzz"}, headers=auth_headers(tokens)
    )
    assert admin_found.status_code == 200, admin_found.text
    assert int(admin_found.headers["x-total-count"]) >= 1
    assert all(e["actor_email"] == "lastauditor@example.com" for e in admin_found.json())

    ws_found = await client.get(
        "/api/v1/audit",
        params={"q": "Quixersonzz"},
        headers=ws_headers(actor_tokens, actor_ws["id"]),
    )
    assert ws_found.status_code == 200, ws_found.text
    assert int(ws_found.headers["x-total-count"]) >= 1
    assert all(e["actor_email"] == "lastauditor@example.com" for e in ws_found.json())
    assert all(e["workspace_id"] == actor_ws["id"] for e in ws_found.json())


async def test_admin_malformed_id_404(app_client):
    # The workspace case is not here: that path param is annotated UUID, so a
    # malformed id is a 422 (test_admin_flags_reject_malformed_workspace_id).
    # 404-on-malformed only exists to avoid an existence oracle, and the admin
    # surface is superuser-only — nothing to hide from a caller who can already
    # list every workspace.
    client, tokens = await _superuser_client(app_client)
    for method, url, kwargs in [
        ("get", "/api/v1/admin/users/not-a-uuid", {}),
        ("patch", "/api/v1/admin/users/not-a-uuid", {"json": {"is_active": False}}),
    ]:
        resp = await client.request(method, url, headers=auth_headers(tokens), **kwargs)
        assert resp.status_code == 404, (method, url, resp.text)


async def test_admin_lists_default_created_desc_with_tiebreaker(app_client):
    client, tokens = await _superuser_client(app_client)
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))

    # Arrange the tie instead of hoping for it: registration and workspace
    # creation run provisioning workflows, so their rows can land seconds apart
    # and the id tiebreaker would never fire. Ids ascend in insertion order, so
    # a created_at DESC sort without the tiebreaker returns this pair as-is
    # rather than reversed.
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    tied: dict[str, list] = {
        "/api/v1/admin/users": [
            User(
                id=f"00000000-0000-4000-8000-00000000000{i}",
                email=email,
                display_name=email,
                created_at=stamp,
                updated_at=stamp,
            )
            for i, email in enumerate(("aaa@example.com", "zzz@example.com"), start=1)
        ],
        "/api/v1/admin/workspaces": [
            Workspace(
                id=f"00000000-0000-4000-8000-00000000000{i}",
                name=name,
                slug=f"tied-{i}",
                created_by_user_id=me.json()["id"],
                created_at=stamp,
                updated_at=stamp,
            )
            for i, name in enumerate(("Acme", "Globex"), start=1)
        ],
    }
    async with SessionFactory() as session:
        session.add_all(tied["/api/v1/admin/users"] + tied["/api/v1/admin/workspaces"])
        await session.commit()

    # No sort param => created_at DESC, id DESC. The tied rows share created_at,
    # so only the id term decides their order.
    for path, rows in tied.items():
        resp = await client.get(path, headers=auth_headers(tokens))
        assert resp.status_code == 200, resp.text
        ids = {r.id for r in rows}
        listed = [r for r in resp.json() if r["id"] in ids]
        assert len(listed) == len(rows), path
        assert len({r["created_at"] for r in listed}) == 1, f"{path}: no created_at tie"
        assert [r["id"] for r in listed] == sorted(ids, reverse=True), path

    # An explicit sort still overrides the server default.
    resp = await client.get(
        "/api/v1/admin/users?sort[]=email&order[]=asc", headers=auth_headers(tokens)
    )
    assert resp.status_code == 200, resp.text
    emails = [u["email"] for u in resp.json()]
    assert emails == sorted(emails), emails
    assert "aaa@example.com" in emails and "zzz@example.com" in emails


async def _seed_created_tie(client, tokens) -> list[tuple[str, dict, list[str]]]:
    """Seed users, workspaces and audit rows that all share one `created_at`.

    Arranged, not hoped for: the stamp is explicit, never `func.now()`. Ids
    ascend in insertion order, so a `created_at DESC` sort *without* the id
    tiebreaker returns the group as-is instead of reversed -- that is what makes
    the pre-fix result distinguishable from the post-fix one.

    Returns (url, headers, tied ids) for every list that reads `created_at`.
    """
    ws = await create_workspace(client, tokens, "Tie Co")
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    ids = [f"00000000-0000-4000-8000-00000000000{i}" for i in (1, 2, 3)]
    users = [
        User(
            id=i,
            email=f"tie{n}@example.com",
            display_name=f"Tie {n}",
            created_at=stamp,
            updated_at=stamp,
        )
        for n, i in enumerate(ids, start=1)
    ]
    workspaces = [
        Workspace(
            id=i,
            name=f"Tie {n}",
            slug=f"tie-{n}",
            created_by_user_id=me.json()["id"],
            created_at=stamp,
            updated_at=stamp,
        )
        for n, i in enumerate(ids, start=1)
    ]
    audit = [
        AuditLogEntry(
            id=i,
            workspace_id=ws["id"],
            actor_user_id=me.json()["id"],
            resource_type="workspace",
            resource_id=i,
            action="tie.seeded",
            details={},
            created_at=stamp,
            updated_at=stamp,
        )
        for i in ids
    ]
    async with SessionFactory() as session:
        session.add_all(users + workspaces + audit)
        await session.commit()
    return [
        ("/api/v1/admin/users", auth_headers(tokens), ids),
        ("/api/v1/admin/workspaces", auth_headers(tokens), ids),
        ("/api/v1/admin/audit", auth_headers(tokens), ids),
        ("/api/v1/audit", ws_headers(tokens, ws["id"]), ids),
    ]


def _tied_ids(rows: list[dict], ids: list[str]) -> list[str]:
    tied = set(ids)
    assert len({r["created_at"] for r in rows if r["id"] in tied}) == 1, "no created_at tie"
    return [r["id"] for r in rows if r["id"] in tied]


async def test_admin_lists_tiebreaker_on_explicit_sort(app_client):
    client, tokens = await _superuser_client(app_client)
    # The path the UI actually takes: dataProvider appends sort[]/order[] for
    # every sorter, so spec.sort_by is never empty and the default never runs.
    for url, headers, ids in await _seed_created_tie(client, tokens):
        resp = await client.get(f"{url}?sort[]=created_at&order[]=desc", headers=headers)
        assert resp.status_code == 200, (url, resp.text)
        assert _tied_ids(resp.json(), ids) == sorted(ids, reverse=True), url


async def test_admin_lists_tiebreaker_paging_across_tie(app_client):
    client, tokens = await _superuser_client(app_client)
    for url, headers, _ids in await _seed_created_tie(client, tokens):
        # limit=1 puts a page boundary inside the tie group. Walking the list
        # one row at a time must reproduce the unpaginated read exactly: no row
        # repeated, none skipped.
        full = await client.get(f"{url}?limit=100", headers=headers)
        assert full.status_code == 200, (url, full.text)
        paged: list[str] = []
        for offset in range(int(full.headers["x-total-count"])):
            page = await client.get(
                f"{url}?limit=1&offset={offset}&sort[]=created_at&order[]=desc", headers=headers
            )
            assert page.status_code == 200, (url, offset, page.text)
            assert len(page.json()) == 1, (url, offset, page.json())
            paged.extend(r["id"] for r in page.json())
        assert len(paged) == len(set(paged)), f"{url}: row repeated across pages"
        assert paged == [r["id"] for r in full.json()], url


async def test_admin_lists_tiebreaker_simple_rest_dialect(app_client):
    client, tokens = await _superuser_client(app_client)
    # `admin-users` is not in dataProvider's adminLists map, so it goes through
    # @refinedev/simple-rest and sends _sort/_order instead.
    for url, headers, ids in await _seed_created_tie(client, tokens):
        resp = await client.get(f"{url}?_sort=created_at&_order=desc", headers=headers)
        assert resp.status_code == 200, (url, resp.text)
        assert _tied_ids(resp.json(), ids) == sorted(ids, reverse=True), url


async def test_admin_lists_tiebreaker_follows_order_direction(app_client):
    client, tokens = await _superuser_client(app_client)
    for url, headers, ids in await _seed_created_tie(client, tokens):
        up = await client.get(f"{url}?sort[]=created_at&order[]=asc", headers=headers)
        down = await client.get(f"{url}?sort[]=created_at&order[]=desc", headers=headers)
        assert up.status_code == down.status_code == 200, url
        assert _tied_ids(up.json(), ids) == sorted(ids), url
        assert _tied_ids(down.json(), ids) == sorted(ids, reverse=True), url


async def test_admin_self_reenable_200(app_client):
    client, tokens = await _superuser_client(app_client)
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    resp = await client.patch(
        f"/api/v1/admin/users/{me.json()['id']}",
        json={"is_active": True},
        headers=auth_headers(tokens),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_active"] is True


def test_apply_query_default_sort_cannot_desync():
    """A multi-term default plus an `order[]`-only caller must not raise.

    `sort_by`/`sort_order` are zipped `strict=True`, so resolving each list with
    its own `or` fallback let a stray `order[]` pair with no `sort[]` and blow
    the request up with a `ValueError` -> 500.
    """
    default = (("created_at", "desc"), ("email", "asc"))
    sortable = {"created_at", "email"}

    def order_by(spec: QuerySpec) -> str:
        stmt = apply_query(
            select(User), User, spec, sortable=sortable, filterable=set(), default_sort=default
        )
        return str(stmt).split("ORDER BY", 1)[1].strip()

    want = "users.created_at DESC, users.email ASC, users.id ASC"

    assert order_by(QuerySpec()) == want, "no-sort caller must get the whole default, in order"

    # `?order[]=desc` with no `sort[]`: the default wins whole, so the client's
    # stray direction cannot flip `created_at` to ascending.
    assert order_by(QuerySpec(sort_order=["desc"])) == want


async def test_workspace_lists_tiebreaker_on_explicit_sort(app_client):
    """The tiebreaker is unconditional, so it also covers the call sites that
    pass no `default_sort` -- those only need a client-supplied sort."""
    client, tokens = await _superuser_client(app_client)
    ws = await create_workspace(client, tokens, "Tie Co")
    headers = ws_headers(tokens, ws["id"])
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))

    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    ids = [f"00000000-0000-4000-8000-00000000001{i}" for i in (1, 2, 3)]
    seeded = [
        Role(id=i, workspace_id=ws["id"], name=f"tie-role-{i}", permissions=[]) for i in ids
    ] + [
        Notification(
            id=i,
            user_id=me.json()["id"],
            workspace_id=ws["id"],
            type="workspace_invitation",
            title=f"Tie {i}",
            created_at=stamp,
            updated_at=stamp,
        )
        for i in ids
    ]
    async with SessionFactory() as session:
        session.add_all(seeded)
        await session.commit()

    for url in ("/api/v1/roles", "/api/v1/notifications"):
        resp = await client.get(f"{url}?sort[]=created_at&order[]=desc", headers=headers)
        assert resp.status_code == 200, (url, resp.text)
        # Without the `id` tiebreaker the tied ids come back in insertion order.
        assert _tied_ids(resp.json(), ids) == sorted(ids, reverse=True), url
