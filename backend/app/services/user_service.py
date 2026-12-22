from __future__ import annotations

from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import get_password_hash
from app.models.user import User, Role
from app.repositories.user_repository import UserRepository, RoleRepository
from app.schemas.user import UserCreate, UserUpdate
from app.services.audit_service import AuditService


class UserService:
    def __init__(self, user_repo: UserRepository, role_repo: RoleRepository, audit: AuditService):
        self.user_repo = user_repo
        self.role_repo = role_repo
        self.audit = audit

    async def create_user(self, data: UserCreate, created_by: str | None = None) -> User:
        existing = await self.user_repo.get_by_email(data.email)
        if existing:
            raise ConflictError(f"User with email {data.email} already exists")
        user = await self.user_repo.create({
            "email": data.email,
            "full_name": data.full_name,
            "hashed_password": get_password_hash(data.password),
        })
        for role_id in data.role_ids:
            await self.user_repo.assign_role(user.id, role_id, granted_by=created_by)
        return user

    async def get_user(self, user_id: str) -> User:
        user = await self.user_repo.get_with_roles(user_id)
        if not user:
            raise NotFoundError(f"User {user_id} not found")
        return user

    async def update_user(self, user_id: str, data: UserUpdate, updated_by: str | None = None) -> User:
        user = await self.user_repo.get(user_id)
        if not user:
            raise NotFoundError(f"User {user_id} not found")
        update_dict = data.model_dump(exclude_none=True)
        return await self.user_repo.update(user, update_dict)

    async def assign_role(self, user_id: str, role_id: str, granted_by: str | None = None) -> None:
        user = await self.user_repo.get(user_id)
        if not user:
            raise NotFoundError(f"User {user_id} not found")
        role = await self.role_repo.get(role_id)
        if not role:
            raise NotFoundError(f"Role {role_id} not found")
        await self.user_repo.assign_role(user_id, role_id, granted_by=granted_by)

    async def remove_role(self, user_id: str, role_id: str) -> None:
        await self.user_repo.remove_role(user_id, role_id)

    async def list_roles(self) -> list[Role]:
        return await self.role_repo.get_all_with_permissions()

    async def create_role(self, name: str, description: str | None = None) -> Role:
        existing = await self.role_repo.get_by_name(name)
        if existing:
            raise ConflictError(f"Role '{name}' already exists")
        return await self.role_repo.create({"name": name, "description": description})