"""
Two-Factor Authentication (TOTP) for Hireco."""
import os
import logging
import secrets
import pyotp
import qrcode
from io import BytesIO
import base64
from datetime import datetime, timedelta
from typing import Optional, Dict, List
import sqlite3
from contextlib import contextmanager
from dotenv import load_dotenv
load_dotenv()
logger = logging.getLogger(__name__)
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
    with _db_conn() as conn:        conn.executescript("""CREATE TABLE IF NOT EXISTS two_factor_auth (    id INTEGER PRIMARY KEY AUTOINCREMENT,    user_id INTEGER UNIQUE NOT NULL,    secret_key TEXT NOT NULL,    is_enabled INTEGER DEFAULT 0,    backup_codes TEXT,    created_at TEXT NOT NULL,    updated_at TEXT NOT NULL);""")        conn.commit()
def generate_secret() -> str:    return pyotp.random_base32()
def generate_backup_codes(count: int = 8) -> List[str]:    return [secrets.token_urlsafe(8) for _ in range(count)]
def get_qr_code_uri(email: str, secret: str) -> str:    totp = pyotp.TOTP(secret)    provisioning_uri = totp.provisioning_uri(name=email, issuer_name="Hireco")    img = qrcode.make(provisioning_uri)    buffered = BytesIO()    img.save(buffered, format="PNG")    return base64.b64encode(buffered.getvalue()).decode()
def verify_token(secret: str, token: str) -> bool:    totp = pyotp.TOTP(secret)    return totp.verify(token, valid_window=1)
def verify_backup_code(conn: sqlite3.Connection, user_id: int, code: str) -> bool:    cur = conn.execute("SELECT backup_codes FROM two_factor_auth WHERE user_id = ?", (user_id,))    row = cur.fetchone()    if not row or not row["backup_codes"]:        return False    import json    codes = json.loads(row["backup_codes"])    if code in codes:        codes.remove(code)        conn.execute("UPDATE two_factor_auth SET backup_codes = ? WHERE user_id = ?", (json.dumps(codes), user_id))        conn.commit()        return True    return False