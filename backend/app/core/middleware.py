"""HTTP middleware for X-Request-ID tracing, security headers, and API rate limiting."""

import hashlib
import time
from uuid import uuid4

import structlog
from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

from app.core.logging import get_logger
from app.services.rate_limit import RateLimiter

logger = get_logger("app.http")

EXEMPT_RATE_LIMIT_PATHS: frozenset[str] = frozenset({"/", "/health"})


def _extract_rate_limit_key(request: Request) -> str:
    """Bucket authenticated callers by hashed bearer token (per tenant/user), else client IP."""
    auth_header = request.headers.get("authorization", "").strip()
    if auth_header.lower().startswith("bearer ") and len(auth_header) > 12:
        digest = hashlib.sha256(auth_header[7:].encode("utf-8")).hexdigest()[:24]
        return f"api:tok:{digest}"
    client_ip = request.client.host if request.client else "unknown"
    return f"api:ip:{client_ip}"


class SecurityAndRequestMiddleware(BaseHTTPMiddleware):
    """Attach request IDs, security headers, structured access logs, and API rate limits."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        rate_limiter: RateLimiter,
        requests_per_minute: int = 120,
    ) -> None:
        super().__init__(app)
        self._rate_limiter = rate_limiter
        self._requests_per_minute = requests_per_minute

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        request_id = request.headers.get("x-request-id", "").strip() or uuid4().hex
        start = time.perf_counter()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        if request.url.path not in EXEMPT_RATE_LIMIT_PATHS:
            bucket_key = _extract_rate_limit_key(request)
            decision = await self._rate_limiter.check(
                bucket_key,
                limit=self._requests_per_minute,
                window_seconds=60,
            )
            if not decision.allowed:
                response: Response = JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={"detail": "Rate limit exceeded. Please try again shortly."},
                )
                response.headers["Retry-After"] = str(decision.retry_after_seconds)
                self._apply_headers(response, request_id, decision.limit, decision.remaining)
                return response
            remaining_header = decision.remaining
            limit_header = decision.limit
        else:
            remaining_header = None
            limit_header = None

        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        self._apply_headers(response, request_id, limit_header, remaining_header)
        logger.info(
            "http_request_completed",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            latency_ms=elapsed_ms,
        )
        return response

    @staticmethod
    def _apply_headers(
        response: Response,
        request_id: str,
        limit: int | None,
        remaining: int | None,
    ) -> None:
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if limit is not None and remaining is not None:
            response.headers["X-RateLimit-Limit"] = str(limit)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
