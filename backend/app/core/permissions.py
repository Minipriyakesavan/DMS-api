from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.config import settings
from app.core.security import decode_token
from app.database import get_db
from app.models.user import User, UserRole, Role, RolePermission, Permission

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")



async def get_current_user(
    db: AsyncSession = Depends(get_db),
) -> User:
    """Bypass auth — return admin user directly."""
    from sqlalchemy import select
    from app.models.user import User
    result = await db.execute(select(User).where(User.id == "d66175cd-9b73-444b-b1d7-e4ae3d2f2def"))
    return result.scalar_one()

async def get_current_user_real(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        user_id: str | None = payload.get("sub")
        if user_id is None:
            raise credentials_exc
    except ValueError:
        raise credentials_exc

    result = await db.execute(
        select(User)
        .where(User.id == user_id, User.deleted_at.is_(None))
        .options(
            selectinload(User.user_roles)
            .selectinload(UserRole.role)
            .selectinload(Role.role_permissions)
            .selectinload(RolePermission.permission)
        )
    )
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise credentials_exc
    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


async def require_superadmin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_superadmin:
        raise HTTPException(status_code=403, detail="Superadmin access required")
    return current_user


class PermissionChecker:
    def __init__(self, required_permissions: list[str]):
        self.required_permissions = required_permissions

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        if current_user.is_superadmin:
            return current_user
        user_perms = set(current_user.all_permissions)
        missing = [p for p in self.required_permissions if p not in user_perms]
        if missing:
            raise HTTPException(
                status_code=403,
                detail=f"Missing permissions: {', '.join(missing)}",
            )
        return current_user


# Convenience checkers
require_documents_read = PermissionChecker(["documents:read"])
require_documents_upload = PermissionChecker(["documents:upload"])
require_documents_delete = PermissionChecker(["documents:delete"])
require_documents_manage = PermissionChecker(["documents:manage"])
require_users_manage = PermissionChecker(["users:manage"])
require_roles_manage = PermissionChecker(["roles:manage"])
require_admin = PermissionChecker(["admin:access"])
require_queries_create = PermissionChecker(["queries:create"])
require_audit_view = PermissionChecker(["audit:view"])
require_analytics_view = PermissionChecker(["analytics:view"])