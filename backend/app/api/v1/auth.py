from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import get_current_user
from app.database import get_db
from app.models.user import User
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import LoginRequest, RefreshRequest, TokenResponse
from app.schemas.user import UserWithRoles
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService

router = APIRouter()


def _make_auth_service(db: AsyncSession) -> AuthService:
    user_repo = UserRepository(db)
    audit_repo = AuditRepository(db)
    audit_service = AuditService(audit_repo)
    return AuthService(user_repo, audit_service)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    auth = _make_auth_service(db)
    tokens = await auth.login(body.email, body.password, request=request)
    response.set_cookie(
        key="refresh_token", value=tokens.refresh_token,
        httponly=True, secure=True, samesite="strict",
        max_age=7 * 24 * 3600,
    )
    return tokens


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    body: RefreshRequest | None = None,
    request: Request = None,
    db: AsyncSession = Depends(get_db),
):
    token = None
    if body:
        token = body.refresh_token
    if not token:
        token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="Refresh token required")
    auth = _make_auth_service(db)
    return await auth.refresh(token, request=request)


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    token = request.cookies.get("refresh_token", "")
    auth = _make_auth_service(db)
    await auth.logout(token, current_user.id, request=request)
    response.delete_cookie("refresh_token")
    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserWithRoles)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user