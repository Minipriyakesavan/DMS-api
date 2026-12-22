from __future__ import annotations
from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str


class UserInToken(BaseModel):
    """Decoded JWT payload shape — used internally for dependency injection."""
    user_id: str
    email: str
    roles: list[str] = []
    permissions: list[str] = []