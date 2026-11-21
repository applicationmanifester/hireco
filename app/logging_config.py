"""Structured JSON logging configuration."""
import json
import logging
import sys
import traceback
from datetime import datetime
from typing import Any, Dict, Optional
from contextvars import ContextVar

# Context variable for request ID propagation
request_id_var: ContextVar[Optional[str]] = ContextVar('request_id', default=None)
user_id_var: ContextVar[Optional[int]] = ContextVar('user_id', default=None)


class JSONFormatter(logging.Formatter):
    """JSON log formatter with request context."""
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.hostname = self._get_hostname()
    
    def _get_hostname(self) -> str:
        import socket
        try:
            return socket.gethostname()
        except Exception:
            return "unknown"
    
    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "host": self.hostname,
        }
        
        # Add request context if available
        request_id = request_id_var.get()
        if request_id:
            log_data["request_id"] = request_id
        
        user_id = user_id_var.get()
        if user_id:
            log_data["user_id"] = user_id
        
        # Add extra fields from record
        extra_fields = {}
        for key, value in record.__dict__.items():
            if key not in {
                'name', 'msg', 'args', 'levelname', 'levelno', 'pathname',
                'filename', 'module', 'lineno', 'funcName', 'created',
                'msecs', 'relativeCreated', 'thread', 'threadName',
                'processName', 'process', 'message', 'exc_info', 'exc_text',
                'stack_info', 'getMessage'
            } and not key.startswith('_'):
                extra_fields[key] = value
        
        if extra_fields:
            log_data["extra"] = extra_fields
        
        # Add exception info if present
        if record.exc_info:
            log_data["exception"] = {
                "type": record.exc_info[0].__name__,
                "message": str(record.exc_info[1]),
                "traceback": traceback.format_exception(*record.exc_info)
            }
        
        return json.dumps(log_data, default=str)


class PlainTextFormatter(logging.Formatter):
    """Human-readable formatter for development."""
    
    def format(self, record: logging.LogRecord) -> str:
        request_id = request_id_var.get()
        user_id = user_id_var.get()
        
        prefix = f"{datetime.utcnow().isoformat()} {record.levelname:8s} [{record.name}]"
        if request_id:
            prefix += f" req_id={request_id[:8]}"
        if user_id:
            prefix += f" user={user_id}"
        
        msg = record.getMessage()
        
        if record.exc_info:
            msg += "\n" + "".join(traceback.format_exception(*record.exc_info))
        
        return f"{prefix} {msg}"


def setup_logging(
    level: str = "INFO",
    json_format: bool = False,
    log_file: Optional[str] = None
) -> None:
    """Configure application logging."""
    
    # Clear existing handlers
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    
    # Set level
    level_map = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    root_logger.setLevel(level_map.get(level.upper(), logging.INFO))
    
    # Choose formatter
    formatter = JSONFormatter() if json_format else PlainTextFormatter()
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)
    
    # File handler if specified
    if log_file:
        import os
        os.makedirs(os.path.dirname(log_file) or '.', exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setFormatter(JSONFormatter())
        root_logger.addHandler(file_handler)
    
    # Set specific logger levels
    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Get logger with context support."""
    return logging.getLogger(name)


def set_request_context(request_id: str = None, user_id: int = None) -> None:
    """Set request context for logging."""
    if request_id:
        request_id_var.set(request_id)
    if user_id:
        user_id_var.set(user_id)


def clear_request_context() -> None:
    """Clear request context."""
    request_id_var.set(None)
    user_id_var.set(None)


class RequestContextFilter(logging.Filter):
    """Filter to add request context to log records."""
    
    def filter(self, record: logging.LogRecord) -> bool:
        request_id = request_id_var.get()
        user_id = user_id_var.get()
        if request_id:
            record.request_id = request_id
        if user_id:
            record.user_id = user_id
        return True


# Context manager for request-scoped logging
class request_context:
    """Context manager for request-scoped logging context."""
    
    def __init__(self, request_id: str = None, user_id: int = None):
        self.request_id = request_id
        self.user_id = user_id
        self.prev_request_id = None
        self.prev_user_id = None
    
    def __enter__(self):
        self.prev_request_id = request_id_var.get()
        self.prev_user_id = user_id_var.get()
        if self.request_id:
            request_id_var.set(self.request_id)
        if self.user_id:
            user_id_var.set(self.user_id)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.prev_request_id:
            request_id_var.set(self.prev_request_id)
        else:
            request_id_var.set(None)
        if self.prev_user_id:
            user_id_var.set(self.prev_user_id)
        else:
            user_id_var.set(None)
        return False


# Pre-configured loggers for common use cases
def get_access_logger() -> logging.Logger:
    """Logger for HTTP access logs."""
    logger = logging.getLogger("access")
    logger.propagate = False
    return logger


def get_security_logger() -> logging.Logger:
    """Logger for security events."""
    logger = logging.getLogger("security")
    logger.propagate = False
    return logger


def get_audit_logger() -> logging.Logger:
    """Logger for audit events."""
    logger = logging.getLogger("audit")
    logger.propagate = False
    return logger