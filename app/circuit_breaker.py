"""Circuit breaker for scraper tasks.

Protects against cascading failures when external job boards (Indeed,
LinkedIn, Naukri, etc.) are down or rate-limiting. Uses a simple
state machine: CLOSED -> OPEN -> HALF_OPEN.

Usage:

    breaker = CircuitBreaker(name="indeed", failure_threshold=3, recovery_timeout=60)

    async def scrape_with_protection():
        async with breaker.call():
            return await scrape_indeed()
"""

from __future__ import annotations

import asyncio
import logging
import time
from enum import Enum
from typing import Any, Callable, Optional

logger = logging.getLogger("hireco.circuit_breaker")


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreakerError(Exception):
    """Raised when the circuit is OPEN and calls are rejected."""


class CircuitBreaker:
    """Async-friendly circuit breaker.

    Parameters
    ----------
    name : str
        Human-readable name (used in logs/metrics).
    failure_threshold : int
        Number of consecutive failures before opening the circuit.
    recovery_timeout : float
        Seconds to wait before transitioning from OPEN to HALF_OPEN.
    expected_exception : type | tuple[type]
        Exception(s) that count as failures.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        expected_exception: type | tuple[type] = Exception,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._last_failure_time: Optional[float] = None
        self._lock = asyncio.Lock()

    @property
    def state(self) -> CircuitState:
        return self._state

    @property
    def failure_count(self) -> int:
        return self._failure_count

    async def _record_success(self) -> None:
        async with self._lock:
            self._failure_count = 0
            self._state = CircuitState.CLOSED

    async def _record_failure(self) -> None:
        async with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.monotonic()
            if self._failure_count >= self.failure_threshold:
                self._state = CircuitState.OPEN
                logger.warning(
                    "Circuit breaker %s OPEN after %d failures",
                    self.name,
                    self._failure_count,
                )

    async def _can_attempt(self) -> bool:
        async with self._lock:
            if self._state == CircuitState.CLOSED:
                return True

            if self._state == CircuitState.OPEN:
                if (
                    self._last_failure_time is not None
                    and time.monotonic() - self._last_failure_time
                    >= self.recovery_timeout
                ):
                    self._state = CircuitState.HALF_OPEN
                    logger.info("Circuit breaker %s HALF_OPEN", self.name)
                    return True
                return False

            # HALF_OPEN — allow one trial call
            return True

    async def call(self, func: Callable[..., Any], *args, **kwargs) -> Any:
        """Execute *func* with circuit protection."""
        if not await self._can_attempt():
            raise CircuitBreakerError(f"Circuit breaker {self.name} is OPEN")

        try:
            result = await func(*args, **kwargs)
            await self._record_success()
            return result
        except self.expected_exception as exc:
            await self._record_failure()
            raise

    async def __aenter__(self) -> "CircuitBreaker":
        if not await self._can_attempt():
            raise CircuitBreakerError(f"Circuit breaker {self.name} is OPEN")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type is not None:
            await self._record_failure()
        else:
            await self._record_success()


# Pre-built breakers for known job sources — imported by scrapers/tasks.py
INDEED_BREAKER = CircuitBreaker(name="indeed", failure_threshold=3, recovery_timeout=120.0)
LINKEDIN_BREAKER = CircuitBreaker(name="linkedin", failure_threshold=3, recovery_timeout=120.0)
NAUKRI_BREAKER = CircuitBreaker(name="naukri", failure_threshold=3, recovery_timeout=120.0)
GENERIC_BREAKER = CircuitBreaker(name="generic", failure_threshold=5, recovery_timeout=60.0)

BREAKERS_BY_SOURCE: dict[str, CircuitBreaker] = {
    "indeed": INDEED_BREAKER,
    "linkedin": LINKEDIN_BREAKER,
    "naukri": NAUKRI_BREAKER,
}
