"""S3 driver unit tests (fake client) and real-Garage cases (#1847).

Fake-client cases run anywhere. Real-service cases are gated by the
shared `s3_contract_env()` helper (see tests/conftest.py and the local
Garage instructions in tests/test_storage.py): skipped locally with no
Garage configured, failing in CI when `STORAGE_S3_CONTRACT_REQUIRED=1`.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import os
import socket
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncIterable

import httpx
import pytest
from botocore.exceptions import ClientError

from src.storage.base import AccessDenied, NotFound, StorageUnavailable, StoredObject
from src.storage.local import LocalStorageAdapter
from src.storage.memory import MemoryStorageAdapter
from src.storage.s3 import S3StorageAdapter, _backoff_delay, build_s3_client
from tests.conftest import s3_contract_env, s3_test_client

FAKE_SECRET = "fake-secret-for-tests"


def client_error(code: str, status: int, message: str = "fake service error") -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "FakeOperation",
    )


def _read_all(body) -> bytes:
    if isinstance(body, (bytes, bytearray, memoryview)):
        return bytes(body)
    data = body.read()
    return bytes(data or b"")


class FakeBody:
    def __init__(self, data: bytes, *, read_sleep: float = 0.0, fail_on_read=None):
        self._buf = io.BytesIO(data)
        self.closed = False
        self.read_sleep = read_sleep
        self.fail_on_read = fail_on_read
        self.reads = 0

    def read(self, size=-1):
        self.reads += 1
        if self.fail_on_read is not None and self.reads == self.fail_on_read:
            raise RuntimeError("body read boom https://signed.example/?sig=SECRET")
        if self.read_sleep and self.reads == 1:
            time.sleep(self.read_sleep)
        return self._buf.read(size)

    def close(self):
        self.closed = True


class FakeS3Client:
    """Recording in-memory S3 fake raising real ClientError shapes."""

    def __init__(self, *, bucket_exists: bool = True):
        self.store: dict[str, dict] = {}
        self.pending: dict[str, dict] = {}
        self.calls: list[tuple[str, dict]] = []
        self.failures: dict[str, list[Exception]] = {}
        self.get_bodies: list[FakeBody] = []
        self.body_read_sleep = 0.0
        self.body_fail_on_read = None
        self.bucket_exists = bucket_exists
        self.head_bucket_sleep = 0.0
        self.put_bodies: list[bytes] = []
        self.part_bodies: list[tuple[int, bytes]] = []
        self.part_checksums: list[str] = []
        self.abort_calls: list[dict] = []
        self.abort_fails = False
        self.complete_calls = 0
        self.presign_calls: list[dict] = []
        self.block_parts = False
        self.part_entered = threading.Event()
        self.part_release = threading.Event()
        self._upload_seq = 0

    # -- helpers -----------------------------------------------------

    def _record(self, method: str, kwargs: dict) -> None:
        self.calls.append((method, dict(kwargs)))

    def _pop_failure(self, method: str):
        queue = self.failures.get(method)
        if queue:
            raise queue.pop(0)

    def calls_for(self, method: str) -> list[dict]:
        return [kwargs for name, kwargs in self.calls if name == method]

    def seed(self, key: str, data: bytes, *, content_type="application/octet-stream") -> None:
        self.store[key] = {
            "data": data,
            "content_type": content_type,
            "metadata": {"sha256": hashlib.sha256(data).hexdigest()},
            "etag": '"' + hashlib.md5(data).hexdigest() + '"',
        }

    def _missing(self):
        raise client_error("404", 404, "fake missing key")

    # -- object operations -------------------------------------------

    def put_object(self, **kwargs):
        self._record("put_object", kwargs)
        data = _read_all(kwargs.get("Body", b""))
        self.put_bodies.append(data)
        self._pop_failure("put_object")
        checksum = kwargs.get("ChecksumSHA256")
        if checksum is not None:
            expected = base64.b64encode(hashlib.sha256(data).digest()).decode()
            assert checksum == expected, "put_object ChecksumSHA256 mismatch"
        key = kwargs["Key"]
        etag = '"' + hashlib.md5(data).hexdigest() + '"'
        self.store[key] = {
            "data": data,
            "content_type": kwargs.get("ContentType") or "application/octet-stream",
            "metadata": dict(kwargs.get("Metadata") or {}),
            "etag": etag,
        }
        return {"ETag": etag}

    def head_object(self, **kwargs):
        self._record("head_object", kwargs)
        self._pop_failure("head_object")
        entry = self.store.get(kwargs["Key"])
        if entry is None:
            self._missing()
        return {
            "ContentLength": len(entry["data"]),
            "ContentType": entry["content_type"],
            "ETag": entry["etag"],
            "Metadata": dict(entry["metadata"]),
        }

    def get_object(self, **kwargs):
        self._record("get_object", kwargs)
        self._pop_failure("get_object")
        entry = self.store.get(kwargs["Key"])
        if entry is None:
            self._missing()
        body = FakeBody(
            entry["data"],
            read_sleep=self.body_read_sleep,
            fail_on_read=self.body_fail_on_read,
        )
        self.get_bodies.append(body)
        return {"Body": body, "ContentLength": len(entry["data"])}

    def delete_object(self, **kwargs):
        self._record("delete_object", kwargs)
        self._pop_failure("delete_object")
        self.store.pop(kwargs["Key"], None)
        return {}

    def delete_objects(self, **kwargs):
        self._record("delete_objects", kwargs)
        self._pop_failure("delete_objects")
        keys = [o["Key"] for o in kwargs["Delete"]["Objects"]]
        for key in keys:
            self.store.pop(key, None)
        return {"Deleted": [{"Key": key} for key in keys]}

    def list_objects_v2(self, **kwargs):
        self._record("list_objects_v2", kwargs)
        self._pop_failure("list_objects_v2")
        prefix = kwargs.get("Prefix") or ""
        keys = sorted(k for k in self.store if k.startswith(prefix))
        start_after = kwargs.get("StartAfter")
        if start_after is not None:
            keys = [k for k in keys if k > start_after]
        offset = int(kwargs.get("ContinuationToken") or 0)
        max_keys = int(kwargs.get("MaxKeys") or 1000)
        page = keys[offset : offset + max_keys]
        truncated = offset + max_keys < len(keys)
        resp = {
            "Contents": [{"Key": key} for key in page],
            "IsTruncated": truncated,
        }
        if truncated:
            resp["NextContinuationToken"] = str(offset + max_keys)
        return resp

    def copy_object(self, **kwargs):
        self._record("copy_object", kwargs)
        self._pop_failure("copy_object")
        source = kwargs["CopySource"]["Key"]
        entry = self.store.get(source)
        if entry is None:
            self._missing()
        self.store[kwargs["Key"]] = {
            "data": entry["data"],
            "content_type": entry["content_type"],
            "metadata": dict(entry["metadata"]),
            "etag": entry["etag"],
        }
        return {}

    def head_bucket(self, **kwargs):
        self._record("head_bucket", kwargs)
        if self.head_bucket_sleep:
            time.sleep(self.head_bucket_sleep)
        self._pop_failure("head_bucket")
        if not self.bucket_exists:
            raise client_error("NoSuchBucket", 404, "fake missing bucket")
        return {}

    # -- multipart -----------------------------------------------------

    def create_multipart_upload(self, **kwargs):
        self._record("create_multipart_upload", kwargs)
        self._pop_failure("create_multipart_upload")
        self._upload_seq += 1
        upload_id = f"upload-{self._upload_seq}"
        self.pending[upload_id] = {
            "key": kwargs["Key"],
            "content_type": kwargs.get("ContentType") or "application/octet-stream",
            "metadata": dict(kwargs.get("Metadata") or {}),
            "parts": {},
        }
        return {"UploadId": upload_id}

    def upload_part(self, **kwargs):
        self._record("upload_part", kwargs)
        if self.block_parts:
            self.part_entered.set()
            self.part_release.wait(timeout=5)
        data = _read_all(kwargs.get("Body", b""))
        number = kwargs["PartNumber"]
        self.part_bodies.append((number, data))
        checksum = kwargs.get("ChecksumSHA256")
        if checksum is not None:
            self.part_checksums.append(checksum)
            expected = base64.b64encode(hashlib.sha256(data).digest()).decode()
            assert checksum == expected, "upload_part ChecksumSHA256 mismatch"
        self._pop_failure("upload_part")
        entry = self.pending.get(kwargs["UploadId"])
        if entry is not None:
            entry["parts"][number] = data
        return {"ETag": f'"etag-part-{number}"'}

    def complete_multipart_upload(self, **kwargs):
        self._record("complete_multipart_upload", kwargs)
        self.complete_calls += 1
        self._pop_failure("complete_multipart_upload")
        entry = self.pending.pop(kwargs["UploadId"], None)
        if entry is None:
            raise client_error("NoSuchUpload", 404, "fake missing upload")
        data = b"".join(entry["parts"][n] for n in sorted(entry["parts"]))
        etag = '"' + hashlib.md5(data).hexdigest() + '"'
        self.store[kwargs["Key"]] = {
            "data": data,
            "content_type": entry["content_type"],
            "metadata": dict(entry["metadata"]),
            "etag": etag,
        }
        return {"ETag": etag}

    def abort_multipart_upload(self, **kwargs):
        self._record("abort_multipart_upload", kwargs)
        self.abort_calls.append(dict(kwargs))
        self.pending.pop(kwargs["UploadId"], None)
        if self.abort_fails:
            raise RuntimeError("abort boom")
        return {}

    def list_multipart_uploads(self, **kwargs):
        self._record("list_multipart_uploads", kwargs)
        prefix = kwargs.get("Prefix") or ""
        uploads = [
            {"Key": entry["key"], "UploadId": upload_id}
            for upload_id, entry in self.pending.items()
            if entry["key"].startswith(prefix)
        ]
        return {"Uploads": uploads} if uploads else {}

    def generate_presigned_url(self, method, Params=None, ExpiresIn=None, **kwargs):
        call = {"method": method, "Params": dict(Params or {}), "ExpiresIn": ExpiresIn}
        self.presign_calls.append(call)
        self._record("generate_presigned_url", call)
        from urllib.parse import quote

        url = f"https://fake-s3.example/{call['Params']['Bucket']}/{call['Params']['Key']}"
        url += f"?expires={ExpiresIn}"
        disposition = call["Params"].get("ResponseContentDisposition")
        if disposition:
            url += "&response-content-disposition=" + quote(disposition, safe="")
        return url


def make_adapter(client: FakeS3Client, **overrides) -> S3StorageAdapter:
    kwargs = {
        "bucket": "test-bucket",
        "endpoint": "https://fake-s3.example",
        "region": "us-east-1",
        "path_style": True,
        "retry_base_seconds": 0.01,
    }
    kwargs.update(overrides)
    return S3StorageAdapter(client=client, **kwargs)


async def _stream(chunks: list[bytes]) -> AsyncIterable[bytes]:
    for chunk in chunks:
        yield chunk


async def _join(aiter) -> bytes:
    return b"".join([chunk async for chunk in aiter])


# AC-1 / AC-2: factory and configuration


def _patch_s3_settings(monkeypatch, tmp_path, **overrides):
    from src.settings import settings

    values = {
        "storage_driver": "local",
        "storage_dir": str(tmp_path / "store"),
        "storage_prefix": "",
        "storage_public_base_url": "",
        "storage_max_key_length": 1024,
        "storage_signed_url_ttl_seconds": 900,
        "storage_s3_endpoint": "",
        "storage_s3_region": "us-east-1",
        "storage_s3_bucket": "",
        "storage_s3_path_style": True,
        "storage_s3_access_key_id": "",
        "storage_s3_secret_access_key": "",
        "storage_s3_multipart_threshold_bytes": 8388608,
    }
    values.update(overrides)
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


def test_factory_s3_builds_adapter(monkeypatch, tmp_path):
    from src.storage import s3 as s3_module
    from src.storage.factory import build_storage

    captured = {}

    def fake_builder(**kwargs):
        captured.update(kwargs)
        return FakeS3Client()

    monkeypatch.setattr(s3_module, "build_s3_client", fake_builder)
    _patch_s3_settings(
        monkeypatch,
        tmp_path,
        storage_driver="s3",
        storage_s3_bucket="factory-bucket",
        storage_s3_endpoint="https://s3.example.com",
    )
    adapter = build_storage()
    assert isinstance(adapter, S3StorageAdapter)
    assert adapter.bucket == "factory-bucket"
    assert captured["endpoint"] == "https://s3.example.com"
    assert captured["path_style"] is True


def test_default_driver_field_remains_local():
    from src.settings import Settings

    assert Settings.model_fields["storage_driver"].default == "local"


def test_factory_unknown_driver_names_s3(monkeypatch, tmp_path):
    from src.storage.factory import build_storage

    _patch_s3_settings(monkeypatch, tmp_path, storage_driver="carrier-pigeon")
    with pytest.raises(ValueError) as excinfo:
        build_storage()
    assert "'s3'" in str(excinfo.value)


def test_missing_bucket_build_fails_naming_setting(monkeypatch, tmp_path):
    from src.storage.factory import build_storage

    _patch_s3_settings(monkeypatch, tmp_path, storage_driver="s3", storage_s3_bucket="")
    with pytest.raises(ValueError, match="STORAGE_S3_BUCKET"):
        build_storage()
    with pytest.raises(ValueError, match="STORAGE_S3_BUCKET"):
        S3StorageAdapter(bucket="", client=FakeS3Client())


@pytest.mark.parametrize("access_key_id,secret_access_key", [(FAKE_SECRET, ""), ("", FAKE_SECRET)])
def test_half_credential_pair_build_fails(access_key_id, secret_access_key):
    with pytest.raises(ValueError) as excinfo:
        S3StorageAdapter(
            bucket="bkt",
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            client=FakeS3Client(),
        )
    message = str(excinfo.value)
    assert "STORAGE_S3_ACCESS_KEY_ID" in message
    assert "STORAGE_S3_SECRET_ACCESS_KEY" in message


def test_both_credentials_absent_pass_no_explicit_keys(monkeypatch):
    from src.storage import s3 as s3_module

    captured = {}

    def fake_builder(**kwargs):
        captured.update(kwargs)
        return FakeS3Client()

    monkeypatch.setattr(s3_module, "build_s3_client", fake_builder)
    adapter = S3StorageAdapter(bucket="bkt", access_key_id="", secret_access_key="")
    assert isinstance(adapter, S3StorageAdapter)
    assert captured["access_key_id"] in ("", None)
    assert captured["secret_access_key"] in ("", None)


def test_real_client_resolves_ambient_env_credentials(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "ambient-access-key-for-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", FAKE_SECRET)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/nonexistent-sproutkit-test-creds")
    monkeypatch.setenv("AWS_CONFIG_FILE", "/nonexistent-sproutkit-test-config")
    client = build_s3_client(
        endpoint="https://example.com",
        region="us-east-1",
        path_style=True,
        access_key_id="",
        secret_access_key="",
    )
    credentials = client._request_signer._credentials.get_frozen_credentials()
    assert credentials.access_key == "ambient-access-key-for-test"
    assert credentials.secret_key == FAKE_SECRET


@pytest.mark.parametrize(
    "path_style,expected_prefix",
    [
        (True, "https://example.com/test-bucket/doc.pdf?"),
        (False, "https://test-bucket.example.com/doc.pdf?"),
    ],
)
async def test_addressing_style_presigned_url_form(path_style, expected_prefix):
    client = build_s3_client(
        endpoint="https://example.com",
        region="us-east-1",
        path_style=path_style,
        access_key_id="offline-access-key",
        secret_access_key=FAKE_SECRET,
    )
    adapter = S3StorageAdapter(bucket="test-bucket", client=client)

    async def fake_head(key):
        return StoredObject(key, 1, "text/plain", "0" * 64, "etag")

    adapter.head = fake_head  # type: ignore[method-assign]
    url = await adapter.signed_url("doc.pdf", download_name="report.pdf")
    assert url.startswith(expected_prefix), url
    assert "X-Amz-Signature=" in url  # SigV4 presign, not SigV2 query auth


# AC-3: write path, threshold, checksums


async def test_fake_put_bytes_roundtrip_metadata_and_checksum():
    client = FakeS3Client()
    adapter = make_adapter(client)
    data = b"hello storage"
    obj = await adapter.put("docs/a.txt", data, content_type="text/plain")
    assert obj.key == "docs/a.txt"
    assert obj.size == len(data)
    assert obj.content_type == "text/plain"
    assert obj.sha256 == hashlib.sha256(data).hexdigest()
    assert obj.etag and '"' not in obj.etag
    calls = client.calls_for("put_object")
    assert len(calls) == 1
    expected_checksum = base64.b64encode(hashlib.sha256(data).digest()).decode()
    assert calls[0]["ChecksumSHA256"] == expected_checksum
    assert calls[0]["Metadata"] == {"sha256": obj.sha256}
    head = await adapter.head("docs/a.txt")
    assert head == obj
    assert await _join(adapter.get("docs/a.txt")) == data


async def test_fake_put_stream_roundtrip():
    client = FakeS3Client()
    adapter = make_adapter(client)
    obj = await adapter.put("blob.bin", _stream([b"ab", b"", b"cd"]))
    assert obj.size == 4
    assert obj.sha256 == hashlib.sha256(b"abcd").hexdigest()
    assert await _join(adapter.get("blob.bin")) == b"abcd"


async def test_threshold_boundary_single_vs_multipart():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    await adapter.put("below", b"x" * 1023)
    assert len(client.calls_for("put_object")) == 1
    assert len(client.calls_for("create_multipart_upload")) == 0
    await adapter.put("at", b"x" * 1024)
    assert len(client.calls_for("create_multipart_upload")) == 1
    assert len(client.calls_for("put_object")) == 1


async def test_threshold_setting_moves_boundary():
    payload = b"y" * 2000
    client = FakeS3Client()
    single = make_adapter(client, multipart_threshold_bytes=3000)
    await single.put("k", payload)
    assert len(client.calls_for("put_object")) == 1
    assert len(client.calls_for("create_multipart_upload")) == 0
    multi = make_adapter(client, multipart_threshold_bytes=1000)
    await multi.put("k2", payload)
    assert len(client.calls_for("create_multipart_upload")) == 1


async def test_multipart_per_part_checksums_captured():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    data = b"z" * 2048
    await adapter.put("multi", data)
    assert len(client.calls_for("upload_part")) == 1
    expected = base64.b64encode(hashlib.sha256(data).digest()).decode()
    assert client.part_checksums == [expected]
    creates = client.calls_for("create_multipart_upload")
    assert creates[0]["Metadata"] == {"sha256": hashlib.sha256(data).hexdigest()}


async def test_threshold_below_min_part_keeps_parts_at_least_5mib():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    payload_chunks = [bytes([i % 256]) * (1024 * 1024) for i in range(6)]

    async def big_stream():
        for chunk in payload_chunks:
            yield chunk

    obj = await adapter.put("big", big_stream())
    assert obj.size == 6 * 1024 * 1024
    sizes = [len(body) for _, body in client.part_bodies]
    assert sizes == [5 * 1024 * 1024, 1024 * 1024]
    assert all(size >= 5 * 1024 * 1024 for size in sizes[:-1])


async def test_empty_stream_roundtrips_single():
    client = FakeS3Client()
    adapter = make_adapter(client)
    obj = await adapter.put("empty", _stream([]))
    assert obj.size == 0
    assert obj.sha256 == hashlib.sha256(b"").hexdigest()
    assert len(client.calls_for("put_object")) == 1
    assert await _join(adapter.get("empty")) == b""


# AC-5: retry classification and spool rewind


def test_backoff_delay_doubles_with_bounded_jitter():
    base = 0.1
    for attempt in (0, 1, 2):
        low = base * (2**attempt)
        high = low * 2
        for _ in range(50):
            delay = _backoff_delay(attempt, base)
            assert low <= delay < high


async def test_transient_failure_clearing_within_bound_succeeds():
    client = FakeS3Client()
    client.seed("k", b"v")
    adapter = make_adapter(client)
    client.failures["head_object"] = [
        ConnectionError("connection reset"),
        client_error("ServiceUnavailable", 503),
    ]
    obj = await adapter.head("k")
    assert obj.size == 1
    assert len(client.calls_for("head_object")) == 3


async def test_persistent_transient_raises_after_exactly_four_attempts():
    client = FakeS3Client()
    client.seed("k", b"v")
    adapter = make_adapter(client)
    client.failures["head_object"] = [TimeoutError("timed out")] * 10
    with pytest.raises(StorageUnavailable):
        await adapter.head("k")
    assert len(client.calls_for("head_object")) == 4


async def test_definitive_404_not_retried():
    client = FakeS3Client()
    adapter = make_adapter(client)
    with pytest.raises(NotFound):
        await adapter.head("missing")
    assert len(client.calls_for("head_object")) == 1


async def test_403_present_key_access_denied_one_attempt():
    client = FakeS3Client()
    client.seed("k", b"v")
    adapter = make_adapter(client)
    client.failures["head_object"] = [client_error("AccessDenied", 403)]
    with pytest.raises(AccessDenied):
        await adapter.head("k")
    assert len(client.calls_for("head_object")) == 1


async def test_403_absent_key_probe_maps_not_found():
    client = FakeS3Client()
    adapter = make_adapter(client)
    client.failures["head_object"] = [client_error("AccessDenied", 403)]
    with pytest.raises(NotFound):
        await adapter.head("missing")
    assert len(client.calls_for("head_object")) == 1
    assert len(client.calls_for("list_objects_v2")) == 1


async def test_403_probe_denied_maps_access_denied():
    client = FakeS3Client()
    adapter = make_adapter(client)
    client.failures["head_object"] = [client_error("AccessDenied", 403)]
    client.failures["list_objects_v2"] = [client_error("AccessDenied", 403)]
    with pytest.raises(AccessDenied):
        await adapter.head("missing")


async def test_multipart_part_retried_under_same_bound():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    client.failures["upload_part"] = [ConnectionError("flaky part")]
    obj = await adapter.put("k", b"x" * 2048)
    assert obj.size == 2048
    assert len(client.calls_for("upload_part")) == 2


async def test_single_put_spool_rewound_per_attempt():
    client = FakeS3Client()
    adapter = make_adapter(client)
    payload = b"rewind-me-" * 100
    client.failures["put_object"] = [ConnectionError("first attempt drops")]
    obj = await adapter.put("k", _stream([payload[:100], payload[100:]]))
    assert obj.size == len(payload)
    assert client.put_bodies == [payload, payload]


async def test_source_stream_failure_mid_spool_no_upload():
    client = FakeS3Client()
    adapter = make_adapter(client)

    async def failing():
        yield b"partial"
        raise RuntimeError("stream exploded SECRET")

    with pytest.raises(StorageUnavailable) as excinfo:
        await adapter.put("k", failing())
    assert "SECRET" not in str(excinfo.value)
    assert client.calls_for("put_object") == []
    assert client.calls_for("create_multipart_upload") == []


async def test_source_stream_failure_above_multipart_threshold_no_upload():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)

    async def failing():
        yield b"x" * 4096
        raise RuntimeError("stream exploded")

    with pytest.raises(StorageUnavailable):
        await adapter.put("k", failing())
    assert client.calls_for("create_multipart_upload") == []
    assert client.calls_for("put_object") == []


# AC-6: multipart abort; AC-8: readiness


async def _failed_multipart_put(client, adapter, key, payload):
    with pytest.raises(StorageUnavailable):
        await adapter.put(key, payload)


async def test_multipart_part_failure_aborts_and_preserves_previous():
    client = FakeS3Client()
    client.seed("k", b"previous")
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    client.failures["upload_part"] = [client_error("EntityTooSmall", 400)]
    await _failed_multipart_put(client, adapter, "k", b"x" * 2048)
    assert len(client.abort_calls) == 1
    assert client.complete_calls == 0
    assert client.store["k"]["data"] == b"previous"


async def test_multipart_part_failure_new_key_stays_absent():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    client.failures["upload_part"] = [client_error("EntityTooSmall", 400)]
    await _failed_multipart_put(client, adapter, "new-key", b"x" * 2048)
    assert len(client.abort_calls) == 1
    assert "new-key" not in client.store


async def test_multipart_transient_exhausted_aborts_once():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    client.failures["upload_part"] = [ConnectionError("part down")] * 10
    await _failed_multipart_put(client, adapter, "k", b"x" * 2048)
    assert len(client.calls_for("upload_part")) == 4
    assert len(client.abort_calls) == 1
    assert client.complete_calls == 0
    assert "k" not in client.store


async def test_failing_abort_still_raises_original_error():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    client.abort_fails = True
    client.failures["upload_part"] = [client_error("EntityTooSmall", 400)]
    await _failed_multipart_put(client, adapter, "k", b"x" * 2048)
    assert len(client.abort_calls) == 1


async def _cancel_blocked_multipart(client, adapter, key, payload):
    client.part_entered.clear()
    client.part_release.clear()
    client.block_parts = True
    task = asyncio.create_task(adapter.put(key, _stream([payload])))
    try:
        entered = await asyncio.to_thread(client.part_entered.wait, 5)
        assert entered
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        client.part_release.set()
        client.block_parts = False


async def test_cancellation_during_multipart_part_aborts():
    client = FakeS3Client()
    client.seed("k", b"previous")
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    await _cancel_blocked_multipart(client, adapter, "k", b"x" * 2048)
    assert len(client.abort_calls) == 1
    assert client.complete_calls == 0
    assert client.store["k"]["data"] == b"previous"


async def test_ready_true_on_head_bucket_success():
    client = FakeS3Client()
    adapter = make_adapter(client)
    assert await adapter.ready() is True


@pytest.mark.parametrize(
    "setup",
    ["missing-bucket", "forbidden", "connection"],
)
async def test_ready_false_on_service_failures(setup):
    client = FakeS3Client(bucket_exists=setup != "missing-bucket")
    if setup == "forbidden":
        client.failures["head_bucket"] = [client_error("AccessDenied", 403)]
    if setup == "connection":
        client.failures["head_bucket"] = [ConnectionError("connection refused")]
    adapter = make_adapter(client)
    assert await adapter.ready() is False


async def test_ready_false_within_bounded_time_when_service_sleeps():
    client = FakeS3Client()
    client.head_bucket_sleep = 0.4
    adapter = make_adapter(client, readiness_timeout_seconds=0.05)
    started = time.monotonic()
    assert await adapter.ready() is False
    assert time.monotonic() - started < 0.35


async def test_local_and_memory_ready_default_true(tmp_path):
    assert await LocalStorageAdapter(root=tmp_path / "store").ready() is True
    assert await MemoryStorageAdapter().ready() is True


# AC-4: streaming reads and spool cleanup


async def test_fake_get_open_chunks_and_early_exit_releases():
    client = FakeS3Client()
    adapter = make_adapter(client)
    await adapter.put("k", b"0123456789")
    assert await _join(adapter.get("k", chunk_size=2)) == b"0123456789"
    async with adapter.open("k", chunk_size=2) as chunks:
        assert await chunks.__anext__() == b"01"
    assert client.get_bodies[-1].closed is True
    assert await _join(adapter.get("k")) == b"0123456789"


async def test_fake_get_aclose_releases_on_early_exit():
    client = FakeS3Client()
    adapter = make_adapter(client)
    await adapter.put("k", b"0123456789")
    iterator = adapter.get("k", chunk_size=2)
    assert await iterator.__anext__() == b"01"
    await iterator.aclose()
    assert client.get_bodies[-1].closed is True


async def test_fake_blocking_body_read_does_not_stall_event_loop():
    client = FakeS3Client()
    client.body_read_sleep = 0.3
    adapter = make_adapter(client)
    await adapter.put("k", b"0123456789")
    ticks = 0
    stopped = False

    async def heartbeat():
        nonlocal ticks
        while not stopped:
            ticks += 1
            await asyncio.sleep(0.01)

    task = asyncio.create_task(heartbeat())
    try:
        iterator = adapter.get("k", chunk_size=2)
        first = await iterator.__anext__()
    finally:
        stopped = True
        await task
    assert first == b"01"
    assert ticks >= 5
    await iterator.aclose()


async def test_fake_body_read_error_maps_unavailable_after_close_no_retry():
    client = FakeS3Client()
    client.body_fail_on_read = 2
    adapter = make_adapter(client)
    await adapter.put("k", b"0123456789")
    iterator = adapter.get("k", chunk_size=2)
    assert await iterator.__anext__() == b"01"
    with pytest.raises(StorageUnavailable):
        await iterator.__anext__()
    assert client.get_bodies[-1].closed is True
    assert len(client.calls_for("get_object")) == 1


async def test_streamed_multipart_part_sizes_bounded():
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    one_mib = b"m" * (1024 * 1024)

    async def stream():
        for _ in range(6):
            yield one_mib

    obj = await adapter.put("big", stream())
    assert obj.size == 6 * 1024 * 1024
    sizes = [len(body) for _, body in client.part_bodies]
    assert sizes == [5 * 1024 * 1024, 1024 * 1024]
    assert all(size <= 5 * 1024 * 1024 for size in sizes)


@pytest.fixture
def spool_dir(tmp_path, monkeypatch):
    directory = tmp_path / "spool"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


async def test_spool_cleaned_after_source_stream_failure(spool_dir):
    client = FakeS3Client()
    adapter = make_adapter(client)

    async def failing():
        yield b"partial"
        raise RuntimeError("boom")

    with pytest.raises(StorageUnavailable):
        await adapter.put("k", failing())
    assert list(spool_dir.iterdir()) == []


async def test_spool_cleaned_after_failed_put_object(spool_dir):
    client = FakeS3Client()
    adapter = make_adapter(client)
    client.failures["put_object"] = [client_error("BadRequest", 400)]
    with pytest.raises(StorageUnavailable):
        await adapter.put("k", _stream([b"data"]))
    assert list(spool_dir.iterdir()) == []


async def test_spool_cleaned_after_cancellation_during_spool(spool_dir):
    client = FakeS3Client()
    adapter = make_adapter(client)
    started = asyncio.Event()

    async def gated():
        yield b"chunk"
        started.set()
        await asyncio.Event().wait()
        yield b"never"  # pragma: no cover

    task = asyncio.create_task(adapter.put("k", gated()))
    await asyncio.wait_for(started.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert list(spool_dir.iterdir()) == []


async def test_spool_cleaned_after_cancellation_during_upload(spool_dir):
    client = FakeS3Client()
    adapter = make_adapter(client, multipart_threshold_bytes=1024)
    await _cancel_blocked_multipart(client, adapter, "k", b"x" * 2048)
    assert list(spool_dir.iterdir()) == []


async def test_spool_mkstemp_oserror_maps_to_unavailable(monkeypatch):
    adapter = make_adapter(FakeS3Client())

    def boom(*args, **kwargs):
        raise OSError("no spool")

    monkeypatch.setattr(tempfile, "mkstemp", boom)
    with pytest.raises(StorageUnavailable):
        await adapter.put("k", _stream([b"data"]))


async def test_spool_mkstemp_permission_error_maps_to_access_denied(monkeypatch):
    adapter = make_adapter(FakeS3Client())

    def boom(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(tempfile, "mkstemp", boom)
    with pytest.raises(AccessDenied):
        await adapter.put("k", _stream([b"data"]))


# This process's open fds: /proc/self/fd on Linux, /dev/fd on macOS.
_FD_DIR = "/proc/self/fd" if os.path.isdir("/proc/self/fd") else "/dev/fd"


async def test_spool_fdopen_failure_closes_fd_and_maps_unavailable(monkeypatch, spool_dir):
    adapter = make_adapter(FakeS3Client())
    recorded: dict[str, int] = {}

    def boom(fd, mode="r", *args, **kwargs):
        recorded["fd"] = fd
        raise OSError("fdopen boom")

    # Record os.close calls (delegating to the real one) so the test proves
    # the spool fd was closed; an fd-directory listing alone cannot, since
    # the listing's own fd reuses the just-closed number.
    real_close = os.close
    close_calls: list[int] = []

    def recording_close(fd, *args, **kwargs):
        close_calls.append(fd)
        return real_close(fd, *args, **kwargs)

    monkeypatch.setattr(os, "fdopen", boom)
    monkeypatch.setattr(os, "close", recording_close)
    before = set(os.listdir(_FD_DIR))
    with pytest.raises(StorageUnavailable):
        await adapter.put("k", _stream([b"data"]))
    after = set(os.listdir(_FD_DIR))
    assert recorded["fd"] in close_calls
    assert len(after) == len(before)
    assert list(spool_dir.iterdir()) == []


# AC-7 / AC-10: presigning, public URL, sanitised logging


async def test_signed_url_passes_expiry_and_disposition():
    client = FakeS3Client()
    adapter = make_adapter(client)
    await adapter.put("doc.pdf", b"%PDF")
    url = await adapter.signed_url("doc.pdf", expires_seconds=60, download_name="a.pdf")
    assert len(client.presign_calls) == 1
    call = client.presign_calls[0]
    assert call["method"] == "get_object"
    assert call["ExpiresIn"] == 60
    assert call["Params"]["ResponseContentDisposition"] == 'attachment; filename="a.pdf"'
    assert url.startswith("https://fake-s3.example/test-bucket/doc.pdf?")


async def test_signed_url_absent_key_not_found_without_presigning():
    client = FakeS3Client()
    adapter = make_adapter(client)
    with pytest.raises(NotFound):
        await adapter.signed_url("missing.pdf")
    assert client.presign_calls == []


def test_public_url_only_from_configured_base():
    client = FakeS3Client()
    with_base = make_adapter(client, public_base_url="https://cdn.example.com/files/")
    assert with_base.public_url("a.txt") == "https://cdn.example.com/files/a.txt"
    without_base = make_adapter(client)
    url = without_base.public_url("a.txt")
    assert url == "/a.txt"
    assert "fake-s3.example" not in url
    assert "test-bucket" not in url


async def test_success_log_line_carries_op_key_size_outcome_duration(caplog):
    client = FakeS3Client()
    adapter = make_adapter(client)
    with caplog.at_level(logging.INFO, logger="src.storage.s3"):
        await adapter.put("logged.txt", b"12345")
    messages = [record.message for record in caplog.records]
    assert any(
        "op=put" in m
        and "key=logged.txt" in m
        and "size=5" in m
        and "outcome=ok" in m
        and "duration_ms=" in m
        for m in messages
    ), messages


async def test_failure_logs_and_exception_are_sanitised(caplog):
    client = FakeS3Client()
    adapter = make_adapter(client)
    secret = "SECRET-KEY-VALUE"
    signed = "https://signed.example/bucket/key?X-Amz-Signature=deadbeefsignature"
    client.failures["put_object"] = [
        client_error("BadRequest", 400, f"failed for {secret} at {signed}")
    ]
    with caplog.at_level(logging.INFO, logger="src.storage.s3"):
        with pytest.raises(StorageUnavailable) as excinfo:
            await adapter.put("logged.txt", b"12345")
    assert secret not in str(excinfo.value)
    assert signed not in str(excinfo.value)
    assert "deadbeefsignature" not in str(excinfo.value)
    assert secret not in caplog.text
    assert "signed.example" not in caplog.text
    assert "deadbeefsignature" not in caplog.text
    failure_lines = [r.message for r in caplog.records if "outcome=StorageUnavailable" in r.message]
    assert failure_lines, caplog.text


def test_build_s3_client_suppresses_botocore_debug_logging(monkeypatch):
    names = ("botocore", "botocore.auth", "botocore.awsrequest", "botocore.parsers", "urllib3")
    for name in names:
        monkeypatch.setattr(logging.getLogger(name), "level", logging.DEBUG)
    build_s3_client(
        endpoint="https://example.com",
        region="us-east-1",
        path_style=True,
        access_key_id="offline-access-key",
        secret_access_key=FAKE_SECRET,
    )
    for name in names:
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING, name


async def test_debug_s3_put_attempt_leaks_no_signature_material(caplog, monkeypatch):
    access_key = "AKIA-TEST-ACCESS-KEY"
    secret = "test-secret-value-do-not-log"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    botocore_logger = logging.getLogger("botocore")
    monkeypatch.setattr(botocore_logger, "level", logging.DEBUG)
    adapter = S3StorageAdapter(
        bucket="bkt",
        endpoint=f"http://127.0.0.1:{port}",
        region="us-east-1",
        path_style=True,
        access_key_id=access_key,
        secret_access_key=secret,
        retry_base_seconds=0.01,
    )
    assert botocore_logger.level == logging.WARNING
    with caplog.at_level(logging.DEBUG, logger="src.storage.s3"):
        with pytest.raises(StorageUnavailable):
            await adapter.put("k.txt", b"data")
    assert "Authorization" not in caplog.text
    assert "Signature=" not in caplog.text
    assert "X-Amz-Signature" not in caplog.text
    assert access_key not in caplog.text
    assert secret not in caplog.text


# AC-9: real Garage cases


def _cleanup_real_bucket(raw, bucket: str) -> None:
    try:
        resp = raw.list_multipart_uploads(Bucket=bucket)
        for upload in resp.get("Uploads") or []:
            raw.abort_multipart_upload(
                Bucket=bucket, Key=upload["Key"], UploadId=upload["UploadId"]
            )
        token = None
        while True:
            call = {"Bucket": bucket, "Prefix": ""}
            if token:
                call["ContinuationToken"] = token
            page = raw.list_objects_v2(**call)
            keys = [c["Key"] for c in page.get("Contents") or []]
            if keys:
                raw.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in keys]})
            if not page.get("IsTruncated"):
                break
            token = page.get("NextContinuationToken")
        raw.delete_bucket(Bucket=bucket)
    except Exception:
        pass


@pytest.fixture
def real_s3():
    env = s3_contract_env()
    raw = s3_test_client(env)
    bucket = f"sproutkit-it-{uuid.uuid4().hex[:12]}"
    raw.create_bucket(Bucket=bucket)
    yield env, bucket, raw
    _cleanup_real_bucket(raw, bucket)


def _real_adapter(env, bucket, **overrides):
    kwargs = {
        "bucket": bucket,
        "endpoint": env["endpoint"],
        "region": env["region"],
        "path_style": True,
        "access_key_id": env["access_key_id"],
        "secret_access_key": env["secret_access_key"],
        "retry_base_seconds": 0.05,
    }
    kwargs.update(overrides)
    return S3StorageAdapter(**kwargs)


def _pattern_bytes(total: int) -> bytes:
    chunk = bytes(range(256)) * 4096  # 1 MiB
    reps, rem = divmod(total, len(chunk))
    return chunk * reps + chunk[:rem]


async def test_real_multipart_roundtrip_and_overwrite(real_s3):
    env, bucket, _raw = real_s3
    adapter = _real_adapter(env, bucket, multipart_threshold_bytes=1024)
    payload = _pattern_bytes(5 * 1024 * 1024 + 4096)
    obj = await adapter.put("big.bin", payload, content_type="application/octet-stream")
    assert obj.size == len(payload)
    assert obj.sha256 == hashlib.sha256(payload).hexdigest()
    head = await adapter.head("big.bin")
    assert head.sha256 == obj.sha256 and head.etag == obj.etag
    assert await _join(adapter.get("big.bin")) == payload
    await adapter.put("big.bin", b"small")
    assert await _join(adapter.get("big.bin")) == b"small"
    assert (await adapter.head("big.bin")).size == 5


async def test_real_presigned_fetch_before_and_after_expiry(real_s3):
    env, bucket, _raw = real_s3
    adapter = _real_adapter(env, bucket)
    await adapter.put("doc.pdf", b"%PDF-real")
    url = await adapter.signed_url("doc.pdf", expires_seconds=60, download_name="report.pdf")
    async with httpx.AsyncClient(timeout=10) as http:
        resp = await http.get(url)
        assert resp.status_code == 200
        assert resp.content == b"%PDF-real"
        assert 'filename="report.pdf"' in resp.headers["content-disposition"]
        expiring = await adapter.signed_url("doc.pdf", expires_seconds=1)
        await asyncio.sleep(1.3)
        expired_resp = await http.get(expiring)
        assert expired_resp.status_code != 200


async def test_real_unauthenticated_get_refused(real_s3):
    env, bucket, _raw = real_s3
    adapter = _real_adapter(env, bucket)
    await adapter.put("secret.txt", b"private")
    async with httpx.AsyncClient(timeout=10) as http:
        resp = await http.get(f"{env['endpoint']}/{bucket}/secret.txt")
    assert resp.status_code in (401, 403)


async def test_real_prefix_applied_to_stored_keys(real_s3):
    env, bucket, raw = real_s3
    adapter = _real_adapter(env, bucket, prefix="pre")
    obj = await adapter.put("a.txt", b"v")
    assert obj.key == "pre/a.txt"
    head = raw.head_object(Bucket=bucket, Key="pre/a.txt")
    assert head["ContentLength"] == 1
    with pytest.raises(ClientError):
        raw.head_object(Bucket=bucket, Key="a.txt")


class _FailSecondPart:
    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def upload_part(self, **kwargs):
        if kwargs["PartNumber"] == 2:
            raise ConnectionError("forced part 2 failure")
        return self._real.upload_part(**kwargs)


class _BlockFirstPart:
    def __init__(self, real):
        self._real = real
        self.entered = threading.Event()
        self.release = threading.Event()

    def __getattr__(self, name):
        return getattr(self._real, name)

    def upload_part(self, **kwargs):
        if kwargs["PartNumber"] == 1 and not self.entered.is_set():
            self.entered.set()
            self.release.wait(timeout=10)
            raise ConnectionError("blocked part released after cancellation")
        return self._real.upload_part(**kwargs)


def _assert_no_residue(raw, bucket: str, key: str) -> None:
    with pytest.raises(ClientError):
        raw.head_object(Bucket=bucket, Key=key)
    listed = raw.list_objects_v2(Bucket=bucket, Prefix=key)
    assert not listed.get("Contents")
    uploads = raw.list_multipart_uploads(Bucket=bucket, Prefix=key)
    assert not uploads.get("Uploads")


async def test_real_failed_multipart_leaves_no_residue(real_s3):
    env, bucket, raw = real_s3
    payload = _pattern_bytes(5 * 1024 * 1024 + 1024 * 1024)
    proxy = _FailSecondPart(s3_test_client(env))
    adapter = _real_adapter(env, bucket, multipart_threshold_bytes=1024, client=proxy)
    with pytest.raises(StorageUnavailable):
        await adapter.put("new-key", payload)
    _assert_no_residue(raw, bucket, "new-key")
    real_adapter = _real_adapter(env, bucket)
    await real_adapter.put("kept", b"previous-value")
    with pytest.raises(StorageUnavailable):
        await adapter.put("kept", payload)
    body = raw.get_object(Bucket=bucket, Key="kept")["Body"].read()
    assert body == b"previous-value"


async def test_real_cancelled_multipart_leaves_no_residue(real_s3):
    env, bucket, raw = real_s3
    payload = _pattern_bytes(5 * 1024 * 1024 + 1024 * 1024)
    proxy = _BlockFirstPart(s3_test_client(env))
    adapter = _real_adapter(env, bucket, multipart_threshold_bytes=1024, client=proxy)
    task = asyncio.create_task(adapter.put("new-key", payload))
    try:
        entered = await asyncio.to_thread(proxy.entered.wait, 10)
        assert entered
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        proxy.release.set()
    _assert_no_residue(raw, bucket, "new-key")
