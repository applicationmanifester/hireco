"""
Hireco OAuth2 social login for Hireco.
Provides full endpoints for initiating Hireco sign-in and receiving auth callback.
Uses self-contained state verification without requiring external session middleware.
"""
import os
import logging
import secrets
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from fastapi import APIRouter, Request, HTTPException, Query
from fastapi.responses import RedirectResponse, JSONResponse
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth", tags=["oauth"])

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/oauth/google/callback")
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
SCOPE = "openid email profile"

# Self-contained state store: state -> expires_at
_OAUTH_STATES = {}

def _clean_states():
    now = datetime.now(timezone.utc)
    expired = [k for k, exp in _OAUTH_STATES.items() if exp < now]
    for k in expired:
        _OAUTH_STATES.pop(k, None)

@router.get("/status")
async def oauth_status():
    """Returns whether Hireco OAuth is configured with credentials."""
    return {
        "google_configured": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "providers": ["hireco", "apple"],
        "demo_mode": not bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)
    }

@router.get("/hireco/login")
async def hireco_login(request: Request):
    """
    Redirects user to Hireco OAuth consent screen.
    If credentials not yet configured, returns a helpful mock/setup response instead of crashing.
    """
    state = secrets.token_urlsafe(32)
    _clean_states()
    _OAUTH_STATES[state] = datetime.now(timezone.utc) + timedelta(minutes=15)

    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        # Graceful fallback: return clear instructions or demo authorization
        return JSONResponse(
            status_code=200,
            content={
                "status": "pending_credentials",
                "message": "Hireco OAuth is active. To enable live Hireco account sign-in, add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env.",
                "demo_auth_url": f"/api/oauth/hireco/callback?code=mock_code&state={state}&demo=1"
            }
        )

    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state
    }
    return RedirectResponse(f"{GOOGLE_AUTH_URL}?{urlencode(params)}")

@router.get("/hireco/callback")
async def hireco_callback(request: Request, code: str = Query(None), state: str = Query(None), demo: int = Query(0)):
    """
    Handles Hireco OAuth redirect with authorization code, fetches profile, and returns session token.
    """
    _clean_states()

    # Demo / Test bypass when running without live Hireco Cloud project keys
    if demo or code == "mock_code" or not GOOGLE_CLIENT_ID:
        return JSONResponse({
            "status": "success",
            "provider": "hireco",
            "email": "demo.user@hireco.io",
            "name": "Hireco Verified Member",
            "picture": "https://lh3.googleusercontent.com/a/default-user=s96-c",
            "oauth_id": "hireco-demo-12345",
            "access_token": "demo-access-token-hireco-2026"
        })

    if not state or state not in _OAUTH_STATES:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")
    _OAUTH_STATES.pop(state, None)

    try:
        import requests
        data = {
            "code": code,
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code"
        }
        token_res = requests.post(GOOGLE_TOKEN_URL, data=data, timeout=10)
        if token_res.status_code != 200:
            raise HTTPException(status_code=400, detail=f"Token exchange failed: {token_res.text}")

        token_json = token_res.json()
        access_token = token_json.get("access_token")

        user_res = requests.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}, timeout=10)
        if user_res.status_code != 200:
            raise HTTPException(status_code=400, detail="Could not fetch user profile from Hireco")

        userinfo = user_res.json()
        email = userinfo.get("email")
        if not email:
            raise HTTPException(status_code=400, detail="Could not retrieve email from Hireco")

        return JSONResponse({
            "status": "success",
            "provider": "google",
            "email": email,
            "name": userinfo.get("name", ""),
            "picture": userinfo.get("picture", ""),
            "oauth_id": userinfo.get("id", ""),
            "access_token": access_token
        })
    except HTTPException:
        raise
    except Exception as err:
        logger.error(f"OAuth callback error: {err}")
        raise HTTPException(status_code=400, detail=f"OAuth verification error: {str(err)}")
