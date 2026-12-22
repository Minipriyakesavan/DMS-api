from __future__ import annotations
from fastapi import Request

from app.repositories.audit_repository import AuditRepository


class AuditService:
    def __init__(self, audit_repo: AuditRepository):
        self.repo = audit_repo

    def _extract_request_meta(self, request: Request | None) -> tuple[str | None, str | None, str | None]:
        if request is None:
            return None, None, None
        ip = getattr(request.client, "host", None)
        ua = request.headers.get("user-agent")
        rid = getattr(getattr(request, "state", None), "request_id", None)
        return ip, ua, rid

    async def log(
        self,
        event_type: str,
        user_id: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        event_data: dict | None = None,
        request: Request | None = None,
    ) -> None:
        ip, ua, rid = self._extract_request_meta(request)
        await self.repo.log(
            event_type=event_type, user_id=user_id,
            resource_type=resource_type, resource_id=resource_id,
            ip_address=ip, user_agent=ua, request_id=rid,
            event_data=event_data or {},
        )

    async def log_login(self, user_id: str, success: bool, request: Request | None = None) -> None:
        await self.log("user.login", user_id=user_id, resource_type="user", resource_id=user_id,
                       event_data={"success": success}, request=request)

    async def log_document_upload(self, user_id: str, document_id: str, filename: str, collection_id: str | None, request: Request | None = None) -> None:
        await self.log("document.uploaded", user_id=user_id, resource_type="document", resource_id=document_id,
                       event_data={"filename": filename, "collection_id": collection_id}, request=request)

    async def log_document_delete(self, user_id: str, document_id: str, request: Request | None = None) -> None:
        await self.log("document.deleted", user_id=user_id, resource_type="document", resource_id=document_id, request=request)

    async def log_query(self, user_id: str, query_id: str, request: Request | None = None) -> None:
        await self.log("query.created", user_id=user_id, resource_type="query", resource_id=query_id, request=request)

    async def log_answer(self, user_id: str, query_id: str, model: str, total_ms: int, request: Request | None = None) -> None:
        await self.log("query.answered", user_id=user_id, resource_type="query", resource_id=query_id,
                       event_data={"model": model, "total_ms": total_ms}, request=request)

    async def log_permission_change(self, admin_id: str, target_user_id: str, change_type: str, details: dict, request: Request | None = None) -> None:
        await self.log("permission.changed", user_id=admin_id, resource_type="user", resource_id=target_user_id,
                       event_data={"change_type": change_type, **details}, request=request)