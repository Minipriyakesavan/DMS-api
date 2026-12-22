from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.query import Answer, Citation, Query, QuerySession
from app.repositories.base import BaseRepository


class QueryRepository(BaseRepository[Query]):
    def __init__(self, db: AsyncSession):
        super().__init__(Query, db)

    async def create_session(self, user_id: str, title: str | None = None) -> QuerySession:
        session = QuerySession(user_id=user_id, title=title)
        self.db.add(session)
        await self.db.flush()
        return session

    async def get_user_sessions(self, user_id: str, skip: int = 0, limit: int = 50) -> list[QuerySession]:
        result = await self.db.execute(
            select(QuerySession)
            .where(QuerySession.user_id == user_id)
            .order_by(QuerySession.updated_at.desc())
            .offset(skip).limit(limit)
        )
        return list(result.scalars().all())

    async def get_session_with_history(self, session_id: str) -> QuerySession | None:
        result = await self.db.execute(
            select(QuerySession)
            .where(QuerySession.id == session_id)
            .options(
                selectinload(QuerySession.queries)
                .selectinload(Query.answer)
                .selectinload(Answer.citations)
            )
        )
        return result.scalar_one_or_none()

    async def create_query(
        self, session_id: str | None, user_id: str, query_text: str,
        filters: dict | None, collection_ids: list[str] | None
    ) -> Query:
        q = Query(
            session_id=session_id, user_id=user_id, query_text=query_text,
            applied_filters=filters, collection_ids=collection_ids, status="pending"
        )
        self.db.add(q)
        await self.db.flush()
        return q

    async def save_answer(self, query_id: str, answer_data: dict) -> Answer:
        answer = Answer(query_id=query_id, **answer_data)
        self.db.add(answer)
        await self.db.flush()
        return answer

    async def save_citations(self, answer_id: str, citations: list[dict]) -> list[Citation]:
        saved = []
        for c in citations:
            citation = Citation(answer_id=answer_id, **c)
            self.db.add(citation)
            saved.append(citation)
        await self.db.flush()
        return saved

    async def update_query_status(self, query_id: str, status: str) -> None:
        result = await self.db.execute(select(Query).where(Query.id == query_id))
        q = result.scalar_one_or_none()
        if q:
            q.status = status
            await self.db.flush()