from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.permissions import get_current_user, require_queries_create
from app.database import get_db, AsyncSessionLocal
from app.models.user import User
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import CollectionRepository, DocumentRepository
from app.repositories.query_repository import QueryRepository
from app.schemas.query import AnswerResponse, QueryRequest, QueryResponse, QuerySessionResponse
from app.services.answer_service import AnswerService
from app.services.audit_service import AuditService
from app.services.citation_service import CitationService
from app.services.llm.gemma_service import GemmaService
from app.services.ragflow.client import RAGFlowClient
from app.services.ragflow.ragflow_service import RAGFlowService
from app.services.retrieval.reranker_service import RerankerService

router = APIRouter()

_reranker = RerankerService()
_ragflow_client = RAGFlowClient(settings.ragflow_base_url, settings.ragflow_api_key)


def _make_answer_service(db: AsyncSession) -> AnswerService:
    from app.services.storage import get_storage_service
    client = _ragflow_client
    doc_repo = DocumentRepository(db)
    coll_repo = CollectionRepository(db)
    return AnswerService(
        ragflow_service=RAGFlowService(client, doc_repo, coll_repo),
        reranker_service=_reranker,
        llm=GemmaService(),              # Gemma 4 26B via Ollama
        citation_service=CitationService(),
        query_repo=QueryRepository(db),
        audit_repo=AuditRepository(db),
        collection_repo=coll_repo,
        doc_repo=doc_repo,
        storage=get_storage_service(),
    )


@router.post("/", response_model=dict)
async def create_query(
    body: QueryRequest,
    request: Request,
    current_user: User = Depends(require_queries_create),
    db: AsyncSession = Depends(get_db),
):
    query_repo = QueryRepository(db)
    audit = AuditService(AuditRepository(db))

    session_id = body.session_id
    if not session_id:
        session = await query_repo.create_session(current_user.id, title=body.query_text[:50])
        session_id = session.id

    query = await query_repo.create_query(
        session_id=session_id, user_id=current_user.id,
        query_text=body.query_text, filters=body.filters,
        collection_ids=body.collection_ids,
    )
    await audit.log_query(current_user.id, query.id, request=request)

    svc = _make_answer_service(db)
    result = await svc.answer(
        query_id=query.id, query_text=body.query_text,
        collection_ids=body.collection_ids, filters=body.filters,
        user_id=current_user.id, request_id=getattr(request.state, "request_id", None),
        session_id=session_id,
    )

    # Build response manually — avoid SQLAlchemy lazy-load outside async context
    ans = result["answer"]
    citations = result["citations"]
    return {
        "query_id": query.id,
        "session_id": session_id,
        "answer": {
            "id": ans.id,
            "query_id": ans.query_id,
            "answer_text": ans.answer_text,
            "confidence_score": float(ans.confidence_score) if ans.confidence_score else None,
            "model_used": ans.model_used,
            "prompt_tokens": ans.prompt_tokens,
            "completion_tokens": ans.completion_tokens,
            "total_time_ms": ans.total_time_ms,
            "chunks_retrieved": ans.chunks_retrieved,
            "chunks_used": ans.chunks_used,
            "citations": citations,
            "created_at": ans.created_at.isoformat() if ans.created_at else None,
        },
        "citations": citations,
    }


