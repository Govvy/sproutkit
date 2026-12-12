"""S3-compatible storage driver (#1847): boto3 sync client in threads.

One `asyncio.to_thread` per SDK call; the driver's own retry loop is
the only retry layer (botocore retries are disabled at client
construction). Streams spool to a temp file with incremental SHA-256
(same pattern as the local driver), uploads below the multipart
threshold go in a single `put_object`, larger ones use manual
multipart with per-part SHA-256 checksums. The SHA-256 is persisted as
object metadata `sha256`; the etag is the service-provided value.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import random
import tempfile
import time
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import AbstractAsyncContextManager
from typing import BinaryIO

from src.storage.base import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_CONTENT_TYPE,
    DEFAULT_PAGE_SIZE,
    AccessDenied,
    ListPage,
    NotFound,
    StorageAdapter,
    StorageUnavailable,
    StoredObject,
)

logger = logging.getLogger(__name__)

_MIN_PART_SIZE = 5 * 1024 * 1024
_MAX_ATTEMPTS = 4

_NOTFOUND_CODES = {"NoSuchKey", "NotFound", "404"}
_ACCESS_CODES = {
    "AccessDenied",
    "AccessDeniedException",
    "Forbidden",
    "InvalidAccessKeyId",
    "SignatureDoesNotMatch",
    "403",
}
_TRANSIENT_CODES = {
    "Throttling",
    "ThrottlingException",
    "RequestThrottled",
    "SlowDown",
    "RequestTimeout",
    "ServiceUnavailable",
    "InternalError",
    "PriorRequestNotComplete",
}
_TRANSIENT_EXCEPTION_NAMES = {
    "EndpointConnectionError",
    "ConnectTimeoutError",
    "ReadTimeoutError",
    "ConnectionClosedError",
    "NewConnectionError",
}


def _error_info(exc: Exception) -> tuple[str, int | None]:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = str((response.get("Error") or {}).get("Code") or "")
        status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
        return code, int(status) if isinstance(status, int) else None
    return "", None


def _classify(exc: Exception) -> str:
    """Map a failure to `transient` / `notfound` / `access` / `unavailable`."""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return "transient"
    if type(exc).__name__ in _TRANSIENT_EXCEPTION_NAMES:
        return "transient"
    code, status = _error_info(exc)
    if code in _NOTFOUND_CODES or (status == 404 and code in ("", "404")):
        return "notfound"
    if code in _ACCESS_CODES or status == 403:
        return "access"
    if code in _TRANSIENT_CODES or status == 429 or (status is not None and status >= 500):
        return "transient"
    return "unavailable"


def _is_permission_403(exc: Exception) -> bool:
    code, status = _error_info(exc)
    return status == 403 or code in ("403", "AccessDenied")


def _typed_error(exc: Exception) -> StorageUnavailable | NotFound | AccessDenied:
    kind = _classify(exc)
    if kind == "notfound":
        return NotFound("storage key not found")
    if kind == "access":
        return AccessDenied("storage access denied")
    return StorageUnavailable("storage unavailable")


def _backoff_delay(attempt: int, base_seconds: float) -> float:
    delay = base_seconds * (2**attempt)
    return delay + random.uniform(0, delay)


def _strip_etag(etag: object) -> str:
    text = str(etag or "").strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        text = text[1:-1]
    return text


def _checksum_b64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


def build_s3_client(
    *,
    endpoint: str,
    region: str,
    path_style: bool,
    access_key_id: str,
    secret_access_key: str,
):
    """Build a real boto3 S3 client (lazy import; no network here).

    `s3v4` is required for presigning: boto3 otherwise presigns with
    SigV2 query auth, which Garage rejects as anonymous.
    """
    import boto3
    from botocore.config import Config

    # App DEBUG (root logger) must not enable botocore DEBUG, which logs
    # signed Authorization headers (FR-015/AC-10). App loggers untouched.
    for _name in (
        "botocore",
        "botocore.auth",
        "botocore.awsrequest",
        "botocore.parsers",
        "urllib3",
    ):
        logging.getLogger(_name).setLevel(logging.WARNING)
    config = Config(
        s3={"addressing_style": "path" if path_style else "virtual"},
        signature_version="s3v4",
        retries={"max_attempts": 0},
        request_checksum_calculation="when_required",
        connect_timeout=3,
        read_timeout=10,
    )
    return boto3.client(
        "s3",
        endpoint_url=endpoint or None,
        region_name=region or "us-east-1",
        aws_access_key_id=access_key_id or None,
        aws_secret_access_key=secret_access_key or None,
        config=config,
    )


class _OperationLog:
    """One sanitised log line per operation (never logs exceptions)."""

    def __init__(self, op: str, key: str) -> None:
        self._op = op
        self._key = key
        self._size: int | None = None
        self._started = 0.0

    def set_size(self, size: int) -> None:
        self._size = size

    async def __aenter__(self) -> _OperationLog:
        self._started = time.monotonic()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        duration_ms = int((time.monotonic() - self._started) * 1000)
        outcome = "ok" if exc_type is None else exc_type.__name__
        size = "-" if self._size is None else str(self._size)
        logger.info(
            "storage op=%s key=%s size=%s outcome=%s duration_ms=%d",
            self._op,
            self._key,
            size,
            outcome,
            duration_ms,
        )
        return False


class S3StorageAdapter(StorageAdapter):
    def __init__(
        self,
        *,
        bucket: str = "",
        endpoint: str = "",
        region: str = "us-east-1",
        path_style: bool = True,
        access_key_id: str = "",
        secret_access_key: str = "",
        multipart_threshold_bytes: int = 8388608,
        client=None,
        retry_base_seconds: float = 0.1,
        readiness_timeout_seconds: float = 5.0,
        **kwargs,
    ) -> None:
        if not bucket:
            raise ValueError("STORAGE_S3_BUCKET is required for the s3 storage driver")
        if bool(access_key_id) ^ bool(secret_access_key):
            raise ValueError(
                "STORAGE_S3_ACCESS_KEY_ID and STORAGE_S3_SECRET_ACCESS_KEY must be "
                "set together (both set, or both empty to use the ambient "
                "credential chain)"
            )
        super().__init__(**kwargs)
        self.bucket = bucket
        self.endpoint = endpoint
        self.region = region or "us-east-1"
        self.path_style = path_style
        self.multipart_threshold_bytes = int(multipart_threshold_bytes)
        self.retry_base_seconds = float(retry_base_seconds)
        self.readiness_timeout_seconds = float(readiness_timeout_seconds)
        if client is None:
            client = build_s3_client(
                endpoint=endpoint,
                region=self.region,
                path_style=path_style,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
            )
        self.client = client

    # -- retry / error mapping ----------------------------------------

    def _operation(self, op: str, key: str) -> _OperationLog:
        return _OperationLog(op, key)

    async def _probe_missing(self, missing_key: str) -> None:
        try:
            resp = await asyncio.to_thread(
                lambda: self.client.list_objects_v2(
                    Bucket=self.bucket, Prefix=missing_key, MaxKeys=1
                )
            )
        except Exception:
            raise AccessDenied("storage access denied") from None
        keys = [c.get("Key") for c in resp.get("Contents") or []]
        if missing_key in keys:
            raise AccessDenied("storage access denied")
        raise NotFound("storage key not found")

    async def _call(self, fn, *, op: str, key: str, missing_key: str | None = None):
        for attempt in range(_MAX_ATTEMPTS):
            try:
                return await asyncio.to_thread(fn)
            except Exception as exc:
                kind = _classify(exc)
                if kind == "transient":
                    if attempt < _MAX_ATTEMPTS - 1:
                        await asyncio.sleep(_backoff_delay(attempt, self.retry_base_seconds))
                        continue
                    raise StorageUnavailable("storage unavailable") from None
                if kind == "notfound":
                    raise NotFound("storage key not found") from None
                if kind == "access":
                    if missing_key is not None and _is_permission_403(exc):
                        await self._probe_missing(missing_key)
                    raise AccessDenied("storage access denied") from None
                raise StorageUnavailable("storage unavailable") from None
        raise StorageUnavailable("storage unavailable")  # pragma: no cover

    def _stored_from_head(self, effective: str, resp: dict) -> StoredObject:
        metadata = {str(k).lower(): v for k, v in (resp.get("Metadata") or {}).items()}
        etag = _strip_etag(resp.get("ETag", ""))
        sha256 = str(metadata.get("sha256") or "")
        if not sha256 and len(etag) == 64 and all(c in "0123456789abcdef" for c in etag):
            sha256 = etag
        return StoredObject(
            key=effective,
            size=int(resp.get("ContentLength") or 0),
            content_type=resp.get("ContentType") or DEFAULT_CONTENT_TYPE,
            sha256=sha256,
            etag=etag,
        )

    # -- writes ----------------------------------------------------------

    async def _abort_best_effort(self, effective: str, upload_id: str) -> None:
        try:
            await asyncio.to_thread(
                lambda: self.client.abort_multipart_upload(
                    Bucket=self.bucket, Key=effective, UploadId=upload_id
                )
            )
        except Exception:
            logger.info("storage op=abort key=%s outcome=error duration_ms=0", effective)

    async def put(
        self,
        key: str,
        data: bytes | AsyncIterable[bytes],
        *,
        content_type: str | None = None,
    ) -> StoredObject:
        effective = self._effective(key)
        ctype = content_type or DEFAULT_CONTENT_TYPE
        async with self._operation("put", effective) as log:
            spool_path: str | None = None
            spool_fh: BinaryIO | None = None
            data_bytes: bytes | None = None
            try:
                if isinstance(data, (bytes, bytearray, memoryview)):
                    data_bytes = bytes(data)
                    digest = (await asyncio.to_thread(hashlib.sha256, data_bytes)).digest()
                    size = len(data_bytes)
                else:
                    hasher = hashlib.sha256()
                    size = 0
                    fd: int | None = None
                    try:
                        fd, spool_path = tempfile.mkstemp(prefix="sproutkit-spool-")
                        try:
                            spool_fh = os.fdopen(fd, "wb")
                        except BaseException:
                            # fdopen failed before taking ownership of fd.
                            try:
                                os.close(fd)
                            except OSError:
                                pass
                            fd = None
                            raise
                        fd = None
                        async for chunk in data:
                            payload = bytes(chunk)
                            hasher.update(payload)
                            size += len(payload)
                            await asyncio.to_thread(spool_fh.write, payload)
                        digest = hasher.digest()
                        await asyncio.to_thread(spool_fh.close)
                        spool_fh = await asyncio.to_thread(open, spool_path, "rb")
                    except asyncio.CancelledError:
                        raise
                    except PermissionError:
                        raise AccessDenied("storage access denied") from None
                    except Exception:
                        raise StorageUnavailable("storage unavailable") from None
                log.set_size(size)
                hex_digest = digest.hex()
                checksum = base64.b64encode(digest).decode()
                threshold = self.multipart_threshold_bytes
                if size == 0 or size < threshold:

                    def _single_put() -> dict:
                        if spool_fh is not None:
                            spool_fh.seek(0)
                        body = spool_fh if spool_fh is not None else data_bytes
                        return self.client.put_object(
                            Bucket=self.bucket,
                            Key=effective,
                            Body=body,
                            ContentType=ctype,
                            ChecksumSHA256=checksum,
                            Metadata={"sha256": hex_digest},
                        )

                    resp = await self._call(_single_put, op="put", key=effective)
                    return StoredObject(
                        effective, size, ctype, hex_digest, _strip_etag(resp.get("ETag", ""))
                    )
                create_resp = await self._call(
                    lambda: self.client.create_multipart_upload(
                        Bucket=self.bucket,
                        Key=effective,
                        ContentType=ctype,
                        Metadata={"sha256": hex_digest},
                    ),
                    op="put",
                    key=effective,
                )
                upload_id = create_resp["UploadId"]
                part_size = max(threshold, _MIN_PART_SIZE)
                parts: list[dict] = []
                try:
                    offset = 0
                    part_number = 1
                    while offset < size:
                        part_offset = offset
                        current_number = part_number

                        def _upload_part(
                            part_offset: int = part_offset,
                            current_number: int = current_number,
                        ) -> tuple[bytes, dict]:
                            if spool_fh is not None:
                                spool_fh.seek(part_offset)
                                part_data = spool_fh.read(part_size)
                            else:
                                assert data_bytes is not None
                                part_data = data_bytes[part_offset : part_offset + part_size]
                            part_resp = self.client.upload_part(
                                Bucket=self.bucket,
                                Key=effective,
                                UploadId=upload_id,
                                PartNumber=current_number,
                                Body=part_data,
                                ChecksumSHA256=_checksum_b64(part_data),
                            )
                            return part_data, part_resp

                        part_data, part_resp = await self._call(
                            _upload_part, op="put", key=effective
                        )
                        parts.append(
                            {
                                "ETag": part_resp.get("ETag", ""),
                                "PartNumber": current_number,
                            }
                        )
                        offset += len(part_data)
                        part_number += 1
                        if not part_data:
                            break
                    await self._call(
                        lambda: self.client.complete_multipart_upload(
                            Bucket=self.bucket,
                            Key=effective,
                            UploadId=upload_id,
                            MultipartUpload={"Parts": parts},
                        ),
                        op="put",
                        key=effective,
                    )
                except BaseException:
                    await self._abort_best_effort(effective, upload_id)
                    raise
                return await self._head_effective(effective)
            finally:
                if spool_fh is not None:
                    try:
                        spool_fh.close()
                    except Exception:
                        pass
                if spool_path is not None:
                    try:
                        os.unlink(spool_path)
                    except OSError:
                        pass

    # -- reads -----------------------------------------------------------

    def get(self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> AsyncIterator[bytes]:
        effective = self._effective(key)
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        return _S3Iterator(self, effective, chunk_size)

    def _open_effective(
        self, effective: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        self.validate_effective_key(effective)
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        return _S3Open(self, effective, chunk_size)

    def open(
        self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        return self._open_effective(self._effective(key), chunk_size=chunk_size)

    async def _head_effective(self, effective: str) -> StoredObject:
        self.validate_effective_key(effective)
        async with self._operation("head", effective):
            resp = await self._call(
                lambda: self.client.head_object(Bucket=self.bucket, Key=effective),
                op="head",
                key=effective,
                missing_key=effective,
            )
            return self._stored_from_head(effective, resp)

    async def head(self, key: str) -> StoredObject:
        return await self._head_effective(self._effective(key))

    async def exists(self, key: str) -> bool:
        try:
            await self.head(key)
        except NotFound:
            return False
        return True

    async def delete(self, key: str) -> None:
        effective = self._effective(key)
        async with self._operation("delete", effective):
            await self._call(
                lambda: self.client.delete_object(Bucket=self.bucket, Key=effective),
                op="delete",
                key=effective,
            )

    async def delete_prefix(self, prefix: str) -> int:
        effective = self._effective_prefix(prefix)
        count = 0
        async with self._operation("delete_prefix", effective) as log:
            token: str | None = None
            while True:
                call_kwargs: dict = {"Bucket": self.bucket, "Prefix": effective}
                if token:
                    call_kwargs["ContinuationToken"] = token
                resp = await self._call(
                    lambda call_kwargs=call_kwargs: self.client.list_objects_v2(**call_kwargs),
                    op="delete_prefix",
                    key=effective,
                )
                contents = resp.get("Contents") or []
                keys = [c["Key"] for c in contents]
                for start in range(0, len(keys), 1000):
                    batch = keys[start : start + 1000]
                    del_resp = await self._call(
                        lambda batch=batch: self.client.delete_objects(
                            Bucket=self.bucket,
                            Delete={"Objects": [{"Key": k} for k in batch]},
                        ),
                        op="delete_prefix",
                        key=effective,
                    )
                    errors = del_resp.get("Errors") or []
                    if errors:
                        code = str((errors[0] or {}).get("Code") or "")
                        if code in _ACCESS_CODES:
                            raise AccessDenied("storage access denied")
                        raise StorageUnavailable("storage unavailable")
                    count += len(batch)
                if not resp.get("IsTruncated"):
                    break
                token = resp.get("NextContinuationToken")
                if not token:
                    break
            log.set_size(count)
            return count

    async def list(
        self,
        prefix: str = "",
        *,
        page_size: int = DEFAULT_PAGE_SIZE,
        cursor: str | None = None,
    ) -> ListPage:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        effective = self._effective_prefix(prefix)
        async with self._operation("list", effective):
            call_kwargs: dict = {
                "Bucket": self.bucket,
                "Prefix": effective,
                "MaxKeys": page_size + 1,
            }
            if cursor is not None:
                call_kwargs["StartAfter"] = cursor
            resp = await self._call(
                lambda: self.client.list_objects_v2(**call_kwargs),
                op="list",
                key=effective,
            )
            contents = resp.get("Contents") or []
            has_more = len(contents) > page_size
            page_keys = [c["Key"] for c in contents[:page_size]]
            items = [await self._head_effective(k) for k in page_keys]
            next_cursor = page_keys[-1] if has_more and page_keys else None
            return ListPage(items, next_cursor)

    async def copy(self, source_key: str, destination_key: str) -> StoredObject:
        source = self._effective(source_key)
        destination = self._effective(destination_key)
        async with self._operation("copy", destination):
            await self._call(
                lambda: self.client.copy_object(
                    Bucket=self.bucket,
                    Key=destination,
                    CopySource={"Bucket": self.bucket, "Key": source},
                    MetadataDirective="COPY",
                ),
                op="copy",
                key=destination,
                missing_key=source,
            )
            return await self._head_effective(destination)

    async def signed_url(
        self,
        key: str,
        *,
        expires_seconds: int | None = None,
        download_name: str | None = None,
    ) -> str:
        effective = self._effective(key)
        ttl = self.signed_ttl_seconds if expires_seconds is None else expires_seconds
        async with self._operation("signed_url", effective):
            await self.head(key)
            params: dict = {"Bucket": self.bucket, "Key": effective}
            if download_name:
                params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
            try:
                url = self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=ttl)
            except Exception as exc:
                raise _typed_error(exc) from None
            return str(url)

    async def ready(self) -> bool:
        try:
            await asyncio.wait_for(
                asyncio.to_thread(lambda: self.client.head_bucket(Bucket=self.bucket)),
                timeout=self.readiness_timeout_seconds,
            )
        except Exception:
            return False
        return True


class _S3Iterator:
    """Async iterator over a streaming S3 body; any exit closes it."""

    def __init__(self, adapter: S3StorageAdapter, effective: str, chunk_size: int) -> None:
        self._adapter = adapter
        self._effective = effective
        self._chunk_size = chunk_size
        self._body = None

    def __aiter__(self) -> _S3Iterator:
        return self

    async def _ensure_open(self):
        if self._body is None:
            adapter = self._adapter
            resp = await adapter._call(
                lambda: adapter.client.get_object(Bucket=adapter.bucket, Key=self._effective),
                op="get",
                key=self._effective,
                missing_key=self._effective,
            )
            self._body = resp["Body"]
        return self._body

    async def __anext__(self) -> bytes:
        body = await self._ensure_open()
        try:
            chunk = await asyncio.to_thread(body.read, self._chunk_size)
        except Exception as exc:
            await self.aclose()
            raise _typed_error(exc) from None
        if not chunk:
            await self.aclose()
            raise StopAsyncIteration
        return chunk

    async def aclose(self) -> None:
        if self._body is not None:
            body, self._body = self._body, None
            close = getattr(body, "close", None)
            if close is not None:
                try:
                    await asyncio.to_thread(close)
                except Exception:
                    pass


class _S3Open(AbstractAsyncContextManager):
    def __init__(self, adapter: S3StorageAdapter, effective: str, chunk_size: int) -> None:
        self._iterator = _S3Iterator(adapter, effective, chunk_size)

    async def __aenter__(self) -> AsyncIterator[bytes]:
        await self._iterator._ensure_open()
        return self._iterator

    async def __aexit__(self, *exc) -> None:
        await self._iterator.aclose()
