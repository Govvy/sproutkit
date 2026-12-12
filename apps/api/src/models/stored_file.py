from __future__ import annotations

import uuid

from sqlalchemy import BigInteger, CheckConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, StrEnum, StringUUID, TimestampMixin


class StoredFileStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"


class StoredFile(Base, TimestampMixin):
    """One stored object in a workspace: registered pending, completed ready
    with the adapter's size/content_type/sha256. No etag column."""

    __tablename__ = "stored_files"

    # Bare check suffixes: the naming convention (src/db/base.py) prefixes
    # ck_<table>_ onto them, landing ck_stored_files_* on both dialects.
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'ready')", name="status"),
        CheckConstraint(
            "(owner_type IS NULL AND owner_id IS NULL)"
            " OR (owner_type IS NOT NULL AND owner_id IS NOT NULL)",
            name="owner_ref",
        ),
        CheckConstraint(
            "(status = 'pending' AND size IS NULL AND content_type IS NULL"
            " AND sha256 IS NULL)"
            " OR (status = 'ready' AND size IS NOT NULL AND content_type IS NOT NULL"
            " AND sha256 IS NOT NULL)",
            name="ready_metadata",
        ),
        Index("ix_stored_files_workspace_owner", "workspace_id", "owner_type", "owner_id"),
        Index("ix_stored_files_status_created_at", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        StringUUID(), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    workspace_id: Mapped[str] = mapped_column(StringUUID(), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=StoredFileStatus.PENDING.value, nullable=False
    )
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    owner_id: Mapped[str | None] = mapped_column(StringUUID(), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(StringUUID(), nullable=True)
