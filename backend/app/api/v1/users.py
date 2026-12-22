from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import get_current_user, require_users_manage
from app.database import get_db
from app.models.user import User
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import UserRepository, RoleRepository
from app.schemas.user import PaginatedResponse, UserCreate, UserUpdate, UserWithRoles
from app.services.audit_service import AuditService
from app.services.user_service import UserService

router = APIRouter()


def _make_service(db: AsyncSession) -> UserService:
    return UserService(
        user_repo=UserRepository(db),
        role_repo=RoleRepository(db),
        audit=AuditService(AuditRepository(db)),
    )


@router.get("/", response_model=PaginatedResponse[UserWithRoles], dependencies=[Depends(require_users_manage)])
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    repo = UserRepository(db)
    skip = (page - 1) * page_size
    users = await repo.get_multi(skip=skip, limit=page_size)
    total = await repo.count()
    return PaginatedResponse(items=users, total=total, page=page, page_size=page_size, has_next=(skip + page_size) < total)


@router.post("/", response_model=UserWithRoles, dependencies=[Depends(require_users_manage)])
async def create_user(
    body: UserCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_service(db)
    return await svc.create_user(body, created_by=current_user.id)


@router.get("/me", response_model=UserWithRoles)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me", response_model=UserWithRoles)
async def update_me(
    body: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    svc = _make_service(db)
    return await svc.update_user(current_user.id, body)


@router.get("/{user_id}", response_model=UserWithRoles, dependencies=[Depends(require_users_manage)])
async def get_user(user_id: str, db: AsyncSession = Depends(get_db)):
    svc = _make_service(db)
    return await svc.get_user(user_id)


@router.put("/{user_id}", response_model=UserWithRoles, dependencies=[Depends(require_users_manage)])
async def update_user(user_id: str, body: UserUpdate, db: AsyncSession = Depends(get_db)):
    svc = _make_service(db)
    return await svc.update_user(user_id, body)


@router.post("/{user_id}/roles", dependencies=[Depends(require_users_manage)])
async def assign_role(
    user_id: str,
    body: dict,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    role_id = body.get("role_id")
    if not role_id:
        raise HTTPException(status_code=422, detail="role_id required")
    svc = _make_service(db)
    await svc.assign_role(user_id, role_id, granted_by=current_user.id)
    return {"message": "Role assigned"}


@router.delete("/{user_id}/roles/{role_id}", dependencies=[Depends(require_users_manage)])
async def remove_role(user_id: str, role_id: str, db: AsyncSession = Depends(get_db)):
    svc = _make_service(db)
    await svc.remove_role(user_id, role_id)
    return {"message": "Role removed"}