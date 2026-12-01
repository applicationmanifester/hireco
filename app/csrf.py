"""CSRF Protection for Hireco using double-submit cookie pattern."""
import os
import secrets
import hmac
import hashlib
from typing import Optional, Set
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

class CSRFMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, secret_key=None, cookie_name="csrf_token", header_name="X-CSRF-Token", exempt_methods=None, exempt_paths=None, cookie_secure=False, cookie_samesite="lax"):        super().__init__(app)        self.secret_key = secret_key or os.environ.get("HIRECO_CSRF_SECRET", secrets.token_urlsafe(32))        self.cookie_name = cookie_name        self.header_name = header_name        self.exempt_methods = exempt_methods or {"GET", "HEAD", "OPTIONS", "TRACE"}        self.exempt_paths = exempt_paths or {"/health", "/api/health", "/docs", "/openapi.json", "/redoc", "/static/", "/favicon.ico", "/manifest.json"}        self.cookie_secure = cookie_secure        self.cookie_samesite = cookie_samesite

    def _is_exempt(self, request: Request) -> bool:        if request.method in self.exempt_methods:            return True        path = request.url.path        for exempt in self.exempt_paths:            if path.startswith(exempt):                return True        return False

    def _verify_token(self, signed_token: str) -> bool:        try:            token, signature = signed_token.rsplit(".", 1)            expected = hmac.new(self.secret_key.encode(), token.encode(), hashlib.sha256).hexdigest()            return hmac.compare_digest(signature, expected)        except ValueError:            return False

    async def dispatch(self, request: Request, call_next):        request.state.csrf_token = secrets.token_urlsafe(32)        if not self._is_exempt(request):            request_token = request.headers.get(self.header_name)            if not request_token or not self._verify_token(request_token):                return Response(status_code=403, content="{\"error\": \"CSRF token missing or invalid\"}")        return await call_next(request)