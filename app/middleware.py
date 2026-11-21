"""Middleware utilities: request ID, logging, timing, error handling."""
import time
import uuid
import logging
from typing import Callable, Optional

from fastapi import Request, Response, FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.logging_config import (
    request_id_var, user_id_var, request_context, get_logger, set_request_context, clear_request_context
)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Add request ID to all requests and responses."""
    
    def __init__(self, app, header_name: str = "X-Request-ID", generator: Optional[Callable] = None):
        super().__init__(app)
        self.header_name = header_name
        self.generator = generator or (lambda: str(uuid.uuid4()))
    
    async def dispatch(self, request: Request, call_next):
        # Get or generate request ID
        request_id = request.headers.get(self.header_name) or self.generator()
        request.state.request_id = request_id
        
        # Set context for logging
        token = request_id_var.set(request_id)
        
        try:
            response = await call_next(request)
            response.headers[self.header_name] = request_id
            return response
        finally:
            request_id_var.reset(token)


class RequestTimingMiddleware(BaseHTTPMiddleware):
    """Add request timing headers."""
    
    def __init__(self, app, header_name: str = "X-Response-Time"):
        super().__init__(app)
        self.header_name = header_name
    
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        response.headers[self.header_name] = f"{elapsed_ms:.2f}ms"
        return response


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log HTTP requests with structured logging."""
    
    def __init__(self, app, logger: Optional[logging.Logger] = None, exclude_paths: set = None):
        super().__init__(app)
        self.logger = logger or logging.getLogger("access")
        self.exclude_paths = exclude_paths or {"/health", "/liveness", "/readiness", "/static/", "/favicon.ico"}
    
    async def dispatch(self, request: Request, call_next):
        # Skip excluded paths
        if any(request.url.path.startswith(p) for p in self.exclude_paths):
            return await call_next(request)
        
        start = time.perf_counter()
        request_id = request.state.request_id if hasattr(request.state, 'request_id') else None
        
        # Log request
        self.logger.info(
            "Request started",
            extra={
                "method": request.method,
                "path": request.url.path,
                "query": str(request.query_params),
                "client_ip": request.client.host if request.client else None,
                "user_agent": request.headers.get("user-agent"),
                "request_id": request_id,
            }
        )
        
        try:
            response = await call_next(request)
            elapsed_ms = (time.perf_counter() - start) * 1000
            
            self.logger.info(
                "Request completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "request_id": request_id,
                }
            )
            
            return response
        except Exception as e:
            elapsed_ms = (time.perf_counter() - start) * 1000
            self.logger.error(
                "Request failed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "error": str(e),
                    "elapsed_ms": round(elapsed_ms, 2),
                    "request_id": request_id,
                },
                exc_info=True
            )
            raise


class ErrorHandlingMiddleware(BaseHTTPMiddleware):
    """Global error handler with structured error responses."""
    
    def __init__(self, app, logger: Optional[logging.Logger] = None):
        super().__init__(app)
        self.logger = logger or logging.getLogger("errors")
    
    async def dispatch(self, request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as e:
            request_id = request.state.request_id if hasattr(request.state, 'request_id') else None
            
            # Log error with context
            self.logger.error(
                "Unhandled exception",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "error": str(e),
                    "request_id": request_id,
                },
                exc_info=True
            )
            
            # Return structured error response
            if isinstance(e, HTTPException):
                return JSONResponse(
                    status_code=e.status_code,
                    content={"error": e.detail, "request_id": request_id},
                    headers=e.headers
                )
            
            return JSONResponse(
                status_code=500,
                content={
                    "error": "Internal server error",
                    "message": "An unexpected error occurred",
                    "request_id": request_id
                }
            )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses."""
    
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        
        # Security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        
        # HSTS only on HTTPS
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        
        # Content Security Policy
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdnjs.cloudflare.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com data:; "
            "img-src 'self' data: https:; "
            "connect-src 'self' https://*.supabase.co https://*.supabase.io; "
            "frame-ancestors 'none'; "
            "form-action 'self'; "
            "base-uri 'self'; "
            "object-src 'none'"
        )
        response.headers["Content-Security-Policy"] = csp
        
        return response


def setup_middleware(app: FastAPI) -> None:
    """Set up all middleware in correct order (outermost first)."""
    
    # Order matters - outermost first (executed first on request, last on response)
    
    # 1. Security headers (outermost - applied to all responses)
    app.add_middleware(SecurityHeadersMiddleware)
    
    # 2. Error handling (catches all downstream errors)
    app.add_middleware(ErrorHandlingMiddleware)
    
    # 3. Request timing
    app.add_middleware(RequestTimingMiddleware)
    
    # 4. Request ID (needed by logging)
    app.add_middleware(RequestIDMiddleware)
    
    # 4. Request logging (innermost - sees actual request/response)
    app.add_middleware(RequestLoggingMiddleware)
    
    # Note: Rate limiting, CSRF, CORS should be added via app.add_middleware() in main.py
    # as they have specific configuration needs


# Exception handlers
from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError


async def http_exception_handler(request: Request, exc: HTTPException):
    """Handle HTTP exceptions with structured response."""
    request_id = getattr(request.state, 'request_id', None)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail,
            "status_code": exc.status_code,
            "request_id": getattr(request.state, 'request_id', None)
        },
        headers=exc.headers
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Handle Pydantic validation errors."""
    request_id = getattr(request.state, 'request_id', None)
    errors = []
    for error in exc.errors():
        errors.append({
            "field": ".".join(str(x) for x in error["loc"]),
            "message": error["msg"],
            "type": error["type"]
        })
    
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": "Validation failed",
            "details": errors,
            "request_id": getattr(request.state, 'request_id', None)
        }
    )


async def generic_exception_handler(request: Request, exc: Exception):
    """Catch-all for unhandled exceptions."""
    request_id = getattr(request.state, 'request_id', None)
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": "An unexpected error occurred",
            "request_id": request_id
        }
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all exception handlers."""
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(ValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)