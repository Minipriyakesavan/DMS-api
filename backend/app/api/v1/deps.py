"""
Shared FastAPI dependencies for the v1 API.

Provides
--------
get_current_user       Decode Bearer JWT and load the User ORM instance.
get_current_active_user  Same as above, plus asserts is_active=True.
require_permission     Factory that returns a dependency asserting a single
                       permission code is present in the token.
require_admin          Shorthand for require_permission("admin:access").

Usage example
-------------
    from app.api.v1.deps import get_current_user, require_permission

    @router.get("/")
    async def list_items(
        current_user = Depends(get_current_user),
        _: None = Depends(require_permission("documents:read")),
    ):
        ...
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_token
from app.database import get_db
from app.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)

# The OAuth2 scheme points to the login endpoint so that /docs shows the
# "Authorize" button with the correct token URL.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


# ---------------------------------------------------------------------------
# get_current_user
# ---------------------------------------------------------------------------


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: AsyncSession = Depends(get_db),
):
    """
    Decode the Bearer JWT and return the corresponding User ORM instance.

    Raises ``HTTP 401`` if the token is missing, malformed, expired, or the
    subject user no longer exists in the database.
    """
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    payload = verify_token(token)  # raises HTTPException(401) on bad JWT
    user_id: str | None = payload.get("sub")
    if not user_id:
        raise credentials_exc

    repo = UserRepository(db)
    user = await repo.get_with_roles(user_id)
    if user is None or not user.is_active:
        raise credentials_exc

    return user


# ---------------------------------------------------------------------------
# get_current_active_user
# ---------------------------------------------------------------------------


async def get_current_active_user(
    current_user=Depends(get_current_user),
):
    """
    Like ``get_current_user`` but additionally asserts the account is active.

    Raises ``HTTP 403`` for deactivated accounts.
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated.",
        )
    return current_user


# ---------------------------------------------------------------------------
# require_permission  (factory dependency)
# ---------------------------------------------------------------------------


def require_permission(permission_code: str):
    """
    Return a FastAPI dependency that asserts *permission_code* is present in
    the decoded JWT ``permissions`` claim.

    The returned dependency also ensures the account is active (delegates to
    ``get_current_active_user``).

    Usage::

        @router.delete("/{id}")
        async def delete_item(
            _: None = Depends(require_permission("items:delete")),
        ):
            ...
    """

    async def _check(current_user=Depends(get_current_active_user)):
        # super-admins bypass all permission checks
        if current_user.is_superadmin:
            return current_user

        # The permission list is embedded in the JWT; retrieve it via the
        # relationship so it stays in sync with DB even across token lifetime.
        # For high-frequency endpoints you may want to read from token claims
        # directly to avoid the extra join.
        user_permissions: list[str] = []
        for role in current_user.roles:
            for perm in role.permissions:
                user_permissions.append(perm.code)

        if permission_code not in user_permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{permission_code}' is required.",
            )
        return current_user

    return _check


# ---------------------------------------------------------------------------
# Convenience shorthands
# ---------------------------------------------------------------------------


def require_admin():
    """Dependency shorthand for ``require_permission("admin:access")``."""
    return require_permission("admin:access")
