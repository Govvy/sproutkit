"""Storage contract: one async interface, env-selected driver (#1846).

Callers pass logical keys; the configured prefix is applied inside every
operation. `get` returns an async iterator released by exhausting it;
`open` is an async context manager releasing the resource on exit even
if reading did not finish. Blocking I/O belongs in `asyncio.to_thread`
in the drivers, never on the event loop.
"""

from __future__ import annotations

import hashlib
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import jwt

DEFAULT_MAX_KEY_LENGTH = 1024
DEFAULT_PAGE_SIZE = 100
DEFAULT_SIGNED_TTL_SECONDS = 900
DEFAULT_CHUNK_SIZE = 64 * 1024
DEFAULT_CONTENT_TYPE = "application/octet-stream"
DOWNLOAD_PATH = "/api/v1/storage/download"


class StorageDriver(StrEnum):
    LOCAL = "local"
    MEMORY = "memory"
    S3 = "s3"


class StorageError(Exception):
    """Base for typed storage failures."""


class NotFound(StorageError):
    """The key does not exist (read/inspect/copy/sign of an absent key)."""


class AccessDenied(StorageError):
    """The underlying store refused access for permission reasons."""


class StorageUnavailable(StorageError):
    """The underlying store cannot be used at all."""


@dataclass(frozen=True)
class StoredObject:
    key: str
    size: int
    content_type: str
    sha256: str
    etag: str


@dataclass(frozen=True)
class ListPage:
    items: list[StoredObject]
    next_cursor: str | None = None


def _secret_key() -> str:
    from src.settings import settings

    return settings.secret_key


def mint_download_token(
    effective_key: str,
    *,
    expires_seconds: int,
    download_name: str | None = None,
) -> str:
    claims: dict[str, Any] = {
        "key": effective_key,
        "type": "storage_download",
        "exp": int(time.time()) + expires_seconds,
    }
    if download_name:
        claims["name"] = download_name
    return jwt.encode(claims, _secret_key(), algorithm="HS256")


def verify_download_token(token: str) -> dict[str, Any]:
    """Decode a signed download token; raises `jwt.InvalidTokenError`."""
    claims = jwt.decode(token, _secret_key(), algorithms=["HS256"], options={"require": ["exp"]})
    if claims.get("type") != "storage_download":
        raise jwt.InvalidTokenError("not a storage download token")
    return claims


