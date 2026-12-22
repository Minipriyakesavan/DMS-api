from __future__ import annotations
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog


class AuditRepository:
    """Append-only. Never update or delete rows."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def log(
        self,
        event_type: str,
        user_id: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        request_id: str | None = None,
        event_data: dict | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            event_type=event_type,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=ip_address,
            user_agent=user_agent,
            request_id=request_id,
            event_data=event_data or {},
        )
        self.db.add(entry)
        await self.db.flush()
        return entry

    async def query_logs(
        self,
        event_type: str | None = None,
        user_id: str | None = None,
        resource_type: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[list[AuditLog], int]:
        q = select(AuditLog)
        if event_type:
            q = q.where(AuditLog.event_type == event_type)
        if user_id:
            q = q.where(AuditLog.user_id == user_id)
        if resource_type:
            q = q.where(AuditLog.resource_type == resource_type)
        if from_date:
            q = q.where(AuditLog.created_at >= from_date)
        if to_date:
            q = q.where(AuditLog.created_at <= to_date)

        count_q = select(func.count()).select_from(q.subquery())
        count = (await self.db.execute(count_q)).scalar_one()
        result = await self.db.execute(
            q.order_by(AuditLog.created_at.desc()).offset(skip).limit(limit)
        )
        return list(result.scalars().all()), count