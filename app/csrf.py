"""CSRF Protection for Hireco.

Implements double-submit cookie pattern for CSRF protection on state-changing operations.
"""
import os
import secrets
import hmac
import hashlib
from typing import Optional, Set
from fastapi import Request, Response, HTTPException, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.datastructures import MutableHeaders


class CSRFMiddleware(BaseHTTPMiddleware):
    """CSRF protection using double-submit cookie pattern."""
    
    def __init__(
        self,
        app,
        secret_key: Optional[str] = None,
        cookie_name: str = "csrf_token",
        header_name: str = "X-CSRF-Token",
        exempt_methods: Optional[Set[str]] = None,
        exempt_paths: Optional[Set[str]] = None,
        cookie_secure: bool = True,
        cookie_httponly: bool = True,
        cookie_samesite: str = "lax",
        cookie_max_age: int = 3600 * 24 * 30,  # 30 days
    ):
        super().__init__(app)
        self.secret_key = secret_key or os.environ.get("HIRECO_CSRF_SECRET", secrets.token_urlsafe(32))
        self.cookie_name = cookie_name
        self.header_name = header_name
        self.exempt_methods = exempt_methods or {"GET", "HEAD", "OPTIONS", "TRACE"}
        self.exempt_paths = exempt_paths or {
            "/health", "/api/health", "/api/sources", "/api/auth/login",
            "/api/auth/register", "/api/auth/google-login", "/api/auth/apple-login",
            "/api/auth/guest-login", "/api/v1/indexing", "/api/v1/jobs",
            "/static/", "/favicon.ico", "/manifest.json"
        }
        self.cookie_secure = cookie_secure
        self.cookie_httponly = cookie_httponly
        self.cookie_samesite = cookie_samesite
        self.cookie_max_age = cookie_max_age
    
    def _generate_token(self) -> str:
        """Generate a new CSRF token."""
        return secrets.token_urlsafe(32)
    
    def _sign_token(self, token: str) -> str:
        """Sign token with HMAC."""
        signature = hmac.new(
            self.secret_key.encode(),
            token.encode(),
            hashlib.sha256
        ).hexdigest()
        return f"{token}.{signature}"
    
    def _verify_token(self, signed_token: str) -> bool:
        """Verify signed token."""
        try:
            token, signature = signed_token.rsplit(".", 1)
            expected = hmac.new(
                self.secret_key.encode(),
                token.encode(),
                hashlib.sha256
            ).hexdigest()
            return hmac.compare_digest(signature, expected)
        except ValueError:
            return False
    
    def _is_exempt(self, request: Request) -> bool:
        """Check if request is exempt from CSRF protection."""
        if request.method in self.exempt_methods:
            return True
        
        path = request.url.path
        if path.startswith("/api/v1/"):
            return True

        for exempt in self.exempt_paths:
            if path.startswith(exempt):
                return True
        
        return False
    
    def _get_token_from_request(self, request: Request) -> Optional[str]:
        """Extract CSRF token from request."""
        # Check header first
        token = request.headers.get(self.header_name)
        if token:
            return token
        
        # Check form data for _csrf field
        return None
    
    async def dispatch(self, request: Request, call_next):
        # Generate/retrieve CSRF token for cookie
        csrf_cookie = request.cookies.get(self.cookie_name)
        if not csrf_cookie:
            token = self._generate_token()
            signed_token = self._sign_token(token)
        else:
            # Verify existing cookie
            if self._verify_token(csrf_cookie):
                token = csrf_cookie.split(".")[0]
                signed_token = csrf_cookie
            else:
                token = self._generate_token()
                signed_token = self._sign_token(token)
        
        # Add token to request state for templates.
        # Expose the SIGNED token: it is what the server verifies, so the value
        # handed to templates/AJAX must be verifiable (the unsigned value fails).
        request.state.csrf_token = signed_token
        request.state.csrf_header_name = self.header_name
        
        # Check CSRF on non-exempt requests
        if not self._is_exempt(request):
            # Get token from header first
            request_token = request.headers.get(self.header_name)
            
            # For form submissions, also check form data (but don't consume body if not needed)
            if not request_token and request.method == "POST":
                content_type = request.headers.get("content-type", "")
                if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
                    # Store body for downstream use
                    body = await request.body()
                    request._body = body
                    # Parse form data manually
                    if "application/x-www-form-urlencoded" in content_type:
                        from urllib.parse import parse_qs
                        form_data = parse_qs(body.decode())
                        request_token = form_data.get("_csrf", [None])[0] or form_data.get("csrf_token", [None])[0]
                    elif "multipart/form-data" in content_type:
                        # For multipart, we'd need to parse it - skip for now, rely on header
                        pass
            
            if not request_token or not self._verify_token(request_token):
                return Response(
                    content='{"error": "CSRF token missing or invalid"}',
                    status_code=status.HTTP_403_FORBIDDEN,
                    media_type="application/json"
                )
        
        response = await call_next(request)
        
        # Set CSRF cookie if not already set or rotated
        if not csrf_cookie or getattr(request.state, "csrf_rotated", False):
            # Determine if we're on HTTPS - only set Secure if actually on HTTPS
            is_secure = request.url.scheme == "https" and self.cookie_secure
            
            cookie_parts = [
                f"{self.cookie_name}={signed_token}",
                f"Max-Age={self.cookie_max_age}",
                f"Path=/",
                f"SameSite={self.cookie_samesite.capitalize()}",
            ]
            if is_secure:
                cookie_parts.append("Secure")
            if self.cookie_httponly:
                cookie_parts.append("HttpOnly")
            
            response.headers["Set-Cookie"] = "; ".join(cookie_parts)
        
        # Add CSRF token to response headers for AJAX (signed, so it round-trips)
        response.headers["X-CSRF-Token"] = signed_token
        
        return response


def get_csrf_token(request: Request) -> str:
    """Get CSRF token for use in templates."""
    return getattr(request.state, "csrf_token", "")


def csrf_field(request: Request) -> str:
    """Generate hidden input field for CSRF token."""
    token = get_csrf_token(request)
    return f'<input type="hidden" name="_csrf" value="{token}">'