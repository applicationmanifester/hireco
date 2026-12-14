"""Health check utilities with dependency verification."""
from __future__ import annotations
import time
import sqlite3
from datetime import datetime
from typing import Dict, Any, Optional
from dataclasses import dataclass, asdict

try:
    import redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False

from app.config import settings
from app.db import DB_PATH, _connect as db_connect


@dataclass
class HealthCheck:
    """Individual health check result."""
    name: str
    status: str  # "healthy", "degraded", "unhealthy"
    latency_ms: float
    message: str = ""
    details: Dict[str, Any] = None


class HealthChecker:
    """Comprehensive health checker with dependency verification."""
    
    def __init__(self):
        self.checks = []
    
    def check_database(self) -> HealthCheck:
        """Check SQLite database connectivity and basic operations."""
        start = time.perf_counter()
        try:
            with sqlite3.connect(DB_PATH, timeout=5) as conn:
                conn.execute("SELECT 1").fetchone()
                # Check critical tables exist
                tables = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
                    "('users', 'posted_jobs', 'saved_jobs', 'tracked_jobs')"
                ).fetchall()
                table_names = {t[0] for t in tables}
                missing = {"users", "posted_jobs"} - table_names
                
                if missing:
                    return HealthCheck(
                        name="database",
                        status="degraded",
                        latency_ms=(time.perf_counter() - start) * 1000,
                        message=f"Missing critical tables: {missing}",
                        details={"missing_tables": list(missing)}
                    )
                
                return HealthCheck(
                    name="database",
                    status="healthy",
                    latency_ms=(time.perf_counter() - start) * 1000,
                    message="SQLite database accessible",
                    details={"tables_found": len(table_names)}
                )
        except Exception as e:
            return HealthCheck(
                name="database",
                status="unhealthy",
                latency_ms=(time.perf_counter() - start) * 1000,
                message=f"Database error: {str(e)}"
            )
    
    def check_redis(self) -> HealthCheck:
        """Check Redis connectivity if configured."""
        if not REDIS_AVAILABLE:
            return HealthCheck(
                name="redis",
                status="degraded",
                latency_ms=0,
                message="Redis client not installed"
            )
        
        start = time.perf_counter()
        try:
            redis_url = getattr(settings, 'REDIS_URL', 'redis://localhost:6379/0')
            client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
            client.ping()
            info = client.info('memory')
            return HealthCheck(
                name="redis",
                status="healthy",
                latency_ms=(time.perf_counter() - start) * 1000,
                message="Redis connected",
                details={"used_memory_mb": round(info.get('used_memory', 0) / 1024 / 1024, 2)}
            )
        except Exception as e:
            return HealthCheck(
                name="redis",
                # Redis is optional: rate limiting falls back to an in-process store.
                status="degraded",
                latency_ms=(time.perf_counter() - start) * 1000,
                message=f"Redis unavailable; using local fallback: {str(e)}"
            )
    
    def check_disk_space(self) -> HealthCheck:
        """Check available disk space."""
        import shutil
        start = time.perf_counter()
        try:
            total, used, free = shutil.disk_usage(".")
            free_gb = free / (1024 ** 3)
            used_pct = (used / total) * 100
            
            if free_gb < 1:
                status = "unhealthy"
                msg = f"Critical: Only {free_gb:.2f} GB free"
            elif free_gb < 5:
                status = "degraded"
                msg = f"Low disk space: {free_gb:.2f} GB free"
            else:
                status = "healthy"
                msg = f"Disk space OK: {free_gb:.2f} GB free ({used_pct:.1f}% used)"
            
            return HealthCheck(
                name="disk_space",
                status=status,
                latency_ms=(time.perf_counter() - start) * 1000,
                message=msg,
                details={"free_gb": round(free_gb, 2), "used_pct": round(used_pct, 1)}
            )
        except Exception as e:
            return HealthCheck(
                name="disk_space",
                status="unhealthy",
                latency_ms=(time.perf_counter() - start) * 1000,
                message=f"Disk check failed: {str(e)}"
            )
    
    def check_scrapers(self) -> HealthCheck:
        """Check if scrapers can reach their targets (basic connectivity)."""
        start = time.perf_counter()
        if not HTTPX_AVAILABLE:
            return HealthCheck(
                name="scrapers",
                status="degraded",
                latency_ms=0,
                message="httpx not installed - cannot verify"
            )
        
        try:
            # Quick check to a reliable endpoint
            with httpx.Client(timeout=5.0) as client:
                r = client.get("https://httpbin.org/get", follow_redirects=True)
                if r.status_code == 200:
                    return HealthCheck(
                        name="scrapers",
                        status="healthy",
                        latency_ms=(time.perf_counter() - start) * 1000,
                        message="External connectivity OK"
                    )
                return HealthCheck(
                    name="scrapers",
                    status="degraded",
                    latency_ms=(time.perf_counter() - start) * 1000,
                    message=f"HTTP {r.status_code}"
                )
        except Exception as e:
            return HealthCheck(
                name="scrapers",
                status="degraded",
                latency_ms=(time.perf_counter() - start) * 1000,
                message=f"External connectivity issue: {str(e)}"
            )
    
    def run_all(self) -> Dict[str, Any]:
        """Run all health checks."""
        self.checks = [
            self.check_database(),
            self.check_redis(),
            self.check_disk_space(),
            self.check_scrapers(),
        ]
        
        overall = "healthy"
        for check in self.checks:
            if check.status == "unhealthy":
                overall = "unhealthy"
                break
            elif check.status == "degraded" and overall == "healthy":
                overall = "degraded"
        
        return {
            "status": overall,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "checks": [asdict(c) for c in self.checks],
            "summary": {
                "healthy": sum(1 for c in self.checks if c.status == "healthy"),
                "degraded": sum(1 for c in self.checks if c.status == "degraded"),
                "unhealthy": sum(1 for c in self.checks if c.status == "unhealthy"),
            }
        }


# Simple function for use in FastAPI health endpoint
def run_health_checks() -> Dict[str, Any]:
    """Run all health checks and return summary."""
    checker = HealthChecker()
    return checker.run_all()


# Quick check for liveness probe (no external deps)
def liveness_check() -> Dict[str, Any]:
    """Minimal liveness check - just verify process is alive."""
    try:
        with sqlite3.connect(DB_PATH, timeout=1) as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "alive", "timestamp": datetime.utcnow().isoformat() + "Z"}
    except Exception as e:
        return {"status": "dead", "error": str(e), "timestamp": datetime.utcnow().isoformat() + "Z"}


# Readiness probe - checks critical dependencies
def readiness_check() -> Dict[str, Any]:
    """Readiness check - verify service can handle requests."""
    checker = HealthChecker()
    # Only check critical dependencies for readiness
    db_check = checker.check_database()
    
    if db_check.status == "unhealthy":
        return {
            "ready": False,
            "reason": "Database unavailable",
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
    
    return {
        "ready": True,
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "database_latency_ms": db_check.latency_ms
    }
