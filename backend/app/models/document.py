from __future__ import annotations
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey,
    Index, Integer, Numeric, String, Text
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Collection(Base):
    __tablename__ = "collections"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    ragflow_dataset_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    documents: Mapped[list[Document]] = relationship("Document", back_populates="collection")
    collection_permissions: Mapped[list[CollectionPermission]] = relationship("CollectionPermission", back_populates="collection")


class CollectionPermission(Base):
    __tablename__ = "collection_permissions"

    collection_id: Mapped[str] = mapped_column(String, ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[str] = mapped_column(String, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    can_read: Mapped[bool] = mapped_column(Boolean, default=True)
    can_upload: Mapped[bool] = mapped_column(Boolean, default=False)
    can_delete: Mapped[bool] = mapped_column(Boolean, default=False)

    collection: Mapped[Collection] = relationship("Collection", back_populates="collection_permissions")


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('uploaded','processing','indexed','failed','archived','deleted')",
            name="ck_document_status",
        ),
        Index("ix_documents_collection", "collection_id"),
        Index("ix_documents_status", "status"),
        Index("ix_documents_checksum", "checksum_sha256"),
        Index("ix_documents_uploaded_by", "uploaded_by"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_uuid)
    collection_id: Mapped[str | None] = mapped_column(String, ForeignKey("collections.id"), nullable=True)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="uploaded")
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    parent_document_id: Mapped[str | None] = mapped_column(String, ForeignKey("documents.id"), nullable=True)
    is_latest_version: Mapped[bool] = mapped_column(Boolean, default=True)
    ragflow_document_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uploaded_by: Mapped[str | None] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    collection: Mapped[Collection | None] = relationship("Collection", back_populates="documents")
    metadata_record: Mapped[DocumentMetadata | None] = relationship("DocumentMetadata", back_populates="document", uselist=False)
    processing_jobs: Mapped[list[ProcessingJob]] = relationship("ProcessingJob", back_populates="document")


class DocumentMetadata(Base):
    __tablename__ = "document_metadata"
    __table_args__ = (
        Index("ix_doc_meta_tags", "tags", postgresql_using="gin"),
        Index("ix_doc_meta_topics", "key_topics", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(String, ForeignKey("documents.id", ondelete="CASCADE"), unique=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    doc_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    doc_author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    doc_created_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    doc_modified_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_ocr_required: Mapped[bool] = mapped_column(Boolean, default=False)
    ocr_confidence: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    ocr_engine: Mapped[str | None] = mapped_column(String(50), nullable=True)
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)  # full parsed text for fast search
    original_windows_path: Mapped[str | None] = mapped_column(String(2000), nullable=True)  # e.g. C:\Users\...\file.pdf
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_topics: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    document_category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    named_entities: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    department: Mapped[str | None] = mapped_column(String(100), nullable=True)
    project: Mapped[str | None] = mapped_column(String(100), nullable=True)
    document_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    fiscal_year: Mapped[str | None] = mapped_column(String(20), nullable=True)
    confidentiality: Mapped[str] = mapped_column(String(50), default="internal")
    custom_fields: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    document: Mapped[Document] = relationship("Document", back_populates="metadata_record")


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        Index("ix_jobs_document", "document_id"),
        Index("ix_jobs_status", "status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(String, ForeignKey("documents.id", ondelete="CASCADE"))
    job_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="pending")
    celery_task_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped[Document] = relationship("Document", back_populates="processing_jobs")