"""Tests for authentication (app/auth.py)."""

from fastapi.testclient import TestClient


def test_auth_endpoints_exist():
    """Smoke test — verify auth module imports and has expected endpoints."""
    from app.auth import router as auth_router
    routes = [r.path for r in auth_router.routes]
    assert any("login" in r or "token" in r for r in routes), f"Auth routes missing login/token: {routes}"
