from __future__ import annotations
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator


class CollectionCreate(BaseModel):
    name: str
    description: str | None = None
    is_public: bool = False


class CollectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str | None = None
    is_public: bool
    ragflow_dataset_id: str | None = None
    created_at: datetime


class DocumentUploadMetadata(BaseModel):
    collection_id: str
    tags: list[str] = []
    department: str | None = None
    project: str | None = None
    document_type: str | None = None
    fiscal_year: str | None = None
    confidentiality: str = "internal"

    @field_validator("confidentiality")
    @classmethod
    def validate_confidentiality(cls, v: str) -> str:
        allowed = {"public", "internal", "confidential", "restricted"}
        if v not in allowed:
            raise ValueError(f"Must be one of: {allowed}")
        return v


class DocumentMetadataResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    page_count: int | None = None
    word_count: int | None = None
    language: str | None = None
    doc_title: str | None = None
    doc_author: str | None = None
    summary: str | None = None
    key_topics: list[str] | None = None
    document_category: str | None = None
    tags: list[str] | None = None
    department: str | None = None
    project: str | None = None
    document_type: str | None = None
    fiscal_year: str | None = None
    confidentiality: str = "internal"
    ocr_confidence: float | None = None
    is_ocr_required: bool = False


class DocumentMetadataUpdate(BaseModel):
    tags: list[str] | None = None
    department: str | None = None
    project: str | None = None
    document_type: str | None = None
    fiscal_year: str | None = None
    confidentiality: str | None = None
    custom_fields: dict[str, Any] | None = None


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    collection_id: str | None = None
    filename: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    status: str
    version_number: int
    is_latest_version: bool
    uploaded_by: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentDetailResponse(DocumentResponse):
    metadata: DocumentMetadataResponse | None = None


class ProcessingJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    document_id: str
    job_type: str
    status: str
    attempt_count: int
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None