import asyncio
import contextlib
import logging
import logging.handlers
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)

from app.config import settings
from app.redis import close_redis, init_redis
from app.services import telegram as _telegram
from app.services.expiry import expire_pending_requests_loop
from app.services.telegram import setup_webhook as setup_telegram_webhook
from app.services.telegram import start_polling as start_telegram_polling

# ---------------------------------------------------------------------------
# Logging setup — write all logs to logs/backend.log
# ---------------------------------------------------------------------------
_log_dir = Path(__file__).resolve().parent.parent / "logs"
_log_dir.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.handlers.RotatingFileHandler(
            _log_dir / "backend.log",
            maxBytes=5_000_000,
            backupCount=3,
        ),
        logging.StreamHandler(),
    ],
)

# Quiet noisy libraries
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)


class _HealthCheckFilter(logging.Filter):
    """Suppress repetitive health check log lines."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/health" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_HealthCheckFilter())


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_redis()

    # Auto-rebuild Redis spending counters if Redis is empty (e.g. after data loss)
    try:
        from app.services.redis_rebuild import (
            check_redis_needs_rebuild,
            rebuild_all_counters,
        )

        if await check_redis_needs_rebuild():
            logging.getLogger(__name__).info(
                "Redis has no spending keys — rebuilding counters from DB"
            )
            result = await rebuild_all_counters()
            logging.getLogger(__name__).info("Redis rebuild complete: %s", result)
    except Exception as exc:
        logging.getLogger(__name__).exception("Failed to auto-rebuild Redis counters")
        try:
            from app.services.telegram import send_alert_notification

            await send_alert_notification(
                f"🚨 Startup error: Redis rebuild failed\n"
                f"{type(exc).__name__}: {exc}"
            )
        except Exception:
            pass

    expiry_task = asyncio.create_task(expire_pending_requests_loop())

    # Reconciliation: periodic Redis ↔ DB counter sync
    from app.services.reconciliation import reconciliation_loop

    reconciliation_task = asyncio.create_task(reconciliation_loop())

    # Playground: periodic cleanup of expired sessions
    playground_task = None
    if settings.playground_enabled:

        async def _playground_cleanup_loop():
            from app.database import async_session
            from app.services.playground import cleanup_expired_sessions

            while True:
                await asyncio.sleep(1800)  # every 30 minutes
                try:
                    async with async_session() as db:
                        await cleanup_expired_sessions(db)
                except Exception:
                    logging.getLogger(__name__).exception("Playground cleanup failed")

        playground_task = asyncio.create_task(_playground_cleanup_loop())

    # Telegram: use webhook in production, long polling in dev
    telegram_task = None
    if settings.telegram_bot_token:
        if "localhost" in settings.frontend_url:
            telegram_task = asyncio.create_task(start_telegram_polling())
        else:
            await setup_telegram_webhook()

    yield

    expiry_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await expiry_task
    reconciliation_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await reconciliation_task
    if telegram_task:
        telegram_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await telegram_task
    if playground_task:
        playground_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await playground_task
    await close_redis()


app = FastAPI(
    title="LetAgentPay API",
    version="0.1.0",
    lifespan=lifespan,
)

_cors_origins = [settings.frontend_url]
# In dev, also allow 127.0.0.1 variant so both localhost and 127.0.0.1 work
if "localhost" in settings.frontend_url:
    _cors_origins.append(settings.frontend_url.replace("localhost", "127.0.0.1"))


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
        )
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response


class SlidingSessionMiddleware(BaseHTTPMiddleware):
    """Refresh JWT cookie when more than 50% of its lifetime has elapsed.

    This turns a fixed 7-day token into a sliding window: the token expires
    7 days after the *last activity*, not 7 days after login.
    """

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)

        token = request.cookies.get("access_token")
        if not token:
            return response

        try:
            import jwt as pyjwt

            from app.utils import utcnow

            payload = pyjwt.decode(
                token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
            )
            iat = payload.get("iat")
            exp = payload.get("exp")
            if iat is None or exp is None:
                return response

            now_ts = utcnow().timestamp()
            lifetime = exp - iat
            elapsed = now_ts - iat

            # Refresh when >50% of lifetime has elapsed
            if elapsed > lifetime * 0.5:
                from datetime import timedelta

                new_exp = utcnow() + timedelta(days=settings.access_token_expire_days)
                payload["iat"] = int(utcnow().timestamp())
                payload["exp"] = new_exp
                new_token = pyjwt.encode(
                    payload, settings.jwt_secret, algorithm=settings.jwt_algorithm
                )
                response.set_cookie(
                    key="access_token",
                    value=new_token,
                    httponly=True,
                    secure=settings.cookie_secure,
                    samesite="lax",
                    max_age=settings.access_token_expire_days * 86400,
                )
        except Exception:
            logger.debug("Token refresh failed", exc_info=True)

        return response


class RejectNullBytesMiddleware(BaseHTTPMiddleware):
    """Reject NUL bytes in the path or query string.

    Postgres text columns cannot hold 0x00, so a smuggled NUL reaches asyncpg
    and blows up as CharacterNotInRepertoireError — a 500 on every route that
    puts a raw string into a WHERE clause. One guard here beats 27 of them.

    ponytail: path and query only; a NUL inside a JSON body still reaches the
    DB. Buffering every request body to check it costs more than it saves —
    add per-field validation if a body path ever starts crashing.
    """

    async def dispatch(self, request: Request, call_next):
        from fastapi.responses import JSONResponse

        if "\x00" in request.url.path or any(
            "\x00" in k or "\x00" in v for k, v in request.query_params.items()
        ):
            return JSONResponse(
                status_code=400,
                content={"detail": "Invalid characters in request"},
            )
        return await call_next(request)


_exception_alert_cooldown: dict[str, float] = {}  # alert key -> last sent timestamp
_EXCEPTION_ALERT_INTERVAL = 300  # 5 minutes between identical alerts


class ExceptionAlertMiddleware(BaseHTTPMiddleware):
    """Catch unhandled exceptions, send Telegram alert, return 500."""

    async def dispatch(self, request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            import time

            from fastapi.responses import JSONResponse

            _logger = logging.getLogger(__name__)
            _logger.exception(
                "Unhandled exception on %s %s", request.method, request.url.path
            )

            # Throttle repeats — a single scanner otherwise sends dozens of
            # identical alerts. Key on the route template, not the raw path,
            # so fuzzed path params collapse into one alert.
            route = request.scope.get("route")
            route_path = getattr(route, "path", request.url.path)
            key = f"{type(exc).__name__} {request.method} {route_path}"
            now = time.monotonic()
            last_sent = _exception_alert_cooldown.get(
                key, -_EXCEPTION_ALERT_INTERVAL - 1
            )
            if now - last_sent > _EXCEPTION_ALERT_INTERVAL:
                _exception_alert_cooldown[key] = now
                await _send_health_alert(
                    f"💥 Unhandled exception\n"
                    f"{request.method} {request.url.path}\n"
                    f"{type(exc).__name__}: {exc}"
                )

            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error"},
            )


# Added first = innermost. Its 400 still travels back out through the
# security-header and CORS middlewares below.
app.add_middleware(RejectNullBytesMiddleware)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(SlidingSessionMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Must be last (runs first) to catch exceptions from all other middlewares
app.add_middleware(ExceptionAlertMiddleware)


# Core routers — imported after app creation to avoid circular imports
from app.routers import (  # noqa: E402
    actions,
    agent_api,
    agents,
    auth,
    budget_rules,
    categories,
    config,
    events,
    me,
    notifications,
    playground,
    policy,
    push,
    requests,
    telegram,
    x402,
)

app.include_router(config.router)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(agents.router)
app.include_router(policy.router)
app.include_router(
    actions.router
)  # before requests — /action must match before /{request_id}
app.include_router(requests.router)
app.include_router(agent_api.router)
app.include_router(events.router)
app.include_router(push.router)
app.include_router(budget_rules.router)
app.include_router(categories.router)
app.include_router(notifications.router)
app.include_router(telegram.router)
app.include_router(playground.router)
app.include_router(x402.router)

# Enterprise modules (optional — core works fully standalone without ee/)
# Disabled in self-hosted mode: admin panel, billing, stats are SaaS-only.
if not settings.self_hosted:
    try:
        from ee import register_enterprise

        register_enterprise(app)
    except ImportError:
        pass


@app.get("/health/live")
async def health_live():
    """Liveness probe — returns 200 if the process is running."""
    return {"status": "ok"}


# Health alert cooldown: avoid spamming Telegram on every 10s health check
_health_alert_cooldown: dict[str, float] = {}  # service -> last alert timestamp
_HEALTH_ALERT_INTERVAL = 300  # 5 minutes between alerts per service


async def _send_health_alert(message: str) -> None:
    """Thin wrapper so tests can patch a locally-defined function."""
    await _telegram.send_alert_notification(message)


async def _check_health_alerts(
    checks: dict[str, str],
    cooldown: dict[str, float] | None = None,
) -> None:
    """Send Telegram alerts for failed health checks (with cooldown)."""
    import time

    if cooldown is None:
        cooldown = _health_alert_cooldown
    now = time.monotonic()
    for service, status in checks.items():
        if status != "ok":
            last_sent = cooldown.get(service, -_HEALTH_ALERT_INTERVAL - 1)
            if now - last_sent > _HEALTH_ALERT_INTERVAL:
                cooldown[service] = now
                await _send_health_alert(f"🚨 Health check FAILED: {service}\n{status}")


@app.get("/health")
async def health():
    """Readiness probe — checks PostgreSQL and Redis connectivity."""
    from fastapi.responses import JSONResponse
    from sqlalchemy import text

    from app.database import async_session
    from app.redis import get_redis

    checks: dict[str, str] = {}

    try:
        async with async_session() as db:
            await db.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as exc:
        checks["postgres"] = f"error: {exc}"

    # Alert-only: Redis runs with noeviction, so at maxmemory writes fail and
    # purchase requests get 500. Warn before that; /health stays 200.
    warnings: dict[str, str] = {}
    try:
        redis = get_redis()
        await redis.ping()  # type: ignore[misc]
        checks["redis"] = "ok"
    except Exception as exc:
        checks["redis"] = f"error: {exc}"
    if checks["redis"] == "ok":
        try:
            mem = await redis.info("memory")  # type: ignore[misc]
            used, limit = int(mem["used_memory"]), int(mem["maxmemory"])
            if limit and used > 0.8 * limit:
                warnings["redis_memory"] = (
                    f"used {used >> 20} of {limit >> 20} MB, writes fail at the limit"
                )
        except Exception:
            logger.warning("Redis INFO memory unavailable", exc_info=True)

    await _check_health_alerts({**checks, **warnings})

    all_ok = all(v == "ok" for v in checks.values())
    return JSONResponse(
        content={"status": "ok" if all_ok else "degraded", "checks": checks},
        status_code=200 if all_ok else 503,
    )
