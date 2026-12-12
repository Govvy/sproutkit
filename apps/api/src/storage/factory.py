"""Storage factory: selects the backend from `STORAGE_DRIVER` (#1846).

The only place `settings.storage_*` is read (CONV-CFG-01). Unknown
drivers raise `ValueError` naming the supported options, mirroring the
secret-store and email factories.
"""

from __future__ import annotations

from pathlib import Path

from src.settings import settings
from src.storage.base import StorageAdapter, StorageDriver
from src.storage.local import LocalStorageAdapter
from src.storage.memory import MemoryStorageAdapter

_STORAGE_DRIVERS: tuple[str, ...] = (
    StorageDriver.LOCAL.value,
    StorageDriver.MEMORY.value,
)


def _default_storage_dir() -> Path:
    return Path.home() / ".local" / "share" / "sproutkit" / "storage"


def build_storage() -> StorageAdapter:
    """Build the configured storage adapter. Works with no request context."""
    driver = str(settings.storage_driver)
    common = {
        "prefix": settings.storage_prefix,
        "public_base_url": settings.storage_public_base_url,
        "max_key_length": settings.storage_max_key_length,
        "signed_ttl_seconds": settings.storage_signed_url_ttl_seconds,
    }
    if driver == StorageDriver.LOCAL.value:
        root = settings.storage_dir or _default_storage_dir()
        return LocalStorageAdapter(root=root, **common)
    if driver == StorageDriver.MEMORY.value:
        return MemoryStorageAdapter(**common)
    raise ValueError(
        f"unsupported STORAGE_DRIVER: {driver!r} (available: {sorted(_STORAGE_DRIVERS)})"
    )
