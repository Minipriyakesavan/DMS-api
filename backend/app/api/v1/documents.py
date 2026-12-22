from __future__ import annotations
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import (
    get_current_user, require_documents_read, require_documents_upload, require_documents_delete
)
from app.database import get_db
from app.models.user import User
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository, CollectionRepository
from app.schemas.document import (
    DocumentDetailResponse, DocumentMetadataUpdate, DocumentResponse, ProcessingJobResponse
)
from app.services.audit_service import AuditService
from app.services.document_service import DocumentService
from app.services.storage import storage_service

router = APIRouter()


def _make_doc_service(db: AsyncSession) -> DocumentService:
    return DocumentService(
        doc_repo=DocumentRepository(db),
        collection_repo=CollectionRepository(db),
        storage=storage_service,
        audit=AuditService(AuditRepository(db)),
    )


@router.post("/upload", response_model=DocumentResponse)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    collection_id: str = Form(...),
    tags: str = Form(""),
    department: str | None = Form(None),
    project: str | None = Form(None),
    document_type: str | None = Form(None),
    fiscal_year: str | None = Form(None),
    confidentiality: str = Form("internal"),
    current_user: User = Depends(require_documents_upload),
    db: AsyncSession = Depends(get_db),
):
    from app.schemas.document import DocumentUploadMetadata
    meta = DocumentUploadMetadata(
        collection_id=collection_id,
        tags=[t.strip() for t in tags.split(",") if t.strip()],
        department=department,
        project=project,
        document_type=document_type,
        fiscal_year=fiscal_year,
        confidentiality=confidentiality,
    )
    svc = _make_doc_service(db)
    return await svc.upload_document(file, meta, uploaded_by=current_user.id, request=request)


@router.get("/", response_model=dict)
async def list_documents(
    collection_id: str | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(require_documents_read),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_doc_service(db)
    skip = (page - 1) * page_size
    docs, total = await svc.list_documents(collection_id, skip, page_size, status)
    return {
        "items": [DocumentResponse.model_validate(d).model_dump() for d in docs],
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_next": (skip + page_size) < total,
    }


@router.get("/{document_id}", response_model=DocumentDetailResponse)
async def get_document(
    document_id: str,
    current_user: User = Depends(require_documents_read),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_doc_service(db)
    doc = await svc.get_document(document_id)
    response = DocumentDetailResponse.model_validate(doc)
    if doc.metadata_record:
        from app.schemas.document import DocumentMetadataResponse
        response.metadata = DocumentMetadataResponse.model_validate(doc.metadata_record)
    return response


@router.put("/{document_id}/metadata")
async def update_metadata(
    document_id: str,
    body: DocumentMetadataUpdate,
    current_user: User = Depends(require_documents_upload),
    db: AsyncSession = Depends(get_db),
):
    repo = DocumentRepository(db)
    return await repo.upsert_metadata(document_id, body.model_dump(exclude_none=True))


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    request: Request,
    current_user: User = Depends(require_documents_delete),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_doc_service(db)
    await svc.soft_delete(document_id, current_user.id, request=request)
    return {"message": "Document deleted"}


@router.get("/{document_id}/status", response_model=list[ProcessingJobResponse])
async def get_processing_status(
    document_id: str,
    current_user: User = Depends(require_documents_read),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_doc_service(db)
    return await svc.get_processing_status(document_id)


@router.get("/{document_id}/download-url")
async def get_download_url(
    document_id: str,
    current_user: User = Depends(require_documents_read),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_doc_service(db)
    url = await svc.get_download_url(document_id)
    return {"url": url}

@router.get("/{document_id}/download")
async def download_document(
    document_id: str,
    current_user: User = Depends(require_documents_read),
    db: AsyncSession = Depends(get_db),
):
    doc_repo = DocumentRepository(db)
    doc = await doc_repo.get_with_metadata(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    file_bytes = await storage_service.download(doc.storage_path)
    return Response(
        content=file_bytes,
        media_type=doc.mime_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{doc.filename}"'},
    )
