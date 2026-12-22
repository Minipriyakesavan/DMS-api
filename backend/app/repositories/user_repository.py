from __future__ import annotations
import hashlib
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.user import User, Role, UserRole, RolePermission, RefreshToken
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, db: AsyncSession):
        super().__init__(User, db)

    async def get_by_email(self, email: str) -> User | None:
        result = await self.db.execute(
            select(User)
            .where(User.email == email, User.deleted_at.is_(None))
            .options(
                selectinload(User.user_roles)
                .selectinload(UserRole.role)
                .selectinload(Role.role_permissions)
                .selectinload(RolePermission.permission)
            )
        )
        return result.scalar_one_or_none()

    async def get_with_roles(self, user_id: str) -> User | None:
        result = await self.db.execute(
            select(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .options(
                selectinload(User.user_roles)
                .selectinload(UserRole.role)
                .selectinload(Role.role_permissions)
                .selectinload(RolePermission.permission)
            )
        )
        return result.scalar_one_or_none()

    async def assign_role(self, user_id: str, role_id: str, granted_by: str | None = None) -> UserRole:
        existing = await self.db.execute(
            select(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
        )
        if existing.scalar_one_or_none():
            return existing.scalar_one_or_none()
        ur = UserRole(user_id=user_id, role_id=role_id, granted_by=granted_by)
        self.db.add(ur)
        await self.db.flush()
        return ur

    async def remove_role(self, user_id: str, role_id: str) -> bool:
        result = await self.db.execute(
            select(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
        )
        ur = result.scalar_one_or_none()
        if ur:
            await self.db.delete(ur)
            await self.db.flush()
            return True
        return False

    async def store_refresh_token(
        self, user_id: str, token: str, expires_at: datetime,
        user_agent: str | None = None, ip_address: str | None = None
    ) -> RefreshToken:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        rt = RefreshToken(
            user_id=user_id, token_hash=token_hash,
            expires_at=expires_at, user_agent=user_agent, ip_address=ip_address
        )
        self.db.add(rt)
        await self.db.flush()
        return rt

    async def get_refresh_token(self, token: str) -> RefreshToken | None:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    async def revoke_refresh_token(self, token: str) -> bool:
        rt = await self.get_refresh_token(token)
        if rt:
            rt.revoked = True
            await self.db.flush()
            return True
        return False

    async def increment_failed_logins(self, user_id: str) -> int:
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user:
            user.failed_logins = (user.failed_logins or 0) + 1
            await self.db.flush()
            return user.failed_logins
        return 0

    async def reset_failed_logins(self, user_id: str) -> None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user:
            user.failed_logins = 0
            user.locked_until = None
            await self.db.flush()

    async def update_last_login(self, user_id: str) -> None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user:
            user.last_login_at = datetime.now(timezone.utc)
            await self.db.flush()


class RoleRepository(BaseRepository[Role]):
    def __init__(self, db: AsyncSession):
        super().__init__(Role, db)

    async def get_by_name(self, name: str) -> Role | None:
        result = await self.db.execute(select(Role).where(Role.name == name))
        return result.scalar_one_or_none()

    async def get_all_with_permissions(self) -> list[Role]:
        result = await self.db.execute(
            select(Role).options(
                selectinload(Role.role_permissions)
                .selectinload(RolePermission.permission)
            )
        )
        return list(result.scalars().unique().all())