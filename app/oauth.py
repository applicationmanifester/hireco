"""
Google OAuth2 social login for Hireco."""
import os
import logging
from urllib.parse import urlencode
from authlib.integrations.requests.client import OAuth2Session
import requests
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
@router.get("/google/login")
async def google_login(request: Request):
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        raise HTTPException(status_code=500, detail="Google OAuth not configured")
    oauth = OAuth2Session(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, redirect_uri=GOOGLE_REDIRECT_URI, scope=SCOPE)
    authorization_url, state = oauth.authorization_url(GOOGLE_AUTH_URL, access_type="offline", prompt="consent")
    request.session["oauth_state"] = state
    return RedirectResponse(authorization_url)
@router.get("/google/callback")
async def google_callback(request: Request, code: str = Query(...), state: str = Query(None)):
    stored_state = request.session.pop("oauth_state", None)
    if not state or state != stored_state:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")
    oauth = OAuth2Session(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, redirect_uri=GOOGLE_REDIRECT_URI, scope=SCOPE)
    token = oauth.fetch_token(GOOGLE_TOKEN_URL, code=code)
    userinfo_resp = oauth.get(GOOGLE_USERINFO_URL)
    userinfo = userinfo_resp.json()
    email = userinfo.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Could not retrieve email from Google")
    return JSONResponse({"provider": "google", "email": email,
        "name": userinfo.get("name", ""), "picture": userinfo.get("picture", ""),
        "oauth_id": userinfo.get("id", ""), "access_token": token.get("access_token", "")})