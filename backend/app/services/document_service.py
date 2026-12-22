from __future__ import annotations
import hashlib

from fastapi import UploadFile

from app.core.exceptions import ConflictError, ValidationError
from app.repositories.document_repository import DocumentRepository, CollectionRepository
from app.schemas.document import DocumentUploadMetadata
from app.services.storage.base import StorageService
from app.services.audit_service import AuditService

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "image/jpeg", "image/png", "image/tiff", "image/webp",
    "message/rfc822", "text/plain",
    "video/mp4", "audio/mpeg", "audio/wav",
}
MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024  # 500MB


class DocumentService:
    def __init__(
        self,
        doc_repo: DocumentRepository,
        collection_repo: CollectionRepository,
        storage: StorageService,
        audit: AuditService,
    ):
        self.doc_repo = doc_repo
        self.collection_repo = collection_repo
        self.storage = storage
        self.audit = audit

    async def upload_document(
        self,
        file: UploadFile,
        metadata: DocumentUploadMetadata,
        uploaded_by: str,
        request=None,
    ):
        from app.models.document import Document
        content_type = file.content_type or "application/octet-stream"
        if content_type not in ALLOWED_MIME_TYPES:
            raise ValidationError(f"File type not allowed: {content_type}")

        file_bytes = await file.read()
        if len(file_bytes) > MAX_FILE_SIZE_BYTES:
            raise ValidationError("File exceeds maximum size of 500MB")

        checksum = hashlib.sha256(file_bytes).hexdigest()
        existing = await self.doc_repo.get_by_checksum(checksum)
        if existing:
            raise ConflictError(f"This file has already been uploaded (document ID: {existing.id})")

        import uuid
        doc_id = str(uuid.uuid4())
        safe_filename = file.filename.replace(" ", "_") if file.filename else "file"
        storage_path = self.storage.build_document_path(metadata.collection_id, doc_id, safe_filename)
        storage_result = await self.storage.upload(file_bytes, storage_path, content_type)

        from app.models.document import Document as DocModel
        doc = await self.doc_repo.create({
            "id": doc_id,
            "collection_id": metadata.collection_id,
            "filename": safe_filename,
            "original_filename": file.filename or safe_filename,
            "mime_type": content_type,
            "file_size_bytes": len(file_bytes),
            "storage_path": storage_path,
            "checksum_sha256": checksum,
            "status": "uploaded",
            "uploaded_by": uploaded_by,
        })

        await self.doc_repo.upsert_metadata(doc.id, {
            "tags": metadata.tags,
            "department": metadata.department,
            "project": metadata.project,
            "document_type": metadata.document_type,
            "fiscal_year": metadata.fiscal_year,
            "confidentiality": metadata.confidentiality,
        })

        await self.doc_repo.create_processing_job(doc.id, "ingestion")

        # Dispatch Celery task
        try:
            from app.workers.document_tasks import document_ingestion_task
            document_ingestion_task.delay(doc.id)
        except Exception:
            pass  # Worker may not be available in all envs

        await self.audit.log_document_upload(
            user_id=uploaded_by,
            document_id=doc.id,
            filename=safe_filename,
            collection_id=metadata.collection_id,
            request=request,
        )
        return doc

    async def get_document(self, document_id: str):
        from app.core.exceptions import NotFoundError
        doc = await self.doc_repo.get_with_metadata(document_id)
        if not doc:
            raise NotFoundError(f"Document {document_id} not found")
        return doc

    async def list_documents(self, collection_id: str | None, skip: int, limit: int, status: str | None):
        return await self.doc_repo.get_by_collection(collection_id, skip, limit, status)

    async def soft_delete(self, document_id: str, user_id: str, request=None) -> None:
        from app.core.exceptions import NotFoundError
        from datetime import datetime, timezone
        doc = await self.doc_repo.get(document_id)
        if not doc:
            raise NotFoundError(f"Document {document_id} not found")
        doc.deleted_at = datetime.now(timezone.utc)
        doc.status = "deleted"
        try:
            await self.storage.delete(doc.storage_path)
        except Exception:
            pass
        await self.audit.log_document_delete(user_id=user_id, document_id=document_id, request=request)

    async def get_download_url(self, document_id: str) -> str:
        from app.core.exceptions import NotFoundError
        doc = await self.doc_repo.get(document_id)
        if not doc:
            raise NotFoundError(f"Document {document_id} not found")
        return await self.storage.get_signed_url(doc.storage_path)

    async def get_processing_status(self, document_id: str):
        return await self.doc_repo.get_active_jobs(document_id)