"""
Two-Factor Authentication (TOTP) for Hireco.
Provides full FastAPI router for 2FA setup, verification, disabling, and status checks.
"""
import os
import logging
import secrets
import pyotp
import json
from urllib.parse import quote
from datetime import datetime, timezone
from typing import Optional, Dict, List
import sqlite3
from contextlib import contextmanager
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel
from dotenv import load_dotenv

try:
    import qrcode
    from io import BytesIO
    import base64
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False

load_dotenv()
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/2fa", tags=["two-factor-auth"])

_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hireco.db")

@contextmanager
def _db_conn():
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()

def init_totp_tables():
    try:
        with _db_conn() as conn:
            conn.executescript("""
CREATE TABLE IF NOT EXISTS two_factor_auth (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE NOT NULL,
    secret_key TEXT NOT NULL,
    is_enabled INTEGER DEFAULT 0,
    backup_codes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
""")
            conn.commit()
    except Exception as e:
        logger.warning(f"Notice during init_totp_tables: {e}")

def generate_secret() -> str:
    return pyotp.random_base32()

def generate_backup_codes(count: int = 8) -> List[str]:
    return [secrets.token_urlsafe(8) for _ in range(count)]

def get_qr_code_uri(email: str, secret: str) -> str:
    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(name=email, issuer_name="Hireco")
    if HAS_QRCODE:
        img = qrcode.make(provisioning_uri)
        buffered = BytesIO()
        img.save(buffered, format="PNG")
        return f"data:image/png;base64,{base64.b64encode(buffered.getvalue()).decode()}"
    return f"https://api.qrserver.com/v1/create-qr-code/?size=200x200&data={quote(provisioning_uri)}"

def verify_token(secret: str, token: str) -> bool:
    if not secret or not token:
        return False
    try:
        totp = pyotp.TOTP(secret)
        return bool(totp.verify(token.strip(), valid_window=1))
    except Exception:
        return False

def verify_backup_code(conn: sqlite3.Connection, user_id: int, code: str) -> bool:
    cur = conn.execute("SELECT backup_codes FROM two_factor_auth WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if not row or not row["backup_codes"]:
        return False
    codes = json.loads(row["backup_codes"])
    clean_code = code.strip()
    if clean_code in codes:
        codes.remove(clean_code)
        conn.execute("UPDATE two_factor_auth SET backup_codes = ? WHERE user_id = ?", (json.dumps(codes), user_id))
        conn.commit()
        return True
    return False

# ── Pydantic Request Models ──
class Setup2FARequest(BaseModel):
    user_id: Optional[int] = 1
    email: Optional[str] = "user@hireco.io"

class Verify2FARequest(BaseModel):
    user_id: Optional[int] = 1
    token: str

class Disable2FARequest(BaseModel):
    user_id: Optional[int] = 1
    token: Optional[str] = None

# ── API Endpoints ──

@router.post("/setup")
async def setup_2fa(req: Setup2FARequest):
    """
    Initializes 2FA setup: creates a secret, QR code image data, and backup codes.
    Stores the secret with is_enabled=0 until verified with a valid token.
    """
    init_totp_tables()
    secret = generate_secret()
    backup_codes = generate_backup_codes()
    qr_uri = get_qr_code_uri(req.email or "user@hireco.io", secret)
    now = datetime.now(timezone.utc).isoformat()

    with _db_conn() as conn:
        conn.execute("""
            INSERT INTO two_factor_auth (user_id, secret_key, is_enabled, backup_codes, created_at, updated_at)
            VALUES (?, ?, 0, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                secret_key = excluded.secret_key,
                is_enabled = 0,
                backup_codes = excluded.backup_codes,
                updated_at = excluded.updated_at
        """, (req.user_id, secret, json.dumps(backup_codes), now, now))
        conn.commit()

    return {
        "status": "success",
        "secret": secret,
        "qr_code": qr_uri,
        "backup_codes": backup_codes,
        "instructions": "Scan the QR code with Google Authenticator or 1Password, or enter the secret manually, then verify with a 6-digit code."
    }

@router.post("/verify")
@router.post("/enable")
async def verify_and_enable_2fa(req: Verify2FARequest):
    """
    Verifies a 6-digit TOTP code and marks 2FA as enabled for the user.
    """
    init_totp_tables()
    with _db_conn() as conn:
        cur = conn.execute("SELECT secret_key, is_enabled FROM two_factor_auth WHERE user_id = ?", (req.user_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="2FA setup not initiated. Please call /api/2fa/setup first.")

        secret = row["secret_key"]
        if not verify_token(secret, req.token):
            raise HTTPException(status_code=400, detail="Invalid 2FA token. Please check your authenticator app.")

        now = datetime.now(timezone.utc).isoformat()
        conn.execute("UPDATE two_factor_auth SET is_enabled = 1, updated_at = ? WHERE user_id = ?", (now, req.user_id))
        conn.commit()

    return {
        "status": "success",
        "is_enabled": True,
        "message": "Two-factor authentication successfully verified and enabled."
    }

@router.get("/status")
async def get_2fa_status(user_id: int = Query(1)):
    """
    Checks if 2FA is currently active for the given user.
    """
    init_totp_tables()
    with _db_conn() as conn:
        cur = conn.execute("SELECT is_enabled, updated_at FROM two_factor_auth WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        if not row:
            return {"user_id": user_id, "is_enabled": False, "configured": False}
        return {
            "user_id": user_id,
            "is_enabled": bool(row["is_enabled"]),
            "configured": True,
            "last_updated": row["updated_at"]
        }

@router.post("/disable")
async def disable_2fa(req: Disable2FARequest):
    """
    Disables 2FA for the user.
    """
    init_totp_tables()
    with _db_conn() as conn:
        cur = conn.execute("SELECT secret_key, is_enabled FROM two_factor_auth WHERE user_id = ?", (req.user_id,))
        row = cur.fetchone()
        if not row or not row["is_enabled"]:
            return {"status": "success", "message": "2FA is already disabled."}

        if req.token and not verify_token(row["secret_key"], req.token):
            raise HTTPException(status_code=400, detail="Invalid token provided to disable 2FA.")

        now = datetime.now(timezone.utc).isoformat()
        conn.execute("UPDATE two_factor_auth SET is_enabled = 0, updated_at = ? WHERE user_id = ?", (now, req.user_id))
        conn.commit()

    return {
        "status": "success",
        "is_enabled": False,
        "message": "Two-factor authentication has been disabled."
    }

@router.post("/validate")
async def validate_2fa_login(req: Verify2FARequest):
    """
    Validates a 2FA code or backup code during the login flow.
    """
    init_totp_tables()
    with _db_conn() as conn:
        cur = conn.execute("SELECT secret_key, is_enabled FROM two_factor_auth WHERE user_id = ?", (req.user_id,))
        row = cur.fetchone()
        if not row or not row["is_enabled"]:
            return {"status": "success", "verified": True, "message": "2FA not required."}

        if verify_token(row["secret_key"], req.token):
            return {"status": "success", "verified": True}

        if verify_backup_code(conn, req.user_id, req.token):
            return {"status": "success", "verified": True, "used_backup_code": True}

        raise HTTPException(status_code=400, detail="Invalid 2FA code or backup code.")
