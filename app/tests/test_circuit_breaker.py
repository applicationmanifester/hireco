"""Tests for the circuit breaker (app/circuit_breaker.py)."""

import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.circuit_breaker import CircuitBreaker, CircuitBreakerError, CircuitState


def test_circuit_breaker_closes_after_success():
    async def _run():
        breaker = CircuitBreaker(name="test", failure_threshold=3, recovery_timeout=1.0)
        calls = []

        async def flaky():
            calls.append(1)
            return "ok"

        result = await breaker.call(flaky)
        assert result == "ok"
        assert breaker.state == CircuitState.CLOSED

    asyncio.run(_run())


def test_circuit_breaker_opens_after_failures():
    async def _run():
        breaker = CircuitBreaker(name="test", failure_threshold=2, recovery_timeout=1.0)

        async def always_fail():
            raise ValueError("boom")

        for _ in range(2):
            try:
                await breaker.call(always_fail)
            except ValueError:
                pass

        assert breaker.state == CircuitState.OPEN

        # Next call should be rejected immediately
        try:
            await breaker.call(always_fail)
            assert False, "Expected CircuitBreakerError"
        except CircuitBreakerError:
            pass

    asyncio.run(_run())
