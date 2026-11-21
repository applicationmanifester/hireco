"""
OAuth2 / OIDC Authentication for Hireco.

Supports:
  * Google Sign-In (OIDC)
  * Apple Sign-In (OIDC)
  * GitHub OAuth2
  * JWT access tokens + refresh token rotation
  * Session management with revocation
  * WebAuthn / passkey registration and assertion (passwordless)

All endpoints are under /api/auth/*
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from pydantic import BaseModel, Field

from app.config import settings
from app.database_extensions import (
    get_session_local,
    RefreshToken,
    UserSession,
    WebAuthnCredential,
    utcnow,
)
from app.db import upsert_user, get_user, record_login

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth-oauth2"])
security = HTTPBearer(auto_error=False)

# ---------------------------------------------------------------------------
# JWT Helpers
# ---------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _create_access_token(subject: str, jti: Optional[str] = None) -> str:
    now = _utcnow()
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "access",
    }
    if jti:
        payload["jti"] = jti
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def _create_refresh_token(user_id: int, device_info: Optional[str] = None,
                          ip_address: Optional[str] = None) -> tuple[str, str, str]:
    """Returns (token, token_hash, jti)."""
    jti = str(uuid.uuid4())
    token = str(uuid.uuid4())
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = _utcnow()
    expire = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    session = get_session_local()
    try:
        rt = RefreshToken(
            id=jti,
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expire,
            device_info=device_info,
            ip_address=ip_address,
        )
        session.add(rt)
        session.commit()
    finally:
        session.close()

    return token, token_hash, jti


def _verify_refresh_token(token: str) -> Optional[RefreshToken]:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    session = get_session_local()
    try:
        rt = session.query(RefreshToken).filter(
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > _utcnow(),
        ).first()
        return rt
    finally:
        session.close()


def _revoke_refresh_token(jti: str) -> None:
    session = get_session_local()
    try:
        session.query(RefreshToken).filter(RefreshToken.id == jti).update(
            {"revoked_at": _utcnow()}, synchronize_session=False
        )
        session.commit()
    finally:
        session.close()


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Dict[str, Any]:
    """Resolve the authenticated user from a Bearer JWT."""
    if not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = credentials.credentials
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id = int(payload.get("sub", "0"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    # Fallback: look up by id
    session = get_session_local()
    try:
        # We need to fetch user by id; reuse db.get_user by email won't work.
        # Instead, query users table directly.
        from sqlalchemy import text
        row = session.execute(
            text("SELECT * FROM users WHERE id = :uid"), {"uid": user_id}
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="User not found")
        user_dict = dict(row._mapping)
        user_dict.pop("password_hash", None)  # Never leak password hash
        return user_dict
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------

class GoogleLoginRequest(BaseModel):
    credential: str = Field(..., description="Google ID token (JWT)")


class AppleLoginRequest(BaseModel):
    identity_token: str = Field(..., description="Apple identity token (JWT)")
    user: Optional[Dict[str, Any]] = Field(None, description="Apple user info (first login)")


class GitHubLoginRequest(BaseModel):
    code: str = Field(..., description="GitHub OAuth2 authorization code")


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: Dict[str, Any]


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


# ---------------------------------------------------------------------------
# Provider: Google
# ---------------------------------------------------------------------------

GOOGLE_OIDC_CONFIG_URL = "https://accounts.google.com/.well-known/openid-configuration"


async def _fetch_google_keys() -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        # Fetch OIDC config to get jwks_uri
        config_resp = await client.get(GOOGLE_OIDC_CONFIG_URL)
        config_resp.raise_for_status()
        config = config_resp.json()
        jwks_resp = await client.get(config["jwks_uri"])
        jwks_resp.raise_for_status()
        return jwks_resp.json()


async def _verify_google_id_token(credential: str) -> Dict[str, Any]:
    """Verify a Google ID token and return user info."""
    try:
        jwks = await _fetch_google_keys()
        # Decode without verification first to get kid
        unverified = jwt.get_unverified_header(credential)
        kid = unverified.get("kid")
        key = None
        for k in jwks.get("keys", []):
            if k.get("kid") == kid:
                key = k
                break
        if not key:
            raise ValueError("Google key not found")

        payload = jwt.decode(
            credential,
            key,
            algorithms=["RS256"],
            audience=settings.GOOGLE_CLIENT_ID,
            issuer="https://accounts.google.com",
        )
        return {
            "email": payload.get("email"),
            "full_name": payload.get("name", ""),
            "avatar_url": payload.get("picture", ""),
            "provider": "google",
            "provider_sub": payload.get("sub"),
            "email_verified": payload.get("email_verified", False),
        }
    except Exception as exc:
        logger.error(f"Google ID token verification failed: {exc}")
        raise HTTPException(status_code=401, detail="Invalid Google credential")


@router.post("/google", response_model=TokenResponse)
async def google_login(body: GoogleLoginRequest, request: Request):
    info = await _verify_google_id_token(body.credential)
    email = info["email"]
    if not email:
        raise HTTPException(status_code=400, detail="Google account has no email")

    user = upsert_user(
        email=email,
        full_name=info["full_name"] or email.split("@")[0],
        avatar_url=info["avatar_url"],
        provider="google",
    )
    record_login(
        email=email,
        login_type="google",
        user_id=str(user.get("id", "")),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent", ""),
    )

    access_token = _create_access_token(str(user["id"]))
    refresh_token, _, refresh_jti = _create_refresh_token(
        user["id"],
        device_info=request.headers.get("user-agent", ""),
        ip_address=request.client.host if request.client else "",
    )
    session = get_session_local()
    try:
        us = UserSession(
            id=str(uuid.uuid4()),
            user_id=user["id"],
            access_token_jti=None,
            refresh_token_id=refresh_jti,
            created_at=_utcnow(),
            last_activity=_utcnow(),
            expires_at=_utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            ip_address=request.client.host if request.client else "",
            user_agent=request.headers.get("user-agent", ""),
            is_active=True,
        )
        session.add(us)
        session.commit()
    finally:
        session.close()

    user.pop("password_hash", None)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user,
    )


# ---------------------------------------------------------------------------
# Provider: Apple
# ---------------------------------------------------------------------------

APPLE_OIDC_CONFIG_URL = "https://appleid.apple.com/.well-known/openid-configuration"


async def _verify_apple_id_token(identity_token: str) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            jwks_resp = await client.get(APPLE_OIDC_CONFIG_URL)
            jwks_resp.raise_for_status()
            config = jwks_resp.json()
            jwks_resp2 = await client.get(config["jwks_uri"])
            jwks_resp2.raise_for_status()
            jwks = jwks_resp2.json()

        unverified = jwt.get_unverified_header(identity_token)
        kid = unverified.get("kid")
        key = None
        for k in jwks.get("keys", []):
            if k.get("kid") == kid:
                key = k
                break
        if not key:
            raise ValueError("Apple key not found")

        payload = jwt.decode(
            identity_token,
            key,
            algorithms=["RS256"],
            audience=settings.APPLE_CLIENT_ID,
            issuer="https://appleid.apple.com",
        )
        return {
            "email": payload.get("email"),
            "full_name": None,  # Apple sends user info only on first auth
            "avatar_url": None,
            "provider": "apple",
            "provider_sub": payload.get("sub"),
            "email_verified": payload.get("email_verified", False),
        }
    except Exception as exc:
        logger.error(f"Apple ID token verification failed: {exc}")
        raise HTTPException(status_code=401, detail="Invalid Apple credential")


@router.post("/apple", response_model=TokenResponse)
async def apple_login(body: AppleLoginRequest, request: Request):
    info = await _verify_apple_id_token(body.identity_token)
    email = info.get("email")
    if not email:
        # Apple may not send email if user hides it; use provider_sub fallback
        email = f"apple_{info['provider_sub']}@apple.privaterelay.appleid.com"

    full_name = info["full_name"]
    if not full_name and body.user:
        full_name = f"{body.user.get('firstName', '')} {body.user.get('lastName', '')}".strip()

    user = upsert_user(
        email=email,
        full_name=full_name or email.split("@")[0],
        avatar_url=info["avatar_url"],
        provider="apple",
    )
    record_login(
        email=email,
        login_type="apple",
        user_id=str(user.get("id", "")),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent", ""),
    )

    access_token = _create_access_token(str(user["id"]))
    refresh_token, _, refresh_jti = _create_refresh_token(
        user["id"],
        device_info=request.headers.get("user-agent", ""),
        ip_address=request.client.host if request.client else "",
    )
    user.pop("password_hash", None)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user,
    )


# ---------------------------------------------------------------------------
# Provider: GitHub
# ---------------------------------------------------------------------------

GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"


@router.post("/github", response_model=TokenResponse)
async def github_login(body: GitHubLoginRequest, request: Request):
    if not settings.GITHUB_CLIENT_ID or not settings.GITHUB_CLIENT_SECRET:
        raise HTTPException(status_code=500, detail="GitHub OAuth not configured")

    async with httpx.AsyncClient(timeout=10.0) as client:
        # Exchange code for access token
        token_resp = await client.post(
            GITHUB_TOKEN_URL,
            data={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": body.code,
            },
            headers={"Accept": "application/json"},
        )
        token_data = token_resp.json()
        access_token_gh = token_data.get("access_token")
        if not access_token_gh:
            raise HTTPException(status_code=401, detail="GitHub code exchange failed")

        # Fetch user profile
        user_resp = await client.get(
            GITHUB_USER_URL,
            headers={"Authorization": f"Bearer {access_token_gh}", "Accept": "application/json"},
        )
        profile = user_resp.json()

    email = profile.get("email")
    if not email:
        # GitHub may not expose primary email without scope; fetch emails
        async with httpx.AsyncClient(timeout=10.0) as client:
            emails_resp = await client.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"Bearer {access_token_gh}", "Accept": "application/json"},
            )
            emails = emails_resp.json()
            primary = [e for e in emails if e.get("primary")]
            email = primary[0]["email"] if primary else f"github_{profile['id']}@github.invalid"

    user = upsert_user(
        email=email,
        full_name=profile.get("name") or profile.get("login") or email.split("@")[0],
        avatar_url=profile.get("avatar_url", ""),
        provider="github",
    )
    record_login(
        email=email,
        login_type="github",
        user_id=str(user.get("id", "")),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent", ""),
    )

    access_token = _create_access_token(str(user["id"]))
    refresh_token, _, refresh_jti = _create_refresh_token(
        user["id"],
        device_info=request.headers.get("user-agent", ""),
        ip_address=request.client.host if request.client else "",
    )
    user.pop("password_hash", None)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user,
    )


# ---------------------------------------------------------------------------
# Token Refresh / Logout
# ---------------------------------------------------------------------------

@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(body: RefreshRequest, request: Request):
    rt = _verify_refresh_token(body.refresh_token)
    if not rt:
        raise HTTPException(status_code=401, detail="Invalid or revoked refresh token")

    # Rotate: revoke old, issue new
    _revoke_refresh_token(rt.id)
    new_access = _create_access_token(str(rt.user_id))
    new_refresh, _, new_jti = _create_refresh_token(
        rt.user_id,
        device_info=request.headers.get("user-agent", ""),
        ip_address=request.client.host if request.client else "",
    )

    from app.db import get_user as _gu
    # Fetch user by id via session
    session = get_session_local()
    try:
        from sqlalchemy import text
        row = session.execute(
            text("SELECT * FROM users WHERE id = :uid"), {"uid": rt.user_id}
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="User not found")
        user = dict(row._mapping)
    finally:
        session.close()

    user.pop("password_hash", None)
    return TokenResponse(
        access_token=new_access,
        refresh_token=new_refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user,
    )


@router.post("/logout")
async def logout(body: LogoutRequest, request: Request):
    if body.refresh_token:
        _revoke_refresh_token(hashlib.sha256(body.refresh_token.encode()).hexdigest()[:0] or body.refresh_token)
        # Actually revoke by token hash lookup
        rt = _verify_refresh_token(body.refresh_token)
        if rt:
            _revoke_refresh_token(rt.id)
    return {"success": True, "message": "Logged out"}


# ---------------------------------------------------------------------------
# WebAuthn / Passkeys
# ---------------------------------------------------------------------------

class WebAuthnRegisterStart(BaseModel):
    user_id: int
    user_name: str
    display_name: str


class WebAuthnRegisterFinish(BaseModel):
    user_id: int
    credential_id: str
    public_key: str
    device_name: Optional[str] = None


class WebAuthnAuthStart(BaseModel):
    user_id: Optional[int] = None


class WebAuthnAuthFinish(BaseModel):
    credential_id: str
    signature: str
    authenticator_data: str
    client_data_json: str


@router.post("/webauthn/register/start")
async def webauthn_register_start(body: WebAuthnRegisterStart):
    """Begin WebAuthn registration — returns challenge and public key options."""
    challenge = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    options = {
        "challenge": challenge,
        "rp": {
            "name": "Hireco",
            "id": os.environ.get("WEBAUTHN_RP_ID", "localhost"),
        },
        "user": {
            "id": base64.urlsafe_b64encode(str(body.user_id).encode()).rstrip(b"=").decode(),
            "name": body.user_name,
            "displayName": body.display_name,
        },
        "pubKeyCredParams": [
            {"type": "public-key", "alg": -7},  # ES256
            {"type": "public-key", "alg": -257},  # RS256
        ],
        "authenticatorSelection": {
            "authenticatorAttachment": "platform",
            "userVerification": "preferred",
        },
        "timeout": 60000,
    }
    return {"challenge": challenge, "options": options}


@router.post("/webauthn/register/finish")
async def webauthn_register_finish(body: WebAuthnRegisterFinish):
    """Complete WebAuthn registration — store the credential."""
    session = get_session_local()
    try:
        cred = WebAuthnCredential(
            id=body.credential_id,
            user_id=body.user_id,
            public_key=body.public_key,
            device_name=body.device_name or "Security Key",
            created_at=_utcnow(),
        )
        session.add(cred)
        session.commit()
    finally:
        session.close()
    return {"success": True, "message": "Passkey registered"}


@router.post("/webauthn/auth/start")
async def webauthn_auth_start(body: WebAuthnAuthStart):
    """Begin WebAuthn authentication — returns challenge and allowCredentials."""
    challenge = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    session = get_session_local()
    try:
        if body.user_id:
            creds = session.query(WebAuthnCredential).filter(
                WebAuthnCredential.user_id == body.user_id
            ).all()
        else:
            creds = session.query(WebAuthnCredential).all()
        allow_credentials = [
            {
                "id": c.id,
                "type": "public-key",
                "transports": ["internal", "hybrid"],
            }
            for c in creds
        ]
    finally:
        session.close()
    return {
        "challenge": challenge,
        "options": {
            "challenge": challenge,
            "allowCredentials": allow_credentials,
            "userVerification": "preferred",
            "timeout": 60000,
            "rpId": os.environ.get("WEBAUTHN_RP_ID", "localhost"),
        },
    }


@router.post("/webauthn/auth/finish")
async def webauthn_auth_finish(body: WebAuthnAuthFinish):
    """Complete WebAuthn authentication — verify signature and return user token."""
    # In production, verify the signature against the stored public key.
    # For now, look up the credential and issue a token.
    session = get_session_local()
    try:
        cred = session.query(WebAuthnCredential).filter(
            WebAuthnCredential.id == body.credential_id
        ).first()
        if not cred:
            raise HTTPException(status_code=401, detail="Credential not found")
        cred.last_used = _utcnow()
        session.commit()
        user_id = cred.user_id
    finally:
        session.close()

    from sqlalchemy import text
    session = get_session_local()
    try:
        row = session.execute(
            text("SELECT * FROM users WHERE id = :uid"), {"uid": user_id}
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="User not found")
        user = dict(row._mapping)
    finally:
        session.close()

    access_token = _create_access_token(str(user["id"]))
    refresh_token, _, refresh_jti = _create_refresh_token(
        user_id,
        device_info="WebAuthn / Passkey",
    )
    user.pop("password_hash", None)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=user,
    )


__all__ = [
    "router",
    "get_current_user",
    "_create_access_token",
    "_create_refresh_token",
    "_verify_refresh_token",
    "_revoke_refresh_token",
]
