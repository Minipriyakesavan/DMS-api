from __future__ import annotations
from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr

T = TypeVar("T")


class PermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    code: str
    category: str
    description: str | None = None


class RoleCreate(BaseModel):
    name: str
    description: str | None = None


class RoleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class RoleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str | None = None
    is_system: bool
    created_at: datetime
    permissions: list[PermissionResponse] = []


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str
    password: str
    role_ids: list[str] = []


class UserUpdate(BaseModel):
    full_name: str | None = None
    is_active: bool | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    full_name: str
    is_active: bool
    is_superadmin: bool
    auth_provider: str
    last_login_at: datetime | None = None
    created_at: datetime


class UserWithRoles(UserResponse):
    roles: list[RoleResponse] = []


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    has_next: bool