@router.get("/sessions/")
async def list_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import text
    from fastapi.responses import JSONResponse
    # Use raw SQL to avoid any ORM lazy-load issues
    result = await db.execute(
        text("""
            SELECT id, title, created_at, updated_at
            FROM query_sessions
            WHERE user_id = :user_id
            ORDER BY updated_at DESC NULLS LAST
            LIMIT 50
        """),
        {"user_id": current_user.id}
    )
    rows = result.fetchall()
    return JSONResponse([
        {
            "id": str(r[0]),
            "title": r[1],
            "created_at": r[2].isoformat() if r[2] else None,
            "updated_at": r[3].isoformat() if r[3] else None,
            "queries": [],
        }
        for r in rows
    ])


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = QueryRepository(db)
    session = await repo.get_session_with_history(session_id)
    if not session or session.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Session not found")

    # Serialize manually to avoid lazy-load / greenlet errors
    queries_data = []
    for q in (session.queries or []):
        answer_data = None
        if q.answer:
            ans = q.answer
            citations_data = [
                {
                    "citation_index": c.citation_index,
                    "document_id": c.document_id,
                    "document_name": c.document_name,
                    "storage_path": getattr(c, "storage_path", "") or "",
                    "page_number": c.page_number,
                    "chunk_id": c.chunk_id,
                    "chunk_text": c.chunk_text,
                    "relevance_score": float(c.relevance_score) if c.relevance_score else None,
                }
                for c in (ans.citations or [])
            ]
            answer_data = {
                "id": ans.id,
                "query_id": ans.query_id,
                "answer_text": ans.answer_text,
                "confidence_score": float(ans.confidence_score) if ans.confidence_score else None,
                "model_used": ans.model_used,
                "prompt_tokens": ans.prompt_tokens,
                "completion_tokens": ans.completion_tokens,
                "total_time_ms": ans.total_time_ms,
                "chunks_retrieved": ans.chunks_retrieved,
                "chunks_used": ans.chunks_used,
                "citations": citations_data,
                "created_at": ans.created_at.isoformat() if ans.created_at else None,
            }
        queries_data.append({
            "id": q.id,
            "session_id": q.session_id,
            "query_text": q.query_text,
            "status": q.status,
            "created_at": q.created_at.isoformat() if q.created_at else None,
            "answer": answer_data,
        })

    from fastapi.responses import JSONResponse
    return JSONResponse({
        "id": session.id,
        "title": session.title,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "updated_at": session.updated_at.isoformat() if session.updated_at else None,
        "queries": queries_data,
    })


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select
    from app.models.query import QuerySession
    result = await db.execute(select(QuerySession).where(QuerySession.id == session_id))
    qs = result.scalar_one_or_none()
    # Allow delete if owner OR if session has no user (created via WebSocket)
    if not qs or (qs.user_id is not None and qs.user_id != current_user.id):
        raise HTTPException(status_code=404, detail="Session not found")
    await db.delete(qs)
    await db.flush()
    return {"message": "Session deleted"}


@router.websocket("/ws/stream")
async def stream_query(websocket: WebSocket, token: str | None = None):
    await websocket.accept()
    try:
        from app.core.security import decode_token
        from sqlalchemy import select
        from app.models.user import User
        user = None
        if token:
            try:
                payload = decode_token(token)
                user_id = payload.get("sub")
                async with AsyncSessionLocal() as auth_db:
                    result = await auth_db.execute(select(User).where(User.id == user_id))
                    user = result.scalar_one_or_none()
            except Exception:
                await websocket.send_json({"type": "error", "detail": "Unauthorized"})
                await websocket.close()
                return
        data = await websocket.receive_json()
        query_text = data.get("query_text", "")
        collection_ids = data.get("collection_ids")
        filters = data.get("filters", {})
        session_id = data.get("session_id")
        user_id = user.id if user else None
        async with AsyncSessionLocal() as db:
            query_repo = QueryRepository(db)
            if not session_id:
                session = await query_repo.create_session(user_id, title=query_text[:50])
                session_id = session.id
            query = await query_repo.create_query(session_id, user_id, query_text, filters, collection_ids)
            svc = _make_answer_service(db)
            await websocket.send_json({"type": "session_id", "content": session_id})
            async for delta in svc.stream_answer(query.id, query_text, collection_ids, filters, user_id, session_id=session_id):
                if delta.startswith("__PROGRESS__:"):
                    await websocket.send_json({"type": "progress", "content": delta[13:]})
                else:
                    await websocket.send_json({"type": "delta", "content": delta})
            await websocket.send_json({"type": "done"})
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await websocket.send_json({"type": "error", "detail": str(e)})
        except Exception:
            pass
    except Exception as e:
        try:
            await websocket.send_json({"type": "error", "detail": str(e)})
        except Exception:
            pass