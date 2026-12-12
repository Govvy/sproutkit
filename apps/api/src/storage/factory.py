"""Storage factory: selects the backend from `STORAGE_DRIVER` (#1846).

The only place the storage driver settings are read (CONV-CFG-01);
`settings.storage_max_upload_bytes` is read by the upload service and its
body-limit middleware instead. Unknown drivers raise `ValueError` naming
the supported options, mirroring the secret-store and email factories.
"""

from __future__ import annotations

from pathlib import Path

from src.settings import settings
from src.storage.base import StorageAdapter, StorageDriver
from src.storage.local import LocalStorageAdapter
from src.storage.memory import MemoryStorageAdapter
from src.storage.s3 import S3StorageAdapter

_STORAGE_DRIVERS: tuple[str, ...] = (
    StorageDriver.LOCAL.value,
    StorageDriver.MEMORY.value,
    StorageDriver.S3.value,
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
    if driver == StorageDriver.S3.value:
        return S3StorageAdapter(
            bucket=settings.storage_s3_bucket,
            endpoint=settings.storage_s3_endpoint,
            region=settings.storage_s3_region,
            path_style=settings.storage_s3_path_style,
            access_key_id=settings.storage_s3_access_key_id,
            secret_access_key=settings.storage_s3_secret_access_key,
            multipart_threshold_bytes=settings.storage_s3_multipart_threshold_bytes,
            **common,
        )
    raise ValueError(
        f"unsupported STORAGE_DRIVER: {driver!r} (available: {sorted(_STORAGE_DRIVERS)})"
    )
