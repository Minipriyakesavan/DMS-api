"""Integration tests for auth endpoints."""
from __future__ import annotations
import pytest


@pytest.mark.asyncio
async def test_login_with_invalid_credentials(async_client):
    response = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "wrongpassword"},
    )
    assert response.status_code in (401, 422, 404)


@pytest.mark.asyncio
async def test_login_missing_email(async_client):
    response = await async_client.post(
        "/api/v1/auth/login",
        json={"password": "somepassword"},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_get_me_without_token(async_client):
    response = await async_client.get("/api/v1/users/me")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_refresh_without_token(async_client):
    response = await async_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": "invalid-token"},
    )
    assert response.status_code == 401