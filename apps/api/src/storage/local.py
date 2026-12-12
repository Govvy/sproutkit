"""Local-filesystem storage driver: objects under a configured directory.

Objects, hashed entries, and sidecars live in disjoint top-level trees
under the root (`objects/`, `hashed/`, `meta-plain/`, `meta-hashed/`), so
no user key can address another entry's object or sidecar: a plain key
always maps under `objects/`/`meta-plain/`, and a hashed entry always
maps under `hashed/`/`meta-hashed/`. A key with any component over 200
UTF-8 bytes (a 1024-char key is legal but exceeds the 255-byte component
limit) maps to a hashed, sharded path; the sidecar still carries the
exact key, so get/exists/delete/list/delete_prefix/copy keep identical
semantics. All sync file I/O runs via `asyncio.to_thread`, except the
instantaneous flock unlock+close on lock release, which runs inline so a
cancelled task cannot skip it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]
from pathlib import Path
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

# Maximum component length in UTF-8 bytes for a direct (plain) path.
# 200 leaves headroom for the ".meta.json" sidecar suffix under 255 bytes.
_MAX_DIRECT_COMPONENT = 200
_OBJECTS_TREE = "objects"
_HASHED_TREE = "hashed"
_META_PLAIN_TREE = "meta-plain"
_META_HASHED_TREE = "meta-hashed"
_LOCK_FILE = ".storage.lock"
_LOCK_RETRY_INITIAL_SECONDS = 0.001
_LOCK_RETRY_MAX_SECONDS = 0.02


def _unavailable(key: str, exc: Exception) -> StorageUnavailable:
    return StorageUnavailable(f"storage unavailable for key {key!r}: {exc}")


class LocalStorageAdapter(StorageAdapter):
    def __init__(self, root: str | Path, **kwargs) -> None:
        super().__init__(**kwargs or {})
        self.root = Path(root).expanduser()
        self._lock = asyncio.Lock()
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except PermissionError as exc:
            raise AccessDenied(f"storage directory not accessible: {self.root}") from exc
        except OSError as exc:
            raise StorageUnavailable(f"storage directory unusable: {self.root}: {exc}") from exc
        if not self.root.is_dir():
            raise StorageUnavailable(f"storage directory unusable: {self.root}")

    # --- cross-handle mutation lock (sync helpers run in threads) ---

    def _try_acquire_root_lock(self) -> int | None:
        # One short non-blocking attempt; the caller owns the returned fd.
        fd = os.open(self.root / _LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            assert fcntl is not None
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _release_root_lock(self, fd: int) -> None:
        try:
            if fcntl is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            os.close(fd)

    async def _acquire_root_lock_cancellable(self) -> int:
        # Retry non-blocking attempts with sleeps between them, so no executor
        # thread blocks in flock and cancellation owns the fd: an in-flight
        # attempt is drained before its fd (if any) is closed in the finally.
        fd: int | None = None
        acquired = False
        try:
            delay = _LOCK_RETRY_INITIAL_SECONDS
            while True:
                attempt = asyncio.ensure_future(asyncio.to_thread(self._try_acquire_root_lock))
                try:
                    fd = await asyncio.shield(attempt)
                except asyncio.CancelledError:
                    while not attempt.done():
                        try:
                            await asyncio.shield(attempt)
                        except asyncio.CancelledError:
                            continue
                        except Exception:
                            break
                    if attempt.done() and not attempt.cancelled() and attempt.exception() is None:
                        fd = attempt.result()
                    raise
                if fd is not None:
                    acquired = True
                    return fd
                await asyncio.sleep(delay)
                delay = min(delay * 2, _LOCK_RETRY_MAX_SECONDS)
        finally:
            if not acquired and fd is not None:
                # Unlock+close are instantaneous syscalls; run them inline so
                # cleanup still happens when the acquiring task is cancelled.
                self._release_root_lock(fd)

    @asynccontextmanager
    async def _mutation_lock(self):
        """Per-instance lock plus a root file lock shared across handles."""
        async with self._lock:
            if fcntl is None:
                yield
                return
            try:
                fd = await self._acquire_root_lock_cancellable()
            except PermissionError as exc:
                raise AccessDenied("storage access denied") from exc
            except OSError as exc:
                raise StorageUnavailable(f"storage unavailable: {exc}") from exc
            try:
                yield
            finally:
                self._release_root_lock(fd)

    # --- path mapping (sync, pure) ---

    def _paths_for(self, effective_key: str) -> tuple[Path, Path]:
        parts = effective_key.split("/")
        if all(len(part.encode("utf-8")) <= _MAX_DIRECT_COMPONENT for part in parts):
            obj_path = self.root / _OBJECTS_TREE / Path(*parts)
            meta_path = self.root / _META_PLAIN_TREE / Path(*parts[:-1], parts[-1] + ".meta.json")
            return obj_path, meta_path
        digest = hashlib.sha256(effective_key.encode("utf-8")).hexdigest()
        obj_path = self.root / _HASHED_TREE / digest[:2] / f"{digest}.obj"
        meta_path = self.root / _META_HASHED_TREE / digest[:2] / f"{digest}.meta.json"
        return obj_path, meta_path

    def _path_for(self, effective_key: str) -> Path:
        return self._paths_for(effective_key)[0]

    def _prepare_path(self, effective_key: str) -> Path:
        obj_path, meta_path = self._paths_for(effective_key)
        obj_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        return obj_path

    # --- sync helpers (always called via asyncio.to_thread) ---

    def _read_meta_sync(self, effective_key: str) -> dict:
        _, meta_path = self._paths_for(effective_key)
        return json.loads(meta_path.read_text(encoding="utf-8"))

    def _head_sync(self, effective_key: str) -> StoredObject:
        try:
            meta = self._read_meta_sync(effective_key)
        except FileNotFoundError:
            # Missing sidecar: no complete object under this key.
            raise NotFound(f"storage key not found: {effective_key!r}") from None
        except PermissionError as exc:
            raise AccessDenied(f"storage access denied for key {effective_key!r}") from exc
        except (OSError, ValueError) as exc:
            raise _unavailable(effective_key, exc) from exc  # type: ignore[arg-type]
        if meta.get("key") != effective_key:
            raise NotFound(f"storage key not found: {effective_key!r}")
        return StoredObject(
            key=effective_key,
            size=int(meta["size"]),
            content_type=str(meta["content_type"]),
            sha256=str(meta["sha256"]),
            etag=str(meta["etag"]),
        )

    def _write_meta_sync(self, effective_key: str, meta: dict) -> None:
        _, meta_path = self._paths_for(effective_key)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=meta_path.parent, prefix=".tmp-meta-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(meta))
            os.replace(tmp_name, meta_path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def _delete_sync(self, effective_key: str) -> None:
        for path in self._paths_for(effective_key):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def _scan_keys_sync(self) -> list[str]:
        keys: list[str] = []
        meta_roots = (self.root / _META_PLAIN_TREE, self.root / _META_HASHED_TREE)
        for meta_root in meta_roots:
            if not meta_root.is_dir():
                continue
            for meta_path in sorted(meta_root.rglob("*.meta.json")):
                if not meta_path.is_file():
                    continue
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(meta, dict):
                    continue
                key = meta.get("key")
                if not isinstance(key, str) or not key:
                    continue
                try:
                    self.validate_effective_key(key)
                except ValueError:
                    continue
                # The sidecar must sit at the exact path this key maps to;
                # for hashed entries the key comes from the sidecar itself.
                if self._paths_for(key)[1] != meta_path:
                    continue
                keys.append(key)
        return keys

    def _open_sync(self, effective_key: str) -> BinaryIO:
        try:
            return open(self._path_for(effective_key), "rb")  # noqa: SIM115
        except FileNotFoundError:
            raise NotFound(f"storage key not found: {effective_key!r}") from None
        except PermissionError as exc:
            raise AccessDenied(f"storage access denied for key {effective_key!r}") from exc
        except OSError as exc:
            raise _unavailable(effective_key, exc) from exc

    def _copy_sync(self, source: str, destination: str) -> StoredObject:
        head = self._head_sync(source)
        src_path = self._path_for(source)
        dst_path = self._prepare_path(destination)
        fd, tmp_name = tempfile.mkstemp(dir=dst_path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as out, open(src_path, "rb") as src:  # noqa: SIM115
                while chunk := src.read(DEFAULT_CHUNK_SIZE):
                    out.write(chunk)
            os.replace(tmp_name, dst_path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        meta = {
            "key": destination,
            "size": head.size,
            "content_type": head.content_type,
            "sha256": head.sha256,
            "etag": head.etag,
        }
        self._write_meta_sync(destination, meta)
        return StoredObject(destination, head.size, head.content_type, head.sha256, head.etag)

    async def _run(self, fn, *args):
        """Run a sync helper in a thread and map OS errors (FR-004)."""
        try:
            return await asyncio.to_thread(fn, *args)
        except PermissionError as exc:
            raise AccessDenied("storage access denied") from exc
        except FileNotFoundError as exc:
            raise NotFound("storage key not found") from exc
        except OSError as exc:
            raise StorageUnavailable(f"storage unavailable: {exc}") from exc
        except ValueError as exc:
            raise StorageUnavailable(f"storage unavailable: {exc}") from exc

    # --- interface ---

    async def put(
        self,
        key: str,
        data: bytes | AsyncIterable[bytes],
        *,
        content_type: str | None = None,
    ) -> StoredObject:
        effective = self._effective(key)
        ctype = content_type or DEFAULT_CONTENT_TYPE
        fh = None
        tmp_path: Path | None = None
        size = 0
        digest = hashlib.sha256()
        try:
            try:
                obj_path = await self._run(self._prepare_path, effective)
                fd, tmp_name = await asyncio.to_thread(
                    lambda: tempfile.mkstemp(dir=obj_path.parent, prefix=".tmp-")
                )
                tmp_path = Path(tmp_name)
                fh = await asyncio.to_thread(os.fdopen, fd, "wb")
                if isinstance(data, (bytes, bytearray, memoryview)):
                    chunks: AsyncIterable[bytes] = _single(bytes(data))
                else:
                    chunks = data
                async for chunk in chunks:
                    payload = bytes(chunk)
                    digest.update(payload)
                    size += len(payload)
                    await asyncio.to_thread(fh.write, payload)
                await asyncio.to_thread(fh.close)
                fh = None
                meta = {
                    "key": effective,
                    "size": size,
                    "content_type": ctype,
                    "sha256": digest.hexdigest(),
                    "etag": digest.hexdigest(),
                }
                # Staging above consumed the stream outside the lock; the
                # lock covers only the atomic replace + sidecar write pair.
                async with self._mutation_lock():
                    await asyncio.to_thread(os.replace, tmp_path, obj_path)
                    await asyncio.to_thread(self._write_meta_sync, effective, meta)
            except BaseException:
                if fh is not None:
                    try:
                        await asyncio.to_thread(fh.close)
                    except Exception:
                        pass
                    fh = None
                if tmp_path is not None:
                    try:
                        await asyncio.to_thread(tmp_path.unlink, missing_ok=True)
                    except Exception:
                        pass
                raise
        except PermissionError as exc:
            raise AccessDenied(f"storage access denied for key {effective!r}") from exc
        except (OSError, ValueError) as exc:
            raise _unavailable(effective, exc) from exc
        return StoredObject(effective, size, ctype, digest.hexdigest(), digest.hexdigest())

    def get(self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> AsyncIterator[bytes]:
        effective = self._effective(key)
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        return _LocalIterator(self, effective, chunk_size)

    def _open_effective(
        self, effective: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        self.validate_effective_key(effective)
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        return _LocalOpen(self, effective, chunk_size)

    def open(
        self, key: str, *, chunk_size: int = DEFAULT_CHUNK_SIZE
    ) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        return self._open_effective(self._effective(key), chunk_size=chunk_size)

    async def _head_effective(self, effective: str) -> StoredObject:
        self.validate_effective_key(effective)
        return await self._run(self._head_sync, effective)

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
        async with self._mutation_lock():
            await self._run(self._delete_sync, effective)

    async def delete_prefix(self, prefix: str) -> int:
        effective = self._effective_prefix(prefix)
        async with self._mutation_lock():
            keys = await self._run(self._scan_keys_sync)
            matched = [k for k in keys if k.startswith(effective)]
            for k in matched:
                await self._run(self._delete_sync, k)
            return len(matched)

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
        keys = await self._run(self._scan_keys_sync)
        keys = sorted(k for k in keys if k.startswith(effective))
        if cursor is not None:
            keys = [k for k in keys if k > cursor]
        page_keys = keys[:page_size]

        def _objects(ks: list[str]) -> list[StoredObject]:
            return [self._head_sync(k) for k in ks]

        items = await self._run(_objects, page_keys)
        next_cursor = page_keys[-1] if len(keys) > page_size else None
        return ListPage(items, next_cursor)

    async def copy(self, source_key: str, destination_key: str) -> StoredObject:
        source = self._effective(source_key)
        destination = self._effective(destination_key)
        async with self._mutation_lock():
            return await self._run(self._copy_sync, source, destination)


async def _single(payload: bytes) -> AsyncIterator[bytes]:
    yield payload


class _LocalIterator:
    """Async iterator over an open file; exhausting or aclose() releases it."""

    def __init__(self, adapter: LocalStorageAdapter, effective: str, chunk_size: int) -> None:
        self._adapter = adapter
        self._effective = effective
        self._chunk_size = chunk_size
        self._file: BinaryIO | None = None

    def __aiter__(self) -> _LocalIterator:
        return self

    async def _ensure_open(self) -> BinaryIO:
        if self._file is None:
            self._file = await asyncio.to_thread(self._adapter._open_sync, self._effective)
        return self._file

    async def __anext__(self) -> bytes:
        fh = await self._ensure_open()
        try:
            chunk = await asyncio.to_thread(fh.read, self._chunk_size)
        except Exception:
            try:
                await self.aclose()
            except Exception:
                pass
            raise
        if not chunk:
            await self.aclose()
            raise StopAsyncIteration
        return chunk

    async def aclose(self) -> None:
        if self._file is not None:
            fh, self._file = self._file, None
            await asyncio.to_thread(fh.close)


class _LocalOpen(AbstractAsyncContextManager):
    def __init__(self, adapter: LocalStorageAdapter, effective: str, chunk_size: int) -> None:
        self._iterator = _LocalIterator(adapter, effective, chunk_size)

    async def __aenter__(self) -> AsyncIterator[bytes]:
        await self._iterator._ensure_open()
        return self._iterator

    async def __aexit__(self, *exc) -> None:
        await self._iterator.aclose()
