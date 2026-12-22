from __future__ import annotations
import time
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.permissions import get_current_user, require_documents_read
from app.database import get_db
from app.models.user import User
from app.repositories.document_repository import CollectionRepository
from app.schemas.search import SearchRequest, SearchResponse, SearchResultItem
from app.services.ragflow.client import RAGFlowClient
from app.services.ragflow.ragflow_service import RAGFlowService
from app.repositories.document_repository import DocumentRepository

router = APIRouter()


@router.post("/", response_model=SearchResponse)
async def search(
    body: SearchRequest,
    current_user: User = Depends(require_documents_read),
    db: AsyncSession = Depends(get_db),
):
    t0 = time.monotonic()
    collection_repo = CollectionRepository(db)
    doc_repo = DocumentRepository(db)
    client = RAGFlowClient(settings.ragflow_base_url, settings.ragflow_api_key)
    ragflow = RAGFlowService(client, doc_repo, collection_repo)

    dataset_ids = []
    if body.collection_ids:
        for cid in body.collection_ids:
            c = await collection_repo.get(cid)
            if c and c.ragflow_dataset_id:
                dataset_ids.append(c.ragflow_dataset_id)
    else:
        collections = await collection_repo.get_all()
        dataset_ids = [c.ragflow_dataset_id for c in collections if c.ragflow_dataset_id]

    chunks = await ragflow.retrieve_chunks(
        query=body.query, dataset_ids=dataset_ids,
        top_k=body.page_size * body.page, filters=body.filters or {}
    )
    query_ms = int((time.monotonic() - t0) * 1000)

    start = (body.page - 1) * body.page_size
    page_chunks = chunks[start:start + body.page_size]

    results = [
        SearchResultItem(
            document_id=c.get("document_id", ""),
            document_name=c.get("document_name", ""),
            chunk_text=c.get("content", "")[:500],
            page_number=c.get("page_number"),
            relevance_score=float(c.get("similarity_score", 0)),
            collection_id=c.get("dataset_id"),
        )
        for c in page_chunks
    ]
    return SearchResponse(
        results=results,
        total=len(chunks),
        page=body.page,
        page_size=body.page_size,
        has_next=(start + body.page_size) < len(chunks),
        query_time_ms=query_ms,
    )