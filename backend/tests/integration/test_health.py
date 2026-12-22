"""Integration tests — health endpoint (no auth required)."""
from __future__ import annotations
import pytest


@pytest.mark.asyncio
async def test_health_endpoint_returns_200(async_client):
    response = await async_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "version" in data
    assert "env" in data


@pytest.mark.asyncio
async def test_404_returns_rfc7807(async_client):
    response = await async_client.get("/api/v1/nonexistent-route")
    assert response.status_code == 404
    data = response.json()
    assert "status" in data
    assert data["status"] == 404