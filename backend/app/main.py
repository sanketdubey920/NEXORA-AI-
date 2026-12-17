"""FastAPI application entry point with Redis rate limiting, global CSRF, and safe errors."""

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import (
    applications,
    auth,
    conversations,
    interviews,
    profile,
    research_and_career,
    resumes,
    uploads,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.rate_limit import RedisSlidingWindowRateLimiter, classify_rate_limit_rule
from app.core.security import verify_csrf_token

settings = get_settings()
logger = configure_logging()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs" if settings.environment != "production" else None,
    redoc_url="/redoc" if settings.environment != "production" else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
)

_CSRF_EXEMPT_PATHS = {
    f"{settings.api_v1_prefix}/auth/login",
    f"{settings.api_v1_prefix}/auth/register",
    f"{settings.api_v1_prefix}/auth/logout",
}

rate_limiter = RedisSlidingWindowRateLimiter(
    redis_url=settings.redis_url,
    fail_open=settings.rate_limit_fail_open,
)


@app.middleware("http")
async def security_rate_limit_and_csrf(request: Request, call_next) -> Response:
    """Enforce Redis sliding-window rate limits, global CSRF on cookie mutations, and headers."""
    # 1. Shared Redis sliding-window rate limiting
    client_ip = request.client.host if request.client else "unknown"
    rule = classify_rate_limit_rule(request.url.path)
    try:
        allowed, _count = rate_limiter.check_allowed(client_ip, rule)
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"detail": "Rate limiter unavailable."},
        )
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded. Please slow down."},
        )

    # 2. Global CSRF check for cookie-authenticated state-changing requests
    cfg = get_settings()
    if (
        cfg.enforce_csrf
        and request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and request.url.path.startswith(cfg.api_v1_prefix)
        and request.url.path not in _CSRF_EXEMPT_PATHS
        and "access_token" in request.cookies
        and not request.headers.get("Authorization", "").startswith("Bearer ")
    ):
        csrf_cookie = request.cookies.get("csrf_token")
        csrf_header = request.headers.get("X-CSRF-Token")
        if not verify_csrf_token(csrf_cookie, csrf_header):
            return JSONResponse(
                status_code=403,
                content={"detail": "Invalid or missing CSRF token."},
            )

    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.exception_handler(Exception)
async def safe_provider_exception_handler(request: Request, exc: Exception) -> Response:
    """Map external LLM quota/timeout/validation failures to clean HTTP codes without leaking secrets."""
    from app.ai.providers import classify_llm_error

    cfg = get_settings()
    status_code, detail = classify_llm_error(exc, cfg.llm_provider)
    if status_code >= 500:
        logger.exception("Unhandled error on %s (%s)", request.url.path, type(exc).__name__)
    else:
        logger.warning("Request error %s on %s (%s)", status_code, request.url.path, type(exc).__name__)
    return JSONResponse(status_code=status_code, content={"detail": detail})


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": settings.app_name, "environment": settings.environment}


@app.get(f"{settings.api_v1_prefix}/health", tags=["system"])
async def api_v1_health_check() -> dict[str, str]:
    """Versioned API liveness probe."""
    return {"status": "ok", "version": "v1"}


@app.get(f"{settings.api_v1_prefix}/health/ready", tags=["system"])
async def readiness_check() -> Response:
    """Database connectivity readiness probe."""
    from app.db.session import get_session_factory

    try:
        session = get_session_factory()()
        try:
            session.execute(text("SELECT 1"))
        finally:
            session.close()
        return JSONResponse(status_code=200, content={"status": "ready", "database": "connected"})
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "database": "unreachable"},
        )


app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(profile.router, prefix=settings.api_v1_prefix)
app.include_router(resumes.router, prefix=settings.api_v1_prefix)
app.include_router(applications.router, prefix=settings.api_v1_prefix)
app.include_router(conversations.router, prefix=settings.api_v1_prefix)
app.include_router(interviews.router, prefix=settings.api_v1_prefix)
app.include_router(research_and_career.router, prefix=settings.api_v1_prefix)
app.include_router(uploads.router, prefix=settings.api_v1_prefix)
