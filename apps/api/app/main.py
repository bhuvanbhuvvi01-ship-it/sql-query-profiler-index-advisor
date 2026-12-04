import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import AppError
from app.core.ratelimit import get_redis, rate_limit
from app.routers import analyses, auth, connections, slowlogs, stats, users

logger = logging.getLogger("querylens")


def _error(status: int, code: str, message: str, details: Any = None, headers: dict[str, str] | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return JSONResponse(status_code=status, content=body, headers=headers)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="QueryLens API",
        version="1.0.0",
        description="PostgreSQL query profiler, slow-log analyzer and what-if index advisor.",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["authorization", "content-type"],
    )

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {"retry-after": str(exc.details["retryAfter"])} if exc.status_code == 429 and isinstance(exc.details, dict) else None
        return _error(exc.status_code, exc.code, exc.message, exc.details, headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "path": ".".join(str(p) for p in e["loc"] if p not in ("body", "query", "path")),
                "message": e["msg"].removeprefix("Value error, "),
            }
            for e in exc.errors()
        ]
        return _error(400, "VALIDATION_ERROR", "Request validation failed", details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR", str(exc.detail))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", exc_info=exc)
        return _error(500, "INTERNAL_ERROR", "Internal server error")

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        with get_engine().connect() as c:
            c.execute(text("select 1"))
        get_redis().ping()
        return {"status": "ok"}

    from fastapi import Depends

    limited = [Depends(rate_limit("api", lambda: get_settings().rate_limit_per_minute))]
    for r in (auth.router, users.router, connections.router, analyses.router, slowlogs.router, stats.router):
        app.include_router(r, prefix="/api", dependencies=limited)
    return app


app = create_app()
