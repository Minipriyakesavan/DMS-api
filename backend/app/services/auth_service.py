from __future__ import annotations
from datetime import datetime, timedelta, timezone

from fastapi import Request

from app.core.exceptions import AuthenticationError
from app.core.security import (
    create_access_token, create_refresh_token,
    get_password_hash, verify_password,
)
from app.repositories.user_repository import UserRepository
from app.schemas.auth import TokenResponse
from app.services.audit_service import AuditService
from app.config import settings


class AuthService:
    def __init__(self, user_repo: UserRepository, audit_service: AuditService):
        self.user_repo = user_repo
        self.audit = audit_service

    async def login(
        self, email: str, password: str,
        request: Request | None = None,
    ) -> TokenResponse:
        user = await self.user_repo.get_by_email(email)
        if not user:
            raise AuthenticationError("Invalid email or password")

        now = datetime.now(timezone.utc)
        if user.locked_until and user.locked_until > now:
            raise AuthenticationError("Account is temporarily locked. Try again later.")

        if not verify_password(password, user.hashed_password or ""):
            count = await self.user_repo.increment_failed_logins(user.id)
            if count >= 5:
                user.locked_until = now + timedelta(minutes=15)
            await self.audit.log_login(user.id, success=False, request=request)
            raise AuthenticationError("Invalid email or password")

        await self.user_repo.reset_failed_logins(user.id)
        await self.user_repo.update_last_login(user.id)

        token_data = {
            "sub": user.id,
            "email": user.email,
            "roles": [ur.role.name for ur in user.user_roles if ur.role],
            "permissions": user.all_permissions,
        }
        access_token = create_access_token(token_data)
        refresh_token = create_refresh_token()

        expires_at = now + timedelta(days=settings.refresh_token_expire_days)
        ip = getattr(getattr(request, "client", None), "host", None) if request else None
        ua = request.headers.get("user-agent") if request else None
        await self.user_repo.store_refresh_token(user.id, refresh_token, expires_at, ua, ip)

        await self.audit.log_login(user.id, success=True, request=request)
        return TokenResponse(access_token=access_token, refresh_token=refresh_token)

    async def refresh(self, refresh_token: str, request: Request | None = None) -> TokenResponse:
        rt = await self.user_repo.get_refresh_token(refresh_token)
        if not rt or rt.revoked or rt.expires_at < datetime.now(timezone.utc):
            raise AuthenticationError("Invalid or expired refresh token")

        await self.user_repo.revoke_refresh_token(refresh_token)
        user = await self.user_repo.get_with_roles(rt.user_id)
        if not user or not user.is_active:
            raise AuthenticationError("User not found or inactive")

        token_data = {
            "sub": user.id,
            "email": user.email,
            "roles": [ur.role.name for ur in user.user_roles if ur.role],
            "permissions": user.all_permissions,
        }
        new_access = create_access_token(token_data)
        new_refresh = create_refresh_token()

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=settings.refresh_token_expire_days)
        ip = getattr(getattr(request, "client", None), "host", None) if request else None
        ua = request.headers.get("user-agent") if request else None
        await self.user_repo.store_refresh_token(user.id, new_refresh, expires_at, ua, ip)

        return TokenResponse(access_token=new_access, refresh_token=new_refresh)

    async def logout(self, refresh_token: str, user_id: str, request: Request | None = None) -> None:
        await self.user_repo.revoke_refresh_token(refresh_token)
        await self.audit.log("user.logout", user_id=user_id, request=request)