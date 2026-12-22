from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_roles_manage, get_current_user
from app.database import get_db
from app.models.user import Permission, Role, RolePermission
from app.repositories.user_repository import RoleRepository
from app.schemas.user import PermissionResponse, RoleCreate, RoleResponse, RoleUpdate
from app.services.user_service import UserService
from app.repositories.user_repository import UserRepository
from app.repositories.audit_repository import AuditRepository
from app.services.audit_service import AuditService

router = APIRouter()


@router.get("/", response_model=list[RoleResponse])
async def list_roles(db: AsyncSession = Depends(get_db)):
    repo = RoleRepository(db)
    return await repo.get_all_with_permissions()


@router.post("/", response_model=RoleResponse, dependencies=[Depends(require_roles_manage)])
async def create_role(body: RoleCreate, db: AsyncSession = Depends(get_db)):
    svc = UserService(UserRepository(db), RoleRepository(db), AuditService(AuditRepository(db)))
    return await svc.create_role(body.name, body.description)


@router.get("/permissions", response_model=list[PermissionResponse])
async def list_permissions(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Permission).order_by(Permission.category, Permission.code))
    return result.scalars().all()


@router.get("/{role_id}", response_model=RoleResponse)
async def get_role(role_id: str, db: AsyncSession = Depends(get_db)):
    repo = RoleRepository(db)
    roles = await repo.get_all_with_permissions()
    role = next((r for r in roles if r.id == role_id), None)
    if not role:
        raise HTTPException(status_code=404, detail="Role not found")
    return role


@router.post("/{role_id}/permissions", dependencies=[Depends(require_roles_manage)])
async def add_permission(role_id: str, body: dict, db: AsyncSession = Depends(get_db)):
    permission_id = body.get("permission_id")
    if not permission_id:
        raise HTTPException(status_code=422, detail="permission_id required")
    existing = await db.execute(
        select(RolePermission).where(RolePermission.role_id == role_id, RolePermission.permission_id == permission_id)
    )
    if not existing.scalar_one_or_none():
        rp = RolePermission(role_id=role_id, permission_id=permission_id)
        db.add(rp)
    return {"message": "Permission added"}


@router.delete("/{role_id}/permissions/{permission_id}", dependencies=[Depends(require_roles_manage)])
async def remove_permission(role_id: str, permission_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(RolePermission).where(RolePermission.role_id == role_id, RolePermission.permission_id == permission_id)
    )
    rp = result.scalar_one_or_none()
    if rp:
        await db.delete(rp)
    return {"message": "Permission removed"}