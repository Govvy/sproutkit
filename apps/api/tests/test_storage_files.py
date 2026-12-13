"""Workspace file upload/download endpoints (#1849, T006-T016).

HTTP-level behaviour over the local storage driver (patched settings),
plus the S3-driver mint through the route's ``build_storage`` seam with
the fake S3 client from ``test_storage_s3`` (the real Garage contract
case stays gated by ``s3_contract_env`` in conftest).
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.db.session import SessionFactory
from src.models.stored_file import StoredFile
from src.settings import settings
from tests.conftest import auth_headers, create_workspace, register_user, ws_headers

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x01png-data"
PDF_BYTES = b"%PDF-1.7\npdf-data\n"


def _patch_storage(monkeypatch, tmp_path, **overrides):
    values = {
        "storage_driver": "local",
        "storage_dir": str(tmp_path / "store"),
        "storage_prefix": "",
        "storage_public_base_url": "",
        "storage_max_key_length": 1024,
        "storage_signed_url_ttl_seconds": 900,
        "storage_max_upload_bytes": 104857600,
    }
    values.update(overrides)
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


async def _owner_and_ws(client, email="files-owner@example.com"):
    owner = await register_user(client, email)
    ws = await create_workspace(client, owner)
    me = await client.get("/api/v1/auth/me", headers=auth_headers(owner))
    assert me.status_code == 200, me.text
    return owner, ws, me.json()["id"]


async def _upload(
    client, tokens, ws_id, payload=PNG_BYTES, *, ctype="image/png", filename="x.png", **kw
):
    headers = {**ws_headers(tokens, ws_id), **kw.pop("headers", {})}
    return await client.post(
        "/api/v1/storage/files",
        headers=headers,
        files={"file": (filename, payload, ctype)},
        **kw,
    )


async def _mint(client, tokens, ws_id, file_id, **kw):
    return await client.post(
        f"/api/v1/storage/files/{file_id}/download-url",
        headers=ws_headers(tokens, ws_id),
        **kw,
    )


async def _file_count(workspace_id: str) -> int:
    async with SessionFactory() as session:
        return (
            await session.execute(
                select(func.count())
                .select_from(StoredFile)
                .where(StoredFile.workspace_id == workspace_id)
            )
        ).scalar_one()


async def _add_member(client, owner_tokens, ws, email, role_name):
    headers = ws_headers(owner_tokens, ws["id"])
    roles = (await client.get("/api/v1/roles", headers=headers)).json()
    role = next(r for r in roles if r["name"] == role_name)
    invite = await client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": role["id"]},
        headers=headers,
    )
    assert invite.status_code == 201, invite.text
    user = await register_user(client, email)
    accepted = await client.post(
        "/api/v1/invitations/accept",
        params={"token": invite.json()["token"]},
        headers=auth_headers(user),
    )
    assert accepted.status_code == 200, accepted.text
    return user


async def _create_key(client, tokens, ws_id, name, permissions):
    resp = await client.post(
        "/api/v1/api-keys",
        json={"name": name, "permissions": permissions},
        headers=ws_headers(tokens, ws_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["key"]


def _key_headers(raw_key, ws_id):
    return {"Authorization": f"Bearer {raw_key}", "X-Workspace-ID": ws_id}


def _assert_error(resp, status, code):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert body["code"] == code, body
    assert "detail" in body
    return body


# ------------------------------------------------------------------ T006


async def test_http_upload_png_201_fields_and_stored_bytes(app_client, tmp_path, monkeypatch):
    from src.storage.factory import build_storage

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, user_id = await _owner_and_ws(app_client)
    resp = await _upload(app_client, owner, ws["id"])
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert set(body) == {
        "id",
        "key",
        "status",
        "size",
        "content_type",
        "sha256",
        "workspace_id",
        "owner_type",
        "owner_id",
        "created_by_user_id",
        "created_at",
        "updated_at",
    }
    assert body["status"] == "ready"
    assert body["content_type"] == "image/png"
    assert body["size"] == len(PNG_BYTES)
    assert body["sha256"] == hashlib.sha256(PNG_BYTES).hexdigest()
    assert body["workspace_id"] == ws["id"]
    assert body["owner_type"] is None and body["owner_id"] is None
    assert body["created_by_user_id"] == user_id
    assert body["created_at"] and body["updated_at"]
    assert body["key"].startswith(f"{ws['id']}/")
    adapter = build_storage()
    stored = b"".join([c async for c in adapter.get(body["key"])])
    assert stored == PNG_BYTES


@pytest.mark.parametrize(
    "ctype,filename",
    [
        ("image/png", "x.png"),
        ("application/octet-stream", "x.png"),
        ("image/png", "misleading.pdf"),
    ],
)
async def test_http_upload_declared_variants_still_sniff_png(
    app_client, tmp_path, monkeypatch, ctype, filename
):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "declared@example.com")
    resp = await _upload(app_client, owner, ws["id"], ctype=ctype, filename=filename)
    assert resp.status_code == 201, resp.text
    assert resp.json()["content_type"] == "image/png"


async def test_http_upload_pdf_declared_png_is_415(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "mismatch@example.com")
    resp = await _upload(app_client, owner, ws["id"], PDF_BYTES, ctype="image/png")
    _assert_error(resp, 415, "file_type_not_allowed")
    assert await _file_count(ws["id"]) == 0


async def test_http_upload_empty_file_part_is_415(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "empty@example.com")
    resp = await _upload(app_client, owner, ws["id"], b"", ctype="image/png")
    _assert_error(resp, 415, "file_type_not_allowed")
    assert await _file_count(ws["id"]) == 0


async def test_http_upload_missing_file_field_is_422(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "missing@example.com")
    resp = await app_client.post(
        "/api/v1/storage/files",
        headers=ws_headers(owner, ws["id"]),
        files={"other": ("x.png", PNG_BYTES, "image/png")},
    )
    _assert_error(resp, 422, "validation_error")
    assert await _file_count(ws["id"]) == 0


async def test_http_upload_malformed_multipart_is_400_bad_request(
    app_client, tmp_path, monkeypatch
):
    # F3: under the locked FastAPI/Starlette versions a malformed multipart
    # body surfaces as 400 bad_request, not 422 (probed by plan-check).
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "malformed@example.com")
    resp = await app_client.post(
        "/api/v1/storage/files",
        headers={
            **ws_headers(owner, ws["id"]),
            "Content-Type": "multipart/form-data; boundary=----nope",
        },
        content=b"this is not a multipart body at all",
    )
    _assert_error(resp, 400, "bad_request")


# ------------------------------------------------------------------ T007


async def test_upload_and_mint_unauthenticated_401(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "unauth@example.com")
    headers = {"X-Workspace-ID": ws["id"]}
    resp = await app_client.post(
        "/api/v1/storage/files",
        headers=headers,
        files={"file": ("x.png", PNG_BYTES, "image/png")},
    )
    assert resp.status_code == 401, resp.text
    resp = await app_client.post(
        f"/api/v1/storage/files/{uuid.uuid4()}/download-url", headers=headers, json={}
    )
    assert resp.status_code == 401, resp.text


async def test_non_member_and_suspended_member_403_not_a_member(app_client, tmp_path, monkeypatch):
    from src.models.workspace import WorkspaceMember

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "nm-owner@example.com")
    outsider = await register_user(app_client, "outsider@example.com")
    resp = await _upload(app_client, outsider, ws["id"])
    _assert_error(resp, 403, "not_a_member")

    member = await _add_member(app_client, owner, ws, "suspended@example.com", "editor")
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(member))
    member_user_id = me.json()["id"]
    async with SessionFactory() as session:
        row = (
            await session.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == ws["id"],
                    WorkspaceMember.user_id == member_user_id,
                )
            )
        ).scalar_one()
        row.status = "suspended"
        await session.commit()
    resp = await _upload(app_client, member, ws["id"])
    _assert_error(resp, 403, "not_a_member")


async def test_custom_role_without_file_permissions_403(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "custom-owner@example.com")
    headers = ws_headers(owner, ws["id"])
    role = await app_client.post(
        "/api/v1/roles",
        json={"name": "no-files", "permissions": ["workspace:read", "message:read"]},
        headers=headers,
    )
    assert role.status_code == 201, role.text
    invite = await app_client.post(
        "/api/v1/invitations",
        json={"email": "nofiles@example.com", "role_id": role.json()["id"]},
        headers=headers,
    )
    assert invite.status_code == 201, invite.text
    member = await register_user(app_client, "nofiles@example.com")
    accepted = await app_client.post(
        "/api/v1/invitations/accept",
        params={"token": invite.json()["token"]},
        headers=auth_headers(member),
    )
    assert accepted.status_code == 200, accepted.text

    uploaded = await _upload(app_client, owner, ws["id"])
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["id"]

    resp = await _upload(app_client, member, ws["id"])
    _assert_error(resp, 403, "permission_missing")
    resp = await _mint(app_client, member, ws["id"], file_id, json={})
    _assert_error(resp, 403, "permission_missing")


async def test_editor_and_viewer_can_upload_and_mint(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "ev-owner@example.com")
    for role_name in ("editor", "viewer"):
        member = await _add_member(
            app_client, owner, ws, f"{role_name}-member@example.com", role_name
        )
        resp = await _upload(app_client, member, ws["id"])
        assert resp.status_code == 201, (role_name, resp.text)
        mint = await _mint(app_client, member, ws["id"], resp.json()["id"], json={})
        assert mint.status_code == 200, (role_name, mint.text)
        assert mint.json()["url"]


async def test_api_key_judged_by_own_permissions(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "key-owner@example.com")
    other_ws = await create_workspace(app_client, owner, name="Second")

    # Owner's role has file:create via "*", but the key's own list does not.
    weak = await _create_key(app_client, owner, ws["id"], "weak", ["workspace:read"])
    resp = await app_client.post(
        "/api/v1/storage/files",
        headers=_key_headers(weak, ws["id"]),
        files={"file": ("x.png", PNG_BYTES, "image/png")},
    )
    _assert_error(resp, 403, "permission_missing")

    strong = await _create_key(app_client, owner, ws["id"], "strong", ["file:create", "file:read"])
    resp = await app_client.post(
        "/api/v1/storage/files",
        headers=_key_headers(strong, ws["id"]),
        files={"file": ("x.png", PNG_BYTES, "image/png")},
    )
    assert resp.status_code == 201, resp.text
    mint = await app_client.post(
        f"/api/v1/storage/files/{resp.json()['id']}/download-url",
        headers=_key_headers(strong, ws["id"]),
        json={},
    )
    assert mint.status_code == 200, mint.text

    # A key minted for ws_a does not act in another workspace.
    resp = await app_client.post(
        "/api/v1/storage/files",
        headers=_key_headers(strong, other_ws["id"]),
        files={"file": ("x.png", PNG_BYTES, "image/png")},
    )
    _assert_error(resp, 403, "api_key_wrong_workspace")


# ------------------------------------------------------------------ T008


async def test_client_supplied_policy_fields_have_no_effect(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path, storage_max_upload_bytes=16)
    owner, ws, _ = await _owner_and_ws(app_client, "policy-client@example.com")
    # Undetectable bytes stay rejected despite purported allowlist fields.
    resp = await _upload(
        app_client,
        owner,
        ws["id"],
        b"\x00\xff not sniffable",
        ctype="application/octet-stream",
        data={
            "allowed_content_types": "application/octet-stream",
            "max_bytes": "999999999",
            "workspace_id": str(uuid.uuid4()),
            "owner_type": "message",
            "owner_id": str(uuid.uuid4()),
        },
        headers={"X-Max-Upload-Bytes": "999999999", "X-Allowed-Content-Types": "*"},
    )
    _assert_error(resp, 415, "file_type_not_allowed")

    # Over the (lowered) ceiling stays rejected despite purported limit fields.
    resp = await _upload(
        app_client,
        owner,
        ws["id"],
        PNG_BYTES + b"x" * 16,
        data={"max_bytes": "999999999", "storage_max_upload_bytes": "999999999"},
    )
    _assert_error(resp, 413, "file_too_large")
    assert await _file_count(ws["id"]) == 0


# ------------------------------------------------------------------ T009


async def test_ceiling_boundary_and_content_length_guard(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path, storage_max_upload_bytes=16)
    owner, ws, _ = await _owner_and_ws(app_client, "ceiling@example.com")
    exact = b"\x89PNG\r\n\x1a\n" + b"x" * 8
    resp = await _upload(app_client, owner, ws["id"], exact)
    assert resp.status_code == 201, resp.text

    resp = await _upload(app_client, owner, ws["id"], exact + b"y")
    _assert_error(resp, 413, "file_too_large")  # F4: middleware/service envelope
    assert await _file_count(ws["id"]) == 1

    # Content-Length guard: patched allowance 0 and the small ceiling make
    # any normal multipart body exceed the pre-parse limit (F4 envelope).
    monkeypatch.setattr("src.main.MULTIPART_OVERHEAD_ALLOWANCE_BYTES", 0)
    resp = await _upload(app_client, owner, ws["id"], PNG_BYTES)
    body = _assert_error(resp, 413, "file_too_large")
    assert set(body) == {"detail", "code"}
    assert await _file_count(ws["id"]) == 1


async def test_nonpositive_ceiling_skips_body_limit_guard_to_503(app_client, tmp_path, monkeypatch):
    # app_client is an ASGI transport client (see conftest), mirroring the
    # reviewer's probe. A 2 MiB body exceeds the collapsed <=1 MiB guard
    # limit, so a 503 here proves the guard was skipped and the documented
    # downstream mapping (docs/API_ERRORS.md) applied instead of 413.
    _patch_storage(monkeypatch, tmp_path, storage_max_upload_bytes=0)
    owner, ws, _ = await _owner_and_ws(app_client, "ceiling-nonpositive@example.com")
    big = PNG_BYTES + b"x" * (2 * 1024 * 1024)

    resp = await _upload(app_client, owner, ws["id"], big)
    _assert_error(resp, 503, "storage_unavailable")

    monkeypatch.setattr(settings, "storage_max_upload_bytes", -5)
    resp = await _upload(app_client, owner, ws["id"], big)
    _assert_error(resp, 503, "storage_unavailable")
    assert await _file_count(ws["id"]) == 0


# ------------------------------------------------------------------ T010


async def _upload_ready(app_client, owner, ws_id, data=PNG_BYTES):
    resp = await _upload(app_client, owner, ws_id, data)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_mint_absent_other_workspace_pending_malformed(app_client, tmp_path, monkeypatch):
    from src.services.stored_files import StoredFileService
    from src.storage.factory import build_storage

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, user_id = await _owner_and_ws(app_client, "mint-owner@example.com")
    other_ws = await create_workspace(app_client, owner, name="Other WS")
    record = await _upload_ready(app_client, owner, ws["id"])

    # Nonexistent and malformed ids answer identically (F5).
    resp = await _mint(app_client, owner, ws["id"], str(uuid.uuid4()), json={})
    _assert_error(resp, 404, "stored_file_not_found")
    assert "url" not in resp.json()
    resp = await _mint(app_client, owner, ws["id"], "not-a-uuid", json={})
    _assert_error(resp, 404, "stored_file_not_found")

    # Another workspace's id is absent there; the record/object are untouched.
    resp = await _mint(app_client, owner, other_ws["id"], record["id"], json={})
    _assert_error(resp, 404, "stored_file_not_found")
    assert await _file_count(ws["id"]) == 1
    ok = await _mint(app_client, owner, ws["id"], record["id"], json={})
    assert ok.status_code == 200, ok.text

    # A pending record mints as absent even in its own workspace.
    async with SessionFactory() as session:
        pending = await StoredFileService(session, None, build_storage()).register_file(
            workspace_id=ws["id"],
            key=f"{ws['id']}/pending.png",
            actor_user_id=user_id,
        )
    resp = await _mint(app_client, owner, ws["id"], pending.id, json={})
    _assert_error(resp, 404, "stored_file_not_found")


async def test_mint_ready_record_with_object_removed_is_storage_not_found(
    app_client, tmp_path, monkeypatch
):
    from src.storage.factory import build_storage

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "gone-owner@example.com")
    record = await _upload_ready(app_client, owner, ws["id"])
    await build_storage().delete(record["key"])
    resp = await _mint(app_client, owner, ws["id"], record["id"], json={})
    _assert_error(resp, 404, "storage_not_found")
    assert "url" not in resp.json()


# ------------------------------------------------------------------ T011


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


async def test_mint_ttl_default_bounds_and_expires_at(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "ttl-owner@example.com")
    record = await _upload_ready(app_client, owner, ws["id"])

    before = datetime.now(UTC)
    resp = await _mint(app_client, owner, ws["id"], record["id"], json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["expires_in_seconds"] == 900
    expires_at = _parse_iso(body["expires_at"])
    assert before + timedelta(seconds=899) <= expires_at <= before + timedelta(seconds=902)

    for ttl in (1, 3600):
        resp = await _mint(
            app_client, owner, ws["id"], record["id"], json={"expires_in_seconds": ttl}
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["expires_in_seconds"] == ttl

    for ttl in (0, 3601):
        resp = await _mint(
            app_client, owner, ws["id"], record["id"], json={"expires_in_seconds": ttl}
        )
        _assert_error(resp, 422, "validation_error")
        assert "url" not in resp.json()

    # The signed-TTL setting is the default when no lifetime is requested.
    _patch_storage(monkeypatch, tmp_path, storage_signed_url_ttl_seconds=42)
    resp = await _mint(app_client, owner, ws["id"], record["id"], json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["expires_in_seconds"] == 42


# ------------------------------------------------------------------ T012


async def test_minted_local_url_round_trip_and_expiry(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "roundtrip@example.com")
    record = await _upload_ready(app_client, owner, ws["id"])
    mint = await _mint(app_client, owner, ws["id"], record["id"], json={})
    assert mint.status_code == 200, mint.text
    url = mint.json()["url"]
    fetched = await app_client.get(url)  # no credentials on the fetch
    assert fetched.status_code == 200, fetched.text
    assert fetched.content == PNG_BYTES
    assert fetched.headers["content-type"].startswith("image/png")

    short = await _mint(app_client, owner, ws["id"], record["id"], json={"expires_in_seconds": 1})
    assert short.status_code == 200, short.text
    await asyncio.sleep(1.2)
    expired = await app_client.get(short.json()["url"])
    _assert_error(expired, 403, "storage_url_invalid")


async def test_preexisting_adapter_token_still_downloads(app_client, tmp_path, monkeypatch):
    # AC-11: tokens minted by the adapter directly (pre-#1849) keep working.
    from src.storage.factory import build_storage

    _patch_storage(monkeypatch, tmp_path)
    adapter = build_storage()
    await adapter.put("legacy/doc.pdf", PDF_BYTES, content_type="application/pdf")
    url = await adapter.signed_url("legacy/doc.pdf")
    resp = await app_client.get(url)
    assert resp.status_code == 200, resp.text
    assert resp.content == PDF_BYTES


# ------------------------------------------------------------------ T013


async def test_s3_driver_mint_via_route_build_storage_seam(app_client, monkeypatch):
    from tests.test_storage_s3 import FakeS3Client, make_adapter

    fake = FakeS3Client()
    adapter = make_adapter(fake)
    monkeypatch.setattr("src.api.routes.storage.build_storage", lambda: adapter)

    owner, ws, _ = await _owner_and_ws(app_client, "s3-owner@example.com")
    resp = await _upload(app_client, owner, ws["id"])
    assert resp.status_code == 201, resp.text
    assert resp.json()["content_type"] == "image/png"

    mint = await _mint(app_client, owner, ws["id"], resp.json()["id"], json={})
    assert mint.status_code == 200, mint.text
    url = mint.json()["url"]
    assert url.startswith("https://fake-s3.example/")
    assert "/storage/download" not in url
    assert fake.presign_calls, "expected a presigned GET"
    call = fake.presign_calls[-1]
    assert call["method"] == "get_object"
    assert call["ExpiresIn"] == 900


# ------------------------------------------------------------------ T014


async def test_download_name_sanitization_both_drivers(app_client, tmp_path, monkeypatch):
    from tests.test_storage_s3 import FakeS3Client, make_adapter

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "names-owner@example.com")
    record = await _upload_ready(app_client, owner, ws["id"])
    nasty = 'a/b\\c"d\r\ne\x01f.pdf'

    mint = await _mint(app_client, owner, ws["id"], record["id"], json={"download_name": nasty})
    assert mint.status_code == 200, mint.text
    fetched = await app_client.get(mint.json()["url"])
    assert fetched.status_code == 200, fetched.text
    disposition = fetched.headers["content-disposition"]
    filename = disposition.split('filename="', 1)[1].rsplit('"', 1)[0]
    assert filename == "a_b_c_d__e_f.pdf"
    for bad in ("/", "\\", "\r", "\n", "\x01"):
        assert bad not in filename

    # Non-latin-1 characters become "_" so the local fetch route can build
    # the Content-Disposition header (R1); latin-1 characters stay.
    mint = await _mint(
        app_client, owner, ws["id"], record["id"], json={"download_name": "文件.pdf"}
    )
    assert mint.status_code == 200, mint.text
    fetched = await app_client.get(mint.json()["url"])
    assert fetched.status_code == 200, fetched.text
    disposition = fetched.headers["content-disposition"]
    disposition.encode("latin-1")
    assert disposition == 'attachment; filename="__.pdf"'

    mint = await _mint(
        app_client, owner, ws["id"], record["id"], json={"download_name": "café-文件.pdf"}
    )
    assert mint.status_code == 200, mint.text
    fetched = await app_client.get(mint.json()["url"])
    assert fetched.status_code == 200, fetched.text
    disposition = fetched.headers["content-disposition"]
    disposition.encode("latin-1")
    assert disposition == 'attachment; filename="café-__.pdf"'

    # Fallback is the storage key's final segment.
    mint = await _mint(app_client, owner, ws["id"], record["id"], json={})
    assert mint.status_code == 200, mint.text
    fetched = await app_client.get(mint.json()["url"])
    assert fetched.headers["content-disposition"] == (
        f'attachment; filename="{record["key"].rsplit("/", 1)[-1]}"'
    )

    # Over-long names are refused at mint with no address.
    resp = await _mint(app_client, owner, ws["id"], record["id"], json={"download_name": "x" * 256})
    _assert_error(resp, 422, "validation_error")
    assert "url" not in resp.json()

    # The same sanitized name reaches the S3 presign parameters.
    fake = FakeS3Client()
    monkeypatch.setattr("src.api.routes.storage.build_storage", lambda: make_adapter(fake))
    record2 = await _upload_ready(app_client, owner, ws["id"])
    mint = await _mint(app_client, owner, ws["id"], record2["id"], json={"download_name": nasty})
    assert mint.status_code == 200, mint.text
    disposition = fake.presign_calls[-1]["Params"]["ResponseContentDisposition"]
    assert disposition == 'attachment; filename="a_b_c_d__e_f.pdf"'

    # The same unicode name is sanitized identically on the S3 presign path.
    mint = await _mint(
        app_client, owner, ws["id"], record2["id"], json={"download_name": "文件.pdf"}
    )
    assert mint.status_code == 200, mint.text
    disposition = fake.presign_calls[-1]["Params"]["ResponseContentDisposition"]
    assert disposition == 'attachment; filename="__.pdf"'

    mint = await _mint(
        app_client, owner, ws["id"], record2["id"], json={"download_name": "café-文件.pdf"}
    )
    assert mint.status_code == 200, mint.text
    disposition = fake.presign_calls[-1]["Params"]["ResponseContentDisposition"]
    assert disposition == 'attachment; filename="café-__.pdf"'


# ------------------------------------------------------------------ T015


class _HangingStorage:
    async def ready(self) -> bool:
        await asyncio.sleep(30)
        return True


async def test_readyz_storage_ready_states(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    resp = await app_client.get("/api/v1/readyz")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["storage_ready"] is True
    assert "event_bus" in body and "ws_sessions" in body

    resp = await app_client.get("/api/v1/healthz")
    assert resp.status_code == 200, resp.text

    # Unbuildable backend: 503 not_ready, other fields intact, no leak.
    _patch_storage(monkeypatch, tmp_path, storage_driver="carrier-pigeon")
    resp = await app_client.get("/api/v1/readyz")
    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["status"] == "not_ready"
    assert body["storage_ready"] is False
    assert "event_bus" in body and "ws_sessions" in body
    assert "carrier-pigeon" not in resp.text

    # Hanging backend: bounded by the module timeout constant.
    monkeypatch.setattr("src.api.routes.meta.build_storage", lambda: _HangingStorage())
    monkeypatch.setattr("src.api.routes.meta.READYZ_STORAGE_TIMEOUT_SECONDS", 0.05)
    resp = await app_client.get("/api/v1/readyz")
    assert resp.status_code == 503, resp.text
    assert resp.json()["storage_ready"] is False

    resp = await app_client.get("/api/v1/healthz")
    assert resp.status_code == 200, resp.text


# ------------------------------------------------------------------ T016


async def test_storage_failure_on_upload_and_mint_is_503(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "fail-owner@example.com")

    def _boom():
        raise ValueError("boom-secret-detail")

    monkeypatch.setattr("src.api.routes.storage.build_storage", _boom)
    resp = await _upload(app_client, owner, ws["id"])
    _assert_error(resp, 503, "storage_unavailable")
    assert "boom-secret-detail" not in resp.text
    assert await _file_count(ws["id"]) == 0

    resp = await _mint(app_client, owner, ws["id"], str(uuid.uuid4()), json={})
    _assert_error(resp, 503, "storage_unavailable")

    monkeypatch.undo()
    _patch_storage(monkeypatch, tmp_path)
    record = await _upload_ready(app_client, owner, ws["id"])
    monkeypatch.setattr("src.api.routes.storage.build_storage", _boom)
    resp = await _mint(app_client, owner, ws["id"], record["id"], json={})
    _assert_error(resp, 503, "storage_unavailable")
    assert "url" not in resp.json()
    assert await _file_count(ws["id"]) == 1


# ------------------------------------------------------------------ #1850 attachments

ZIP_BYTES = b"PK\x03\x04\x00\x00zip-data"


async def _me_id(client, tokens) -> str:
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


async def _open_conv(client, tokens, ws_id, participant_ids):
    resp = await client.post(
        "/api/v1/conversations",
        json={
            "title": "Attachments",
            "participant_user_ids": participant_ids,
            "initial_message": "hello",
        },
        headers=ws_headers(tokens, ws_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _send(client, tokens, ws_id, conv_id, **payload):
    payload.setdefault("body", "see attachment")
    return await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json=payload,
        headers=ws_headers(tokens, ws_id),
    )


async def _list_msgs(client, tokens, ws_id, conv_id):
    resp = await client.get(
        f"/api/v1/conversations/{conv_id}/messages", headers=ws_headers(tokens, ws_id)
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _snapshot(ws_id, conv_id, file_ids):
    from src.models.conversation import Conversation, ConversationParticipant, Message

    async with SessionFactory() as session:
        conv = await session.get(Conversation, conv_id)
        participants = sorted(
            r[0]
            for r in (
                await session.execute(
                    select(ConversationParticipant.participant_id).where(
                        ConversationParticipant.conversation_id == conv_id
                    )
                )
            ).all()
        )
        count = (
            await session.execute(
                select(func.count()).select_from(Message).where(Message.conversation_id == conv_id)
            )
        ).scalar_one()
        owners = {}
        for fid in file_ids:
            row = await session.get(StoredFile, fid) if fid != "not-a-uuid" else None
            owners[fid] = None if row is None else (row.owner_type, row.owner_id)
        return {
            "preview": conv.last_message_preview if conv else None,
            "last_message_at": str(conv.last_message_at) if conv else None,
            "participants": participants,
            "message_count": count,
            "owners": owners,
        }


async def _add_custom_member(client, owner, ws, email, permissions):
    headers = ws_headers(owner, ws["id"])
    role = await client.post(
        "/api/v1/roles",
        json={"name": f"custom-{email}", "permissions": permissions},
        headers=headers,
    )
    assert role.status_code == 201, role.text
    invite = await client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": role.json()["id"]},
        headers=headers,
    )
    assert invite.status_code == 201, invite.text
    tokens = await register_user(client, email)
    accepted = await client.post(
        "/api/v1/invitations/accept",
        params={"token": invite.json()["token"]},
        headers=auth_headers(tokens),
    )
    assert accepted.status_code == 200, accepted.text
    return tokens


async def test_message_attachment_happy_path_upload_send_mint_download(
    app_client, tmp_path, monkeypatch
):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, owner_id = await _owner_and_ws(app_client, "att-owner@example.com")
    member = await _add_member(app_client, owner, ws, "att-member@example.com", "editor")
    conv = await _open_conv(app_client, owner, ws["id"], [await _me_id(app_client, member)])

    uploaded = await _upload(app_client, owner, ws["id"])
    assert uploaded.status_code == 201, uploaded.text
    record = uploaded.json()
    count_before = await _file_count(ws["id"])

    sent = await _send(app_client, owner, ws["id"], conv["id"], attachment_file_ids=[record["id"]])
    assert sent.status_code == 201, sent.text
    msg = sent.json()
    assert msg["attachments"] == [
        {
            "id": record["id"],
            "size": record["size"],
            "content_type": "image/png",
            "sha256": hashlib.sha256(PNG_BYTES).hexdigest(),
        }
    ]
    assert set(msg["attachments"][0]) == {"id", "size", "content_type", "sha256"}
    assert await _file_count(ws["id"]) == count_before
    async with SessionFactory() as session:
        row = await session.get(StoredFile, record["id"])
        assert (row.owner_type, row.owner_id) == ("message", msg["id"])

    mint = await _mint(app_client, member, ws["id"], record["id"], json={})
    assert mint.status_code == 200, mint.text
    fetched = await app_client.get(mint.json()["url"])
    assert fetched.status_code == 200, fetched.text
    assert fetched.content == PNG_BYTES
    assert fetched.headers["content-type"].startswith("image/png")


async def test_message_attachment_failed_sends_are_atomic(app_client, tmp_path, monkeypatch):
    from src.services.stored_files import StoredFileService
    from src.storage.factory import build_storage

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, owner_id = await _owner_and_ws(app_client, "atomic-owner@example.com")
    member = await _add_member(app_client, owner, ws, "atomic-member@example.com", "editor")
    member_id = await _me_id(app_client, member)
    mentioned = await _add_member(app_client, owner, ws, "atomic-mentioned@example.com", "editor")
    mentioned_id = await _me_id(app_client, mentioned)
    other_ws = await create_workspace(app_client, owner, name="Atomic Other")
    conv = await _open_conv(app_client, owner, ws["id"], [member_id])

    bound_rec = (await _upload(app_client, owner, ws["id"])).json()
    bound_send = await _send(
        app_client, owner, ws["id"], conv["id"], attachment_file_ids=[bound_rec["id"]]
    )
    assert bound_send.status_code == 201, bound_send.text

    foreign = (await _upload(app_client, owner, other_ws["id"])).json()
    async with SessionFactory() as session:
        pending = await StoredFileService(session, None, build_storage()).register_file(
            workspace_id=ws["id"], key=f"{ws['id']}/atomic-pending.png", actor_user_id=owner_id
        )
    other_user = (await _upload(app_client, member, ws["id"])).json()
    zip_rec_resp = await _upload(
        app_client, owner, ws["id"], ZIP_BYTES, ctype="application/zip", filename="x.zip"
    )
    assert zip_rec_resp.status_code == 201, zip_rec_resp.text
    zip_rec = zip_rec_resp.json()
    collapse_rec = (await _upload(app_client, owner, ws["id"])).json()

    tracked = [
        bound_rec["id"],
        foreign["id"],
        pending.id,
        other_user["id"],
        zip_rec["id"],
        collapse_rec["id"],
    ]
    cases = [
        ("nonexistent", [str(uuid.uuid4())], 404, "stored_file_not_found"),
        ("malformed", ["not-a-uuid"], 404, "stored_file_not_found"),
        ("foreign-workspace", [foreign["id"]], 404, "stored_file_not_found"),
        ("pending", [pending.id], 404, "stored_file_not_found"),
        ("other-user", [other_user["id"]], 404, "stored_file_not_found"),
        ("already-bound", [bound_rec["id"]], 409, "stored_file_conflict"),
        ("zip", [zip_rec["id"]], 415, "file_type_not_allowed"),
    ]
    for label, ids, status, code in cases:
        before = await _snapshot(ws["id"], conv["id"], tracked)
        resp = await _send(
            app_client,
            owner,
            ws["id"],
            conv["id"],
            attachment_file_ids=ids,
            mentioned_user_ids=[mentioned_id],
        )
        _assert_error(resp, status, code)
        assert await _snapshot(ws["id"], conv["id"], tracked) == before, label

    # 11 distinct references -> 422, nothing stored (schema raw count).
    before = await _snapshot(ws["id"], conv["id"], tracked)
    resp = await _send(
        app_client,
        owner,
        ws["id"],
        conv["id"],
        attachment_file_ids=[str(uuid.uuid4()) for _ in range(11)],
        mentioned_user_ids=[mentioned_id],
    )
    _assert_error(resp, 422, "validation_error")
    assert await _snapshot(ws["id"], conv["id"], tracked) == before

    # PC-02: 11 submitted refs collapsing to 1 distinct -> still 422 (raw count).
    resp = await _send(
        app_client,
        owner,
        ws["id"],
        conv["id"],
        attachment_file_ids=[collapse_rec["id"]] * 11,
        mentioned_user_ids=[mentioned_id],
    )
    _assert_error(resp, 422, "validation_error")
    assert await _snapshot(ws["id"], conv["id"], tracked) == before

    # ZIP remains an ordinary unowned generic file, still generically mintable.
    mint = await _mint(app_client, owner, ws["id"], zip_rec["id"], json={})
    assert mint.status_code == 200, mint.text

    # Duplicate id twice in one send -> exactly one attachment/binding.
    dup = (await _upload(app_client, owner, ws["id"])).json()
    sent = await _send(
        app_client,
        owner,
        ws["id"],
        conv["id"],
        attachment_file_ids=[dup["id"], dup["id"]],
        mentioned_user_ids=[mentioned_id],
    )
    assert sent.status_code == 201, sent.text
    assert [a["id"] for a in sent.json()["attachments"]] == [dup["id"]]
    async with SessionFactory() as session:
        row = await session.get(StoredFile, dup["id"])
        assert (row.owner_type, row.owner_id) == ("message", sent.json()["id"])


async def test_message_attachment_mint_matrix_participants(app_client, tmp_path, monkeypatch):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "mintmtx-owner@example.com")
    member = await _add_member(app_client, owner, ws, "mintmtx-member@example.com", "editor")
    outsider = await _add_member(app_client, owner, ws, "mintmtx-out@example.com", "editor")
    conv = await _open_conv(app_client, owner, ws["id"], [await _me_id(app_client, member)])
    record = (await _upload(app_client, owner, ws["id"])).json()
    sent = await _send(app_client, owner, ws["id"], conv["id"], attachment_file_ids=[record["id"]])
    assert sent.status_code == 201, sent.text

    mint = await _mint(app_client, member, ws["id"], record["id"], json={})
    assert mint.status_code == 200, mint.text
    fetched = await app_client.get(mint.json()["url"])
    assert fetched.content == PNG_BYTES

    before = await _snapshot(ws["id"], conv["id"], [record["id"]])
    resp = await _mint(app_client, outsider, ws["id"], record["id"], json={})
    _assert_error(resp, 404, "stored_file_not_found")
    assert await _snapshot(ws["id"], conv["id"], [record["id"]]) == before


async def test_message_attachment_mint_no_file_read_and_pc01_intersection(
    app_client, tmp_path, monkeypatch
):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "pc01-owner@example.com")
    perms = ["workspace:read", "message:read"]
    participant = await _add_custom_member(
        app_client, owner, ws, "pc01-participant@example.com", perms
    )
    non_participant_no_read = await _add_custom_member(
        app_client, owner, ws, "pc01-nonparticipant@example.com", perms
    )
    non_participant_editor = await _add_member(
        app_client, owner, ws, "pc01-editor-out@example.com", "editor"
    )
    conv = await _open_conv(app_client, owner, ws["id"], [await _me_id(app_client, participant)])
    record = (await _upload(app_client, owner, ws["id"])).json()
    sent = await _send(app_client, owner, ws["id"], conv["id"], attachment_file_ids=[record["id"]])
    assert sent.status_code == 201, sent.text

    # Participant without file:read: permission refusal, but metadata readable.
    resp = await _mint(app_client, participant, ws["id"], record["id"], json={})
    _assert_error(resp, 403, "permission_missing")
    msgs = await _list_msgs(app_client, participant, ws["id"], conv["id"])
    sent_msg = next(m for m in msgs if m["body"] == "see attachment")
    assert sent_msg["attachments"] == [
        {
            "id": record["id"],
            "size": record["size"],
            "content_type": "image/png",
            "sha256": record["sha256"],
        }
    ]

    # PC-01: same-workspace non-participant WITHOUT file:read -> 403 (permission-first).
    resp = await _mint(app_client, non_participant_no_read, ws["id"], record["id"], json={})
    _assert_error(resp, 403, "permission_missing")
    # Same-workspace non-participant WITH file:read -> 404 absent.
    resp = await _mint(app_client, non_participant_editor, ws["id"], record["id"], json={})
    _assert_error(resp, 404, "stored_file_not_found")


async def test_message_attachment_mint_mentioned_and_removed_sender(
    app_client, tmp_path, monkeypatch
):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, owner_id = await _owner_and_ws(app_client, "removed-owner@example.com")
    sender = await _add_member(app_client, owner, ws, "removed-sender@example.com", "editor")
    keeper = await _add_member(app_client, owner, ws, "removed-keeper@example.com", "editor")
    mentioned = await _add_member(app_client, owner, ws, "removed-mentioned@example.com", "editor")
    sender_id = await _me_id(app_client, sender)
    keeper_id = await _me_id(app_client, keeper)
    mentioned_id = await _me_id(app_client, mentioned)
    conv = await _open_conv(app_client, owner, ws["id"], [sender_id, keeper_id])

    record = (await _upload(app_client, sender, ws["id"])).json()
    sent = await _send(
        app_client,
        sender,
        ws["id"],
        conv["id"],
        attachment_file_ids=[record["id"]],
        mentioned_user_ids=[mentioned_id],
    )
    assert sent.status_code == 201, sent.text

    # Mentioned-in user is a participant and mints.
    mint = await _mint(app_client, mentioned, ws["id"], record["id"], json={})
    assert mint.status_code == 200, mint.text
    pre_removal_url = mint.json()["url"]

    patch = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={"participant_user_ids": [owner_id, keeper_id, mentioned_id]},
        headers=ws_headers(owner, ws["id"]),
    )
    assert patch.status_code == 200, patch.text

    before = await _snapshot(ws["id"], conv["id"], [record["id"]])
    resp = await _mint(app_client, sender, ws["id"], record["id"], json={})
    _assert_error(resp, 404, "stored_file_not_found")
    assert await _snapshot(ws["id"], conv["id"], [record["id"]]) == before

    fetched = await app_client.get(pre_removal_url)
    assert fetched.status_code == 200, fetched.text
    assert fetched.content == PNG_BYTES


async def test_message_attachment_cross_workspace_list_and_mint_unchanged(
    app_client, tmp_path, monkeypatch
):
    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "xws-owner@example.com")
    member = await _add_member(app_client, owner, ws, "xws-member@example.com", "editor")
    conv = await _open_conv(app_client, owner, ws["id"], [await _me_id(app_client, member)])
    record = (await _upload(app_client, owner, ws["id"])).json()
    sent = await _send(app_client, owner, ws["id"], conv["id"], attachment_file_ids=[record["id"]])
    assert sent.status_code == 201, sent.text

    foreign = await register_user(app_client, "xws-foreign@example.com")
    foreign_ws = await create_workspace(app_client, foreign, name="Foreign WS")

    before = await _snapshot(ws["id"], conv["id"], [record["id"]])
    listed = await app_client.get(
        f"/api/v1/conversations/{conv['id']}/messages",
        headers=ws_headers(foreign, foreign_ws["id"]),
    )
    assert listed.status_code == 404, listed.text
    resp = await _mint(app_client, foreign, foreign_ws["id"], record["id"], json={})
    _assert_error(resp, 404, "stored_file_not_found")
    assert await _snapshot(ws["id"], conv["id"], [record["id"]]) == before
    assert await _file_count(ws["id"]) == 1
    ok = await _mint(app_client, owner, ws["id"], record["id"], json={})
    assert ok.status_code == 200, ok.text


async def test_message_attachment_read_model_order_and_unreferenced(
    app_client, tmp_path, monkeypatch
):
    from sqlalchemy import update as sa_update

    from src.services.stored_files import StoredFileService
    from src.storage.factory import build_storage

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, owner_id = await _owner_and_ws(app_client, "read-owner@example.com")
    member = await _add_member(app_client, owner, ws, "read-member@example.com", "editor")
    conv = await _open_conv(app_client, owner, ws["id"], [await _me_id(app_client, member)])
    rec_a = (await _upload(app_client, owner, ws["id"])).json()
    rec_b = (await _upload(app_client, owner, ws["id"], PDF_BYTES, ctype="application/pdf")).json()
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    async with SessionFactory() as session:
        await session.execute(
            sa_update(StoredFile).where(StoredFile.id == rec_a["id"]).values(created_at=stamp)
        )
        await session.execute(
            sa_update(StoredFile)
            .where(StoredFile.id == rec_b["id"])
            .values(created_at=stamp + timedelta(days=1))
        )
        await session.commit()

    # Reference order is reversed vs upload order; reads order by (created_at, id).
    sent = await _send(
        app_client,
        owner,
        ws["id"],
        conv["id"],
        attachment_file_ids=[rec_b["id"], rec_a["id"]],
    )
    assert sent.status_code == 201, sent.text
    assert [a["id"] for a in sent.json()["attachments"]] == [rec_a["id"], rec_b["id"]]
    for entry in sent.json()["attachments"]:
        assert set(entry) == {"id", "size", "content_type", "sha256"}

    text_only = await _send(app_client, owner, ws["id"], conv["id"], body="plain")
    assert text_only.status_code == 201, text_only.text
    assert text_only.json()["attachments"] == []

    unref = (await _upload(app_client, owner, ws["id"])).json()
    async with SessionFactory() as session:
        svc = StoredFileService(session, None, build_storage())
        pending = await svc.register_file(
            workspace_id=ws["id"], key=f"{ws['id']}/read-pending.png", actor_user_id=owner_id
        )
        pending_bound = await svc.register_file(
            workspace_id=ws["id"],
            key=f"{ws['id']}/read-pending-bound.png",
            actor_user_id=owner_id,
            owner_type="message",
            owner_id=sent.json()["id"],
        )

    msgs = await _list_msgs(app_client, member, ws["id"], conv["id"])
    all_ids = [a["id"] for m in msgs for a in m["attachments"]]
    assert unref["id"] not in all_ids
    assert pending.id not in all_ids
    assert pending_bound.id not in all_ids
    again = await _list_msgs(app_client, member, ws["id"], conv["id"])
    assert [a["id"] for m in again for a in m["attachments"]] == all_ids

    mint = await _mint(app_client, owner, ws["id"], unref["id"], json={})
    assert mint.status_code == 200, mint.text
    resp = await _mint(app_client, owner, ws["id"], pending_bound.id, json={})
    _assert_error(resp, 404, "stored_file_not_found")
    async with SessionFactory() as session:
        row = await session.get(StoredFile, unref["id"])
        assert (row.owner_type, row.owner_id) == (None, None)


async def test_adapter_put_failure_is_503_no_ready_record(app_client, tmp_path, monkeypatch):
    from src.storage.base import StorageUnavailable
    from src.storage.memory import MemoryStorageAdapter

    class _FailingPut(MemoryStorageAdapter):
        async def put(self, key, data, *, content_type=None):
            raise StorageUnavailable("storage down")

    _patch_storage(monkeypatch, tmp_path)
    owner, ws, _ = await _owner_and_ws(app_client, "putfail-owner@example.com")
    monkeypatch.setattr("src.api.routes.storage.build_storage", lambda: _FailingPut())
    resp = await _upload(app_client, owner, ws["id"])
    _assert_error(resp, 503, "storage_unavailable")
    assert await _file_count(ws["id"]) == 0
