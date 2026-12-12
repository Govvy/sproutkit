"""In-memory storage driver: dev/test only, same surface as local."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from src.storage.base import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_CONTENT_TYPE,
    DEFAULT_PAGE_SIZE,
    ListPage,
    NotFound,
    StorageAdapter,
    StoredObject,
)


class MemoryStorageAdapter(StorageAdapter):
    """Dict-backed driver. Never raises AccessDenied/StorageUnavailable."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs or {})
        self._objects: dict[str, tuple[bytes, str, str]] = {}

    async def put(
        self,
        key: str,
        data: bytes | AsyncIterable[bytes],
        *,
        content_type: str | None = None,
    ) -> StoredObject:
        effective = self._effective(key)
        if isinstance(data, (bytes, bytearray, memoryview)):
            payload = bytes(data)
        else:
            payload = b"".join([bytes(chunk) async for chunk in data])
        digest = hashlib.sha256(payload).hexdigest()
        ctype = content_type or DEFAULT_CONTENT_TYPE
        self._objects[effective] = (payload, ctype, digest)
        return StoredObject(effective, len(payload), ctype, digest, digest)

    def get(self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> AsyncIterator[bytes]:
        effective = self._effective(key)
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        return self._iterate(effective, chunk_size)

    async def _iterate(self, effective: str, chunk_size: int) -> AsyncIterator[bytes]:
        try:
            payload, _, _ = self._objects[effective]
        except KeyError:
            raise NotFound(f"storage key not found: {effective!r}") from None
        for start in range(0, len(payload), chunk_size):
            yield payload[start : start + chunk_size]
        if not payload:
            return

    def _open_effective(
        self, effective: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        self.validate_effective_key(effective)
        if effective not in self._objects:
            raise NotFound(f"storage key not found: {effective!r}")
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        return self._open_cm(effective, chunk_size)

    def open(
        self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        return self._open_effective(self._effective(key), chunk_size=chunk_size)

    @asynccontextmanager
    async def _open_cm(self, effective: str, chunk_size: int) -> AsyncIterator[bytes]:
        yield self._iterate(effective, chunk_size)

    async def _head_effective(self, effective: str) -> StoredObject:
        self.validate_effective_key(effective)
        try:
            payload, ctype, digest = self._objects[effective]
        except KeyError:
            raise NotFound(f"storage key not found: {effective!r}") from None
        return StoredObject(effective, len(payload), ctype, digest, digest)

    async def head(self, key: str) -> StoredObject:
        return await self._head_effective(self._effective(key))

    async def exists(self, key: str) -> bool:
        return self._effective(key) in self._objects

    async def delete(self, key: str) -> None:
        self._objects.pop(self._effective(key), None)

    async def delete_prefix(self, prefix: str) -> int:
        effective = self._effective_prefix(prefix)
        doomed = [k for k in self._objects if k.startswith(effective)]
        for k in doomed:
            del self._objects[k]
        return len(doomed)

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
        keys = sorted(k for k in self._objects if k.startswith(effective))
        if cursor is not None:
            keys = [k for k in keys if k > cursor]
        page = keys[:page_size]
        items = []
        for k in page:
            payload, ctype, digest = self._objects[k]
            items.append(StoredObject(k, len(payload), ctype, digest, digest))
        next_cursor = page[-1] if len(keys) > page_size else None
        return ListPage(items, next_cursor)

    async def copy(self, source_key: str, destination_key: str) -> StoredObject:
        source = self._effective(source_key)
        destination = self._effective(destination_key)
        try:
            payload, ctype, digest = self._objects[source]
        except KeyError:
            raise NotFound(f"storage key not found: {source!r}") from None
        self._objects[destination] = (payload, ctype, digest)
        return StoredObject(destination, len(payload), ctype, digest, digest)
