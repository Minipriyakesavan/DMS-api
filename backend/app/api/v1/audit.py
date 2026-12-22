from __future__ import annotations
from datetime import datetime
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
import json

from app.core.permissions import require_audit_view
from app.database import get_db
from app.repositories.audit_repository import AuditRepository

router = APIRouter()


@router.get("/", dependencies=[Depends(require_audit_view)])
async def query_audit_logs(
    event_type: str | None = Query(None),
    user_id: str | None = Query(None),
    resource_type: str | None = Query(None),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    repo = AuditRepository(db)
    skip = (page - 1) * page_size
    logs, total = await repo.query_logs(
        event_type=event_type, user_id=user_id, resource_type=resource_type,
        from_date=from_date, to_date=to_date, skip=skip, limit=page_size
    )
    return {
        "items": [
            {
                "id": l.id, "event_type": l.event_type, "user_id": l.user_id,
                "resource_type": l.resource_type, "resource_id": l.resource_id,
                "ip_address": l.ip_address, "event_data": l.event_data,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ],
        "total": total, "page": page, "page_size": page_size,
        "has_next": (skip + page_size) < total,
    }


@router.get("/export", dependencies=[Depends(require_audit_view)])
async def export_audit_logs(
    event_type: str | None = Query(None),
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    repo = AuditRepository(db)
    logs, _ = await repo.query_logs(
        event_type=event_type, from_date=from_date, to_date=to_date,
        skip=0, limit=100_000
    )

    def gen():
        for l in logs:
            yield json.dumps({
                "id": l.id, "event_type": l.event_type, "user_id": l.user_id,
                "resource_type": l.resource_type, "resource_id": l.resource_id,
                "ip_address": l.ip_address, "event_data": l.event_data,
                "created_at": l.created_at.isoformat(),
            }) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                              headers={"Content-Disposition": "attachment; filename=audit_export.ndjson"})