class StorageAdapter(ABC):
    """Interface for storing and fetching objects by key."""

    def __init__(
        self,
        *,
        prefix: str = "",
        public_base_url: str = "",
        max_key_length: int = DEFAULT_MAX_KEY_LENGTH,
        signed_ttl_seconds: int = DEFAULT_SIGNED_TTL_SECONDS,
    ) -> None:
        self.prefix = prefix.strip("/")
        if ".." in self.prefix:
            raise ValueError(f"invalid storage prefix: {prefix!r}")
        self.public_base_url = public_base_url
        self.max_key_length = max_key_length
        self.signed_ttl_seconds = signed_ttl_seconds

    def validate_effective_key(self, effective_key: str) -> str:
        """Validate an already-prefixed key's shape, without a length limit.

        Signed-download tokens carry effective keys, which may exceed the
        logical-key length limit once the prefix is applied.
        """
        if not isinstance(effective_key, str) or not effective_key:
            raise ValueError("storage key must not be empty")
        if "\x00" in effective_key:
            raise ValueError("storage key must not contain a NUL byte")
        if effective_key.startswith("/"):
            raise ValueError(f"storage key must not start with '/': {effective_key!r}")
        if ".." in effective_key:
            raise ValueError(f"storage key must not contain '..': {effective_key!r}")
        if any(part in ("", ".", "..") for part in effective_key.split("/")):
            raise ValueError(f"storage key has an invalid component: {effective_key!r}")
        return effective_key

    def validate_key(self, key: str) -> str:
        if not isinstance(key, str) or not key:
            raise ValueError("storage key must not be empty")
        if len(key) > self.max_key_length:
            raise ValueError(f"storage key longer than {self.max_key_length} characters")
        return self.validate_effective_key(key)

    def _effective(self, key: str) -> str:
        self.validate_key(key)
        if self.prefix and key != self.prefix and not key.startswith(f"{self.prefix}/"):
            return f"{self.prefix}/{key}"
        return key

    def _effective_prefix(self, prefix: str) -> str:
        if prefix:
            if prefix.startswith("/"):
                raise ValueError(f"storage prefix must not start with '/': {prefix!r}")
            if ".." in prefix:
                raise ValueError(f"storage prefix must not contain '..': {prefix!r}")
            if len(prefix) > self.max_key_length:
                raise ValueError(f"storage prefix longer than {self.max_key_length} characters")
        if not self.prefix:
            return prefix
        if not prefix:
            return f"{self.prefix}/"
        if prefix == self.prefix or prefix.startswith(f"{self.prefix}/"):
            return prefix
        return f"{self.prefix}/{prefix}"

    def content_key(self, data: bytes, ext: str) -> str:
        digest = hashlib.sha256(bytes(data)).hexdigest()
        ext = ext.lstrip(".")
        if ext and ("/" in ext or ".." in ext):
            raise ValueError(f"invalid content key extension: {ext!r}")
        name = f"{digest}.{ext}" if ext else digest
        return f"{self.prefix}/{name}" if self.prefix else name

    def public_url(self, key: str) -> str:
        base = self.public_base_url.rstrip("/")
        effective = self._effective(key)
        return f"{base}/{effective}" if base else f"/{effective}"

    async def signed_url(
        self,
        key: str,
        *,
        expires_seconds: int | None = None,
        download_name: str | None = None,
    ) -> str:
        effective = self._effective(key)
        await self.head(key)  # signing an absent key is NotFound
        ttl = self.signed_ttl_seconds if expires_seconds is None else expires_seconds
        token = mint_download_token(effective, expires_seconds=ttl, download_name=download_name)
        return f"{DOWNLOAD_PATH}?token={token}"

    @abstractmethod
    async def put(
        self,
        key: str,
        data: bytes | AsyncIterable[bytes],
        *,
        content_type: str | None = None,
    ) -> StoredObject:
        """Store `data` (bytes or a chunk stream) under `key`."""

    @abstractmethod
    def get(self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> AsyncIterator[bytes]:
        """Async iterator over the object, released by exhausting it."""

    @abstractmethod
    def open(
        self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        """Async context manager yielding chunk iteration; exit releases it."""

    @abstractmethod
    async def head(self, key: str) -> StoredObject:
        """Metadata for `key`; raises `NotFound` when absent."""

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """Whether `key` is stored."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove `key`; deleting an absent key succeeds."""

    @abstractmethod
    async def delete_prefix(self, prefix: str) -> int:
        """Remove every key under `prefix`; returns the count removed."""

    @abstractmethod
    async def list(
        self,
        prefix: str = "",
        *,
        page_size: int = DEFAULT_PAGE_SIZE,
        cursor: str | None = None,
    ) -> ListPage:
        """One page of keys under `prefix`, in key order."""

    @abstractmethod
    async def copy(self, source_key: str, destination_key: str) -> StoredObject:
        """Copy an object, replacing the destination when present."""

    async def ready(self) -> bool:
        """Whether the backend is usable; drivers that can fail at
        runtime (service-backed ones) override this. Incomplete
        configuration fails at build time instead, so no adapter exists
        to ask."""
        return True

    async def _head_effective(self, effective_key: str) -> StoredObject:
        """Metadata for an already-prefixed key (signed-download route only).

        The token carries the effective key, so the prefix must not be
        applied again and the logical-key length limit must not reject it.
        """
        raise NotImplementedError

    def _open_effective(
        self, effective_key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        """`open` for an already-prefixed key (signed-download route only)."""
        raise NotImplementedError
