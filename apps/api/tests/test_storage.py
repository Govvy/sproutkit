"""Storage contract suite (#1846/#1847): one suite, every driver.

The `s3` parameter runs the same core cases against a real Garage
S3-compatible service. Locally, start Garage with the digest-pinned
image and a mounted config, then run the layout/key init and export
`S3_TEST_*` (the same sequence as the CI `api-test` steps):

    mkdir -p /tmp/sproutkit-s3-smoke
    cat > /tmp/sproutkit-s3-smoke/garage.toml <<EOF
    metadata_dir = "/tmp/garage/meta"
    data_dir = "/tmp/garage/data"
    db_engine = "sqlite"
    replication_factor = 1
    rpc_secret = "$(openssl rand -hex 32)"
    rpc_bind_addr = "[::]:3901"
    rpc_public_addr = "127.0.0.1:3901"
    [s3_api]
    api_bind_addr = "[::]:3900"
    s3_region = "us-east-1"
    [admin]
    api_bind_addr = "[::]:3903"
    admin_token = "smoke-admin-token"
    EOF
    docker run -d --name sproutkit-s3-smoke -p 3900:3900 -p 3903:3903 \\
      -v /tmp/sproutkit-s3-smoke/garage.toml:/etc/garage.toml:ro \\
      dxflrs/garage:v2.1.0@sha256:4c9b34c113e61358466e83fd6e7d66e6d18657ede14b776eb78a93ee8da7cf6a
    NODE=$(docker exec sproutkit-s3-smoke /garage status 2>/dev/null \\
      | awk '$NF=="v2.1.0"{print $1; exit}')
    docker exec sproutkit-s3-smoke /garage layout assign -z dc1 -c 1G "$NODE"
    docker exec sproutkit-s3-smoke /garage layout apply --version 1
    KEY_OUT=$(docker exec sproutkit-s3-smoke /garage key create sproutkit-smoke)
    KEY_ID=$(printf '%s' "$KEY_OUT" | awk -F': *' '/^Key ID:/{print $2}')
    KEY_SECRET=$(printf '%s' "$KEY_OUT" | awk -F': *' '/^Secret key:/{print $2}')
    docker exec sproutkit-s3-smoke /garage key allow --create-bucket "$KEY_ID"
    for i in $(seq 1 30); do curl -fs http://localhost:3903/health && break; sleep 2; done
    S3_TEST_ENDPOINT_URL=http://localhost:3900 S3_TEST_ACCESS_KEY_ID="$KEY_ID" \\
      S3_TEST_SECRET_ACCESS_KEY="$KEY_SECRET" S3_TEST_REGION=us-east-1 \\
      uv run pytest tests/test_storage.py -k s3 -q
    docker rm -f sproutkit-s3-smoke

Without `S3_TEST_*` configured the `s3` parameters skip locally; with
`STORAGE_S3_CONTRACT_REQUIRED=1` (CI) a missing/unreachable Garage fails.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.storage.base import AccessDenied, NotFound, StorageUnavailable
from src.storage.local import LocalStorageAdapter
from src.storage.memory import MemoryStorageAdapter
from src.storage.s3 import S3StorageAdapter
from tests.conftest import s3_contract_env, s3_test_client

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


def _make(driver: str, tmp_path, **kwargs):
    if driver == "local":
        kwargs.setdefault("public_base_url", "")
        return LocalStorageAdapter(root=tmp_path / "store", **kwargs)
    if driver == "s3":
        env = s3_contract_env()
        kwargs.setdefault("public_base_url", "")
        return _make_s3(env, bucket=kwargs.pop("bucket"), **kwargs)
    return MemoryStorageAdapter(**kwargs)


def _make_s3(env, *, bucket, **kwargs):
    kwargs.setdefault("retry_base_seconds", 0.05)
    return S3StorageAdapter(
        bucket=bucket,
        endpoint=env["endpoint"],
        region=env["region"],
        path_style=kwargs.pop("path_style", True),
        access_key_id=env["access_key_id"],
        secret_access_key=env["secret_access_key"],
        **kwargs,
    )


def _cleanup_s3_bucket(raw, bucket: str) -> None:
    try:
        token = None
        while True:
            call = {"Bucket": bucket, "Prefix": ""}
            if token:
                call["ContinuationToken"] = token
            resp = raw.list_objects_v2(**call)
            keys = [c["Key"] for c in resp.get("Contents") or []]
            if keys:
                raw.delete_objects(
                    Bucket=bucket,
                    Delete={"Objects": [{"Key": key} for key in keys]},
                )
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        uploads = raw.list_multipart_uploads(Bucket=bucket).get("Uploads") or []
        for upload in uploads:
            raw.abort_multipart_upload(
                Bucket=bucket, Key=upload["Key"], UploadId=upload["UploadId"]
            )
        raw.delete_bucket(Bucket=bucket)
    except Exception:
        pass


@pytest.fixture(params=["local", "memory", "s3"])
def storage(request, tmp_path):
    if request.param != "s3":
        yield _make(request.param, tmp_path)
        return
    env = s3_contract_env()
    raw = s3_test_client(env)
    bucket = f"sproutkit-it-{uuid.uuid4().hex[:12]}"
    raw.create_bucket(Bucket=bucket)
    try:
        yield _make_s3(env, bucket=bucket)
    finally:
        _cleanup_s3_bucket(raw, bucket)


async def _chunk_stream(chunks):
    for chunk in chunks:
        yield chunk


async def _join(aiter):
    return b"".join([chunk async for chunk in aiter])


# AC-1


async def test_put_bytes_roundtrip(storage):
    data = b"hello storage"
    obj = await storage.put("docs/a.txt", data, content_type="text/plain")
    assert obj.key == "docs/a.txt"
    assert obj.size == len(data)
    assert obj.content_type == "text/plain"
    assert obj.sha256 == hashlib.sha256(data).hexdigest()
    if isinstance(storage, S3StorageAdapter):
        # Documented S3 exception 1 of 2: the etag is service-provided,
        # present and normalised (quotes stripped), not equal to sha256.
        assert obj.etag and '"' not in obj.etag
    else:
        assert obj.etag == obj.sha256
    assert await _join(storage.get("docs/a.txt")) == data
    assert await storage.head("docs/a.txt") == obj


async def test_put_stream_roundtrip_default_content_type(storage):
    obj = await storage.put("blob.bin", _chunk_stream([b"ab", b"", b"cd"]))
    assert obj.size == 4
    assert obj.content_type == "application/octet-stream"
    assert obj.sha256 == hashlib.sha256(b"abcd").hexdigest()
    async with storage.open("blob.bin") as chunks:
        assert await _join(chunks) == b"abcd"


# AC-2


async def test_get_exhausted_without_close(storage):
    await storage.put("k", b"xyz")
    assert await _join(storage.get("k")) == b"xyz"
    assert await _join(storage.get("k")) == b"xyz"


async def test_open_releases_on_exit_before_exhaustion(storage):
    await storage.put("k", b"0123456789")
    async with storage.open("k", chunk_size=2) as chunks:
        assert await chunks.__anext__() == b"01"
    assert await _join(storage.get("k")) == b"0123456789"


async def test_local_get_iterator_releases_file_on_read_error(tmp_path, monkeypatch):
    class _FailingReader:
        def __init__(self):
            self.closed = False

        def read(self, size=-1):
            raise OSError("read boom")

        def close(self):
            self.closed = True

    adapter = _make("local", tmp_path)
    await adapter.put("k", b"0123456789")
    failing = _FailingReader()
    monkeypatch.setattr(LocalStorageAdapter, "_open_sync", lambda self, key: failing)
    iterator = adapter.get("k")
    with pytest.raises(OSError, match="read boom"):
        await iterator.__anext__()
    assert failing.closed is True
    assert iterator._file is None


async def test_local_get_iterator_aclose_releases_on_early_exit(tmp_path):
    adapter = _make("local", tmp_path)
    await adapter.put("k", b"0123456789")
    iterator = adapter.get("k", chunk_size=2)
    assert await iterator.__anext__() == b"01"
    assert iterator._file is not None
    await iterator.aclose()
    assert iterator._file is None
    assert await _join(adapter.get("k")) == b"0123456789"


async def test_head_exists_and_idempotent_delete(storage):
    assert await storage.exists("k") is False
    with pytest.raises(NotFound):
        await storage.head("k")
    await storage.put("k", b"v")
    assert await storage.exists("k") is True
    await storage.delete("k")
    assert await storage.exists("k") is False
    await storage.delete("k")  # absent delete is not an error


async def test_delete_prefix(storage):
    for key in ("a/1", "a/2", "b/1"):
        await storage.put(key, b"v")
    assert await storage.delete_prefix("a/") == 2
    assert await storage.exists("a/1") is False
    assert await storage.exists("b/1") is True
    assert await storage.delete_prefix("nope/") == 0


async def test_list_pagination(storage):
    for i in range(5):
        await storage.put(f"k{i}", str(i).encode())
    page1 = await storage.list(page_size=2)
    assert [o.key for o in page1.items] == ["k0", "k1"]
    page2 = await storage.list(page_size=2, cursor=page1.next_cursor)
    assert [o.key for o in page2.items] == ["k2", "k3"]
    page3 = await storage.list(page_size=2, cursor=page2.next_cursor)
    assert [o.key for o in page3.items] == ["k4"]
    assert page3.next_cursor is None
    past = await storage.list(page_size=2, cursor="zzz")
    assert past.items == [] and past.next_cursor is None
    only = await storage.list(prefix="k4")
    assert [o.key for o in only.items] == ["k4"]


async def test_copy_and_overwrite_destination(storage):
    await storage.put("src", b"new")
    await storage.put("dst", b"old-longer-value")
    obj = await storage.copy("src", "dst")
    assert obj.key == "dst"
    assert await _join(storage.get("dst")) == b"new"
    assert await storage.exists("src") is True


# AC-4 (contract part)

BAD_KEYS = ["../x", "a/../b", "/abs", "", "x" * 1025]


@pytest.mark.parametrize("bad", BAD_KEYS)
async def test_invalid_keys_rejected(storage, bad):
    with pytest.raises(ValueError):
        await storage.put(bad, b"v")
    with pytest.raises(ValueError):
        storage.get(bad)
    with pytest.raises(ValueError):
        storage.open(bad)
    with pytest.raises(ValueError):
        await storage.head(bad)
    with pytest.raises(ValueError):
        await storage.exists(bad)
    with pytest.raises(ValueError):
        await storage.delete(bad)
    with pytest.raises(ValueError):
        await storage.signed_url(bad)
    with pytest.raises(ValueError):
        storage.public_url(bad)
    with pytest.raises(ValueError):
        await storage.copy(bad, "ok")
    with pytest.raises(ValueError):
        await storage.copy("ok", bad)


async def test_multibyte_component_identical_on_both_drivers(storage):
    # 200 chars but 400 UTF-8 bytes: over the 255-byte filesystem limit,
    # so the local driver must take the hashed path, not raise ENAMETOOLONG.
    key = "é" * 200
    assert len(key.encode("utf-8")) == 400
    obj = await storage.put(key, b"v")
    assert obj.key == key
    assert await _join(storage.get(key)) == b"v"
    assert (await storage.head(key)).size == 1
    assert [o.key for o in (await storage.list(prefix="éé")).items] == [key]
    await storage.delete(key)
    assert await storage.exists(key) is False


async def test_dot_component_and_nul_keys_rejected_identically(storage):
    for bad in ("a/./b", ".", "./a", "a/.", "a\x00b", "a//b", "a/"):
        with pytest.raises(ValueError):
            await storage.put(bad, b"v")
        with pytest.raises(ValueError):
            storage.get(bad)
        with pytest.raises(ValueError):
            storage.open(bad)
        with pytest.raises(ValueError):
            await storage.head(bad)


async def test_local_put_os_errors_map_to_typed_errors(tmp_path, monkeypatch):
    from src.storage import local as local_module

    adapter = _make("local", tmp_path)
    await adapter.put("k", b"v")

    def denied(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(local_module.os, "replace", denied)
    with pytest.raises(AccessDenied):
        await adapter.put("k", b"new")

    def broken(*args, **kwargs):
        raise OSError(28, "no space left on device")

    monkeypatch.setattr(local_module.os, "replace", broken)
    with pytest.raises(StorageUnavailable):
        await adapter.put("k", b"new")

    def bad_value(*args, **kwargs):
        raise ValueError("embedded null byte")

    monkeypatch.setattr(local_module.os, "replace", bad_value)
    with pytest.raises(StorageUnavailable):
        await adapter.put("k", b"new")
    assert await _join(adapter.get("k")) == b"v"


async def test_key_at_exactly_1024_accepted(storage):
    key = "k" * 1024  # single component longer than any filesystem limit
    obj = await storage.put(key, b"v")
    assert obj.key == key
    assert await _join(storage.get(key)) == b"v"
    assert [o.key for o in (await storage.list(prefix="kkk")).items] == [key]
    copied = await storage.copy(key, "copy-of-long")
    assert copied.key == "copy-of-long"
    assert await storage.delete_prefix("k" * 100) == 1
    assert await storage.exists(key) is False


async def test_long_key_with_slashes(storage):
    key = "a/" + "b" * 300 + "/c.txt"
    await storage.put(key, b"deep")
    assert await _join(storage.get(key)) == b"deep"
    assert (await storage.head(key)).size == 4
    assert await storage.delete_prefix("a/") == 1


async def test_meta_suffix_key_coexists_with_base_key(storage):
    await storage.put("a.meta.json", b"BBB")
    await storage.put("a", b"AAA")
    assert await _join(storage.get("a")) == b"AAA"
    assert await _join(storage.get("a.meta.json")) == b"BBB"
    assert (await storage.head("a")).sha256 == hashlib.sha256(b"AAA").hexdigest()
    assert (await storage.head("a.meta.json")).sha256 == hashlib.sha256(b"BBB").hexdigest()
    assert sorted(o.key for o in (await storage.list()).items) == ["a", "a.meta.json"]
    await storage.delete("a.meta.json")
    assert await storage.exists("a.meta.json") is False
    assert await _join(storage.get("a")) == b"AAA"
    await storage.put("a.meta.json", b"BBB")
    assert await storage.delete_prefix("a.meta.json") == 1
    assert await _join(storage.get("a")) == b"AAA"


async def test_hashed_impersonation_key_coexists_with_long_key(storage):
    long_key = "k" * 1024
    digest = hashlib.sha256(long_key.encode()).hexdigest()
    crafted_key = f".h/{digest[:2]}/{digest}.obj"
    # The crafted key is the old hashed-path shape for the long key.
    await storage.put(long_key, b"LONG-BYTES")
    await storage.put(crafted_key, b"CRAFTED-BYTES")
    assert await _join(storage.get(long_key)) == b"LONG-BYTES"
    assert await _join(storage.get(crafted_key)) == b"CRAFTED-BYTES"
    assert (await storage.head(long_key)).sha256 == hashlib.sha256(b"LONG-BYTES").hexdigest()
    assert (await storage.head(crafted_key)).sha256 == hashlib.sha256(b"CRAFTED-BYTES").hexdigest()
    listed = sorted(o.key for o in (await storage.list()).items)
    assert listed == sorted([long_key, crafted_key])
    await storage.delete(crafted_key)
    assert await storage.exists(crafted_key) is False
    assert await _join(storage.get(long_key)) == b"LONG-BYTES"
    await storage.put(crafted_key, b"CRAFTED-BYTES")
    assert await storage.delete_prefix(".h/") == 1
    assert await storage.exists(crafted_key) is False
    assert await _join(storage.get(long_key)) == b"LONG-BYTES"
    copied = await storage.copy(long_key, "plain-copy")
    assert copied.key == "plain-copy"
    assert await _join(storage.get("plain-copy")) == b"LONG-BYTES"


async def test_not_found_operations(storage):
    with pytest.raises(NotFound):
        await _join(storage.get("missing"))
    with pytest.raises(NotFound):
        async with storage.open("missing"):
            pass
    with pytest.raises(NotFound):
        await storage.copy("missing", "dst")
    with pytest.raises(NotFound):
        await storage.signed_url("missing")


# AC-5


async def test_prefix_applied_to_stored_keys(tmp_path):
    for driver in ("local", "memory"):
        adapter = _make(driver, tmp_path / driver, prefix="pre")
        obj = await adapter.put("a.txt", b"v")
        assert obj.key == "pre/a.txt"
        assert await _join(adapter.get("a.txt")) == b"v"
        assert [o.key for o in (await adapter.list()).items] == ["pre/a.txt"]


async def test_content_key_stable_and_differs(storage):
    k1 = storage.content_key(b"same", "txt")
    k2 = storage.content_key(b"same", "txt")
    k3 = storage.content_key(b"different", "txt")
    assert k1 == k2 and k1 != k3
    assert k1 == f"{hashlib.sha256(b'same').hexdigest()}.txt"


async def test_content_key_with_prefix(tmp_path):
    adapter = _make("memory", tmp_path, prefix="pre")
    assert adapter.content_key(b"x", ".bin") == f"pre/{hashlib.sha256(b'x').hexdigest()}.bin"


# AC-7 shapes (contract part)


async def test_signed_and_public_url_shapes(storage):
    await storage.put("doc.pdf", b"%PDF")
    url = await storage.signed_url("doc.pdf", download_name="report.pdf")
    if isinstance(storage, S3StorageAdapter):
        # Documented S3 exception 2 of 2: a service-signed presigned URL
        # at the configured endpoint, not the app-served download path.
        assert url.startswith(storage.endpoint)
        assert not url.startswith("/api/v1/storage/download?token=")
    else:
        assert url.startswith("/api/v1/storage/download?token=")
    assert storage.public_url("doc.pdf") == "/doc.pdf"


def test_verify_download_token_requires_exp_and_download_type():
    import jwt

    from src.settings import settings
    from src.storage.base import mint_download_token, verify_download_token

    minted = mint_download_token("doc.pdf", expires_seconds=900, download_name="r.pdf")
    claims = verify_download_token(minted)
    assert claims["key"] == "doc.pdf"
    assert claims["type"] == "storage_download"
    assert claims["exp"] > int(time.time())

    no_exp = jwt.encode(
        {"key": "doc.pdf", "type": "storage_download"}, settings.secret_key, algorithm="HS256"
    )
    with pytest.raises(jwt.InvalidTokenError):
        verify_download_token(no_exp)

    wrong_type = jwt.encode(
        {"key": "doc.pdf", "type": "access", "exp": int(time.time()) + 900},
        settings.secret_key,
        algorithm="HS256",
    )
    with pytest.raises(jwt.InvalidTokenError):
        verify_download_token(wrong_type)

    no_type = jwt.encode(
        {"key": "doc.pdf", "exp": int(time.time()) + 900},
        settings.secret_key,
        algorithm="HS256",
    )
    with pytest.raises(jwt.InvalidTokenError):
        verify_download_token(no_type)


async def test_public_url_composes_base_url(tmp_path):
    for driver in ("local", "memory"):
        adapter = _make(driver, tmp_path / driver, public_base_url="https://cdn.example.com/files/")
        assert adapter.public_url("a/b.txt") == "https://cdn.example.com/files/a/b.txt"


# AC-8 edge cases


async def test_empty_object_roundtrip(storage):
    obj = await storage.put("empty", b"")
    assert obj.size == 0
    assert obj.sha256 == EMPTY_SHA256
    assert await _join(storage.get("empty")) == b""


async def test_overwrite_replaces_completely(storage):
    await storage.put("k", b"long-long-value")
    await storage.put("k", b"short")
    assert await _join(storage.get("k")) == b"short"
    assert (await storage.head("k")).size == 5


async def test_concurrent_writes_leave_one_complete_value(storage):
    a, b = b"A" * 5000, b"B" * 5000
    await asyncio.gather(storage.put("k", a), storage.put("k", b))
    data = await _join(storage.get("k"))
    assert data in (a, b)
    assert (await storage.head("k")).sha256 == hashlib.sha256(data).hexdigest()


async def test_concurrent_writes_two_handles_same_root_leave_consistent_pair(tmp_path):
    root = tmp_path / "store"
    first = LocalStorageAdapter(root=root)
    second = LocalStorageAdapter(root=root)
    for trial in range(6):
        a = (f"A{trial}-".encode()) * 1000
        b = (f"B{trial}-".encode()) * 1000
        await asyncio.gather(first.put("k", a), second.put("k", b))
        data = await _join(first.get("k"))
        assert data in (a, b)
        assert (await first.head("k")).sha256 == hashlib.sha256(data).hexdigest()
        assert (await second.head("k")).sha256 == hashlib.sha256(data).hexdigest()
        assert await _join(second.get("k")) == data


def _watch_lock_queue(monkeypatch, threshold: int) -> asyncio.Event:
    """Signal once `threshold` non-blocking lock attempts have failed (queued)."""
    loop = asyncio.get_running_loop()
    original = LocalStorageAdapter._try_acquire_root_lock
    queued = asyncio.Event()
    state = {"attempts": 0}

    def spy(self):
        fd = original(self)
        if fd is None:
            state["attempts"] += 1
            if state["attempts"] >= threshold:
                loop.call_soon_threadsafe(queued.set)
        return fd

    monkeypatch.setattr(LocalStorageAdapter, "_try_acquire_root_lock", spy)
    return queued


async def test_cancelled_queued_put_releases_lock_fd_and_root_stays_usable(tmp_path, monkeypatch):
    import importlib.util

    if importlib.util.find_spec("fcntl") is None:
        pytest.skip("root flock needs POSIX fcntl")

    root = tmp_path / "store"
    holder = LocalStorageAdapter(root=root)
    waiter = LocalStorageAdapter(root=root)
    fd_dir = Path("/proc/self/fd")

    def lock_fd_count() -> int | None:
        if not fd_dir.is_dir():
            return None
        count = 0
        for entry in fd_dir.iterdir():
            try:
                target = os.readlink(entry)
            except OSError:
                continue
            if target.endswith(".storage.lock"):
                count += 1
        return count

    baseline = lock_fd_count()
    held_fd = holder._try_acquire_root_lock()
    assert held_fd is not None
    try:
        queued = _watch_lock_queue(monkeypatch, threshold=3)
        task = asyncio.create_task(waiter.put("k", b"waiter"))
        await asyncio.wait_for(queued.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        holder._release_root_lock(held_fd)
    if baseline is not None:
        assert lock_fd_count() == baseline
    obj = await asyncio.wait_for(waiter.put("k", b"after"), timeout=5)
    assert obj.sha256 == hashlib.sha256(b"after").hexdigest()
    assert await _join(waiter.get("k")) == b"after"


async def test_streaming_put_completes_with_waiters_on_two_thread_executor(tmp_path, monkeypatch):
    import importlib.util

    if importlib.util.find_spec("fcntl") is None:
        pytest.skip("root flock needs POSIX fcntl")
    loop = asyncio.get_running_loop()
    previous_executor = loop._default_executor
    executor = ThreadPoolExecutor(max_workers=2)
    loop.set_default_executor(executor)
    gate = asyncio.Event()
    producer_waiting = asyncio.Event()

    async def gated_stream():
        yield b"chunk1-"
        producer_waiting.set()
        await gate.wait()
        yield b"chunk2"

    root = tmp_path / "store"
    holder = LocalStorageAdapter(root=root)
    first_waiter = LocalStorageAdapter(root=root)
    second_waiter = LocalStorageAdapter(root=root)
    waiter_one, waiter_two = b"waiter-one", b"waiter-two"
    tasks: list[asyncio.Task] = []
    held_fd = holder._try_acquire_root_lock()
    assert held_fd is not None
    try:
        queued = _watch_lock_queue(monkeypatch, threshold=4)
        holder_task = asyncio.create_task(holder.put("k", gated_stream()))
        tasks.append(holder_task)
        await asyncio.wait_for(producer_waiting.wait(), timeout=5)
        waiter_tasks = [
            asyncio.create_task(first_waiter.put("k", waiter_one)),
            asyncio.create_task(second_waiter.put("k", waiter_two)),
        ]
        tasks.extend(waiter_tasks)
        await asyncio.wait_for(queued.wait(), timeout=5)
        gate.set()
        holder._release_root_lock(held_fd)
        held_fd = None
        await asyncio.wait_for(asyncio.gather(holder_task, *waiter_tasks), timeout=10)
        data = await _join(holder.get("k"))
        assert data in (b"chunk1-chunk2", waiter_one, waiter_two)
        assert (await holder.head("k")).sha256 == hashlib.sha256(data).hexdigest()
    finally:
        gate.set()
        if held_fd is not None:
            holder._release_root_lock(held_fd)
        pending = [task for task in tasks if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        if previous_executor is not None:
            loop.set_default_executor(previous_executor)
        else:
            loop.set_default_executor(
                ThreadPoolExecutor(max_workers=min(32, (os.cpu_count() or 1) + 4))
            )
        executor.shutdown(wait=True)


# AC-6 factory


def _patch_storage_settings(monkeypatch, tmp_path, **overrides):
    from src.settings import settings

    values = {
        "storage_driver": "local",
        "storage_dir": str(tmp_path / "store"),
        "storage_prefix": "",
        "storage_public_base_url": "",
        "storage_max_key_length": 1024,
        "storage_signed_url_ttl_seconds": 900,
    }
    values.update(overrides)
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


def test_factory_builds_each_driver_and_defaults_local(monkeypatch, tmp_path):
    from src.storage.factory import build_storage

    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="memory")
    assert isinstance(build_storage(), MemoryStorageAdapter)
    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="local")
    assert isinstance(build_storage(), LocalStorageAdapter)
    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="local")
    assert isinstance(build_storage(), LocalStorageAdapter)  # unset-equivalent default value


def test_factory_unknown_driver_raises_naming_options(monkeypatch, tmp_path):
    from src.storage.factory import build_storage

    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="carrier-pigeon")
    with pytest.raises(ValueError, match="unsupported STORAGE_DRIVER.*local.*memory"):
        build_storage()


async def test_context_free_build_storage_use(monkeypatch, tmp_path):
    from src.storage.factory import build_storage

    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="memory")
    adapter = build_storage()
    await adapter.put("job/out.txt", b"context-free")
    assert await _join(adapter.get("job/out.txt")) == b"context-free"


# AC-3 event loop


async def test_blocking_local_operation_does_not_stall_event_loop(tmp_path, monkeypatch):
    adapter = _make("local", tmp_path)
    await adapter.put("k", b"v")
    original = LocalStorageAdapter._read_meta_sync

    def slow(self, key):
        time.sleep(0.3)
        return original(self, key)

    monkeypatch.setattr(LocalStorageAdapter, "_read_meta_sync", slow)
    ticks = 0
    stopped = False

    async def heartbeat():
        nonlocal ticks
        while not stopped:
            ticks += 1
            await asyncio.sleep(0.01)

    task = asyncio.create_task(heartbeat())
    try:
        await adapter.head("k")
    finally:
        stopped = True
        await task
    assert ticks >= 5


# AC-4 local-only errors


async def test_local_permission_refusal_maps_to_access_denied(tmp_path, monkeypatch):
    adapter = _make("local", tmp_path)
    await adapter.put("k", b"v")

    def denied(self, key):
        raise PermissionError("denied")

    monkeypatch.setattr(LocalStorageAdapter, "_read_meta_sync", denied)
    with pytest.raises(AccessDenied):
        await adapter.head("k")


def test_local_unusable_directory_maps_to_storage_unavailable(tmp_path):
    root = tmp_path / "a-file"
    root.write_text("not a dir")
    with pytest.raises(StorageUnavailable):
        LocalStorageAdapter(root=root)


# AC-7 local persistence + route


async def test_local_persistence_across_handles(tmp_path):
    first = _make("local", tmp_path)
    await first.put("keep.txt", b"persisted", content_type="text/plain")
    second = _make("local", tmp_path)
    head = await second.head("keep.txt")
    assert head.content_type == "text/plain"
    assert await _join(second.get("keep.txt")) == b"persisted"


def _patch_route_settings(monkeypatch, tmp_path):
    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="local")


async def test_route_signed_download_before_expiry_honors_filename(
    app_client, tmp_path, monkeypatch
):
    from src.storage.factory import build_storage

    _patch_route_settings(monkeypatch, tmp_path)
    adapter = build_storage()
    await adapter.put("doc.pdf", b"%PDF-bytes")
    url = await adapter.signed_url("doc.pdf", download_name="report.pdf")
    resp = await app_client.get(url)
    assert resp.status_code == 200, resp.text
    assert resp.content == b"%PDF-bytes"
    assert 'filename="report.pdf"' in resp.headers["content-disposition"]


async def test_route_signed_download_without_filename_uses_key_basename(
    app_client, tmp_path, monkeypatch
):
    from src.api.routes.storage import _download_name
    from src.storage.factory import build_storage

    assert _download_name(None, "docs/doc.pdf") == "doc.pdf"
    assert _download_name(123, "docs/doc.pdf") == "doc.pdf"
    assert _download_name("custom.pdf", "docs/doc.pdf") == "custom.pdf"
    _patch_route_settings(monkeypatch, tmp_path)
    adapter = build_storage()
    await adapter.put("docs/doc.pdf", b"%PDF-bytes")
    url = await adapter.signed_url("docs/doc.pdf")
    resp = await app_client.get(url)
    assert resp.status_code == 200, resp.text
    assert resp.content == b"%PDF-bytes"
    assert 'filename="doc.pdf"' in resp.headers["content-disposition"]


async def test_route_expired_and_tampered_tokens_fail(app_client, tmp_path, monkeypatch):
    from src.storage.factory import build_storage

    _patch_route_settings(monkeypatch, tmp_path)
    adapter = build_storage()
    await adapter.put("doc.pdf", b"%PDF-bytes")
    expired = await adapter.signed_url("doc.pdf", expires_seconds=-10)
    resp = await app_client.get(expired)
    assert resp.status_code == 403
    assert resp.json()["code"] == "storage_url_invalid"
    tampered = expired[:-2] + ("aa" if not expired.endswith("aa") else "bb")
    resp = await app_client.get(tampered)
    assert resp.status_code == 403
    assert resp.json()["code"] == "storage_url_invalid"


async def test_route_missing_object_is_404_storage_not_found(app_client, tmp_path, monkeypatch):
    from src.storage.factory import build_storage

    _patch_route_settings(monkeypatch, tmp_path)
    adapter = build_storage()
    await adapter.put("gone.pdf", b"x")
    url = await adapter.signed_url("gone.pdf")
    await adapter.delete("gone.pdf")
    resp = await app_client.get(url)
    assert resp.status_code == 404
    assert resp.json()["code"] == "storage_not_found"


async def test_route_broken_storage_dir_is_503_storage_unavailable(
    app_client, tmp_path, monkeypatch
):
    from src.storage.base import mint_download_token

    broken = tmp_path / "a-file"
    broken.write_text("not a dir")
    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="local", storage_dir=str(broken))
    token = mint_download_token("doc.pdf", expires_seconds=900)
    resp = await app_client.get(f"/api/v1/storage/download?token={token}")
    assert resp.status_code == 503, resp.text
    assert resp.json()["code"] == "storage_unavailable"


async def test_route_prefixed_adapter_max_length_key_downloads_200(
    app_client, tmp_path, monkeypatch
):
    from src.storage.factory import build_storage

    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="local", storage_prefix="pre")
    adapter = build_storage()
    key = "k" * 1024
    await adapter.put(key, b"prefixed-long")
    url = await adapter.signed_url(key)
    resp = await app_client.get(url)
    assert resp.status_code == 200, resp.text
    assert resp.content == b"prefixed-long"


async def test_route_invalid_effective_key_is_403_storage_url_invalid(
    app_client, tmp_path, monkeypatch
):
    from src.storage.base import mint_download_token

    _patch_route_settings(monkeypatch, tmp_path)
    token = mint_download_token("../secret.txt", expires_seconds=900)
    resp = await app_client.get(f"/api/v1/storage/download?token={token}")
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "storage_url_invalid"


# T015 smoke


def test_smoke_import_and_build_storage(monkeypatch, tmp_path):
    from src.storage.factory import build_storage

    _patch_storage_settings(monkeypatch, tmp_path, storage_driver="memory")
    assert type(build_storage()).__name__ == "MemoryStorageAdapter"
