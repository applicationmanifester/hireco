"""Auth module (self-contained).

Provides user registration, login (OAuth2 password bearer), and current-user
dependency backed by the shared Hireco SQLite database.

Endpoints (mounted under /api/auth):
    POST /register   — create a new user account
    POST /login      — obtain a JWT access token
    GET  /me         — return the authenticated user's profile

Dependencies:
    get_current_user — FastAPI Depends that resolves a Bearer token to a user dict
"""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, Field

from app.models import Token, TokenData, User, UserCreate, UserInDB

load_dotenv()

SECRET_KEY = os.getenv("HIRECO_SECRET_KEY")
if not SECRET_KEY:
    import warnings
    warnings.warn(
        "HIRECO_SECRET_KEY not set! Using ephemeral key - tokens will be invalid on restart. "
        "Set HIRECO_SECRET_KEY in production.",
        RuntimeWarning
    )
    import secrets
    SECRET_KEY = secrets.token_urlsafe(32)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("HIRECO_TOKEN_EXPIRE_MINUTES", "60"))

# ── Rate limiting (in-memory, per-IP) ──
import time as _time
_RATE_LIMIT_WINDOW = 60  # seconds
_RATE_LIMIT_MAX_ATTEMPTS = 10
_rate_limit_records: dict[str, list[float]] = {}


def _check_rate_limit(key: str) -> bool:
    """Return True if the request is allowed, False if rate-limited."""
    now = _time.time()
    window_start = now - _RATE_LIMIT_WINDOW
    times = _rate_limit_records.get(key, [])
    times = [t for t in times if t > window_start]
    if len(times) >= _RATE_LIMIT_MAX_ATTEMPTS:
        return False
    times.append(now)
    _rate_limit_records[key] = times
    return True

_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hireco.db"
)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
router = APIRouter(prefix="/api/auth", tags=["auth"])


@contextmanager
def _db_conn():
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def get_user_by_email(conn: sqlite3.Connection, email: str) -> Optional[dict]:
    cur = conn.execute("SELECT * FROM users WHERE email = ?", (email,))
    row = cur.fetchone()
    if row is None:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, row))


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> Optional[dict]:
    cur = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    row = cur.fetchone()
    if row is None:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, row))


def authenticate_user(conn: sqlite3.Connection, email: str, password: str) -> Optional[dict]:
    user = get_user_by_email(conn, email)
    if not user:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    if not user.get("is_active"):
        return None
    return user


async def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: Optional[str] = payload.get("sub")
        if email is None:
            raise credentials_exception
        token_data = TokenData(email=email)
    except JWTError:
        raise credentials_exception
    with _db_conn() as conn:
        user = get_user_by_email(conn, token_data.email)
        if user is None:
            raise credentials_exception
        return {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role"],
            "is_active": bool(user["is_active"]),
            "created_at": user.get("created_at", ""),
        }


@router.post("/register", response_model=User, status_code=status.HTTP_201_CREATED)
def register(user_in: UserCreate):
    with _db_conn() as conn:
        if get_user_by_email(conn, user_in.email):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already registered",
            )
        hashed = get_password_hash(user_in.password)
        now = datetime.now(timezone.utc).isoformat()
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, full_name, role, is_active, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_in.email, hashed, user_in.full_name or "", "jobseeker", 1, now, now),
        )
        conn.commit()
        user = get_user_by_id(conn, cur.lastrowid)
        return {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role"],
            "is_active": bool(user["is_active"]),
            "created_at": user.get("created_at", ""),
        }


@router.post("/login", response_model=Token)
def login(request: Request, form_data):
    client_ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(f"login:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )
    with _db_conn() as conn:
        user = authenticate_user(conn, form_data.username, form_data.password)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        access_token = create_access_token(data={"sub": user["email"]})
        return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=User)
def read_users_me(current_user: dict = Depends(get_current_user)):
    return {
        "id": current_user["id"],
        "email": current_user["email"],
        "full_name": current_user["full_name"],
        "role": current_user["role"],
        "is_active": current_user["is_active"],
        "created_at": current_user.get("created_at", ""),
    }


@router.post("/logout")
def logout():
    """Client-side logout endpoint. Tokens are stateless JWTs; the frontend
    clears its stored credentials. Present so the frontend's
    POST /api/auth/logout returns 200 instead of 404."""
    return {"success": True, "message": "Logged out"}
