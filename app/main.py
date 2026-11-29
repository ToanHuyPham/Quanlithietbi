from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import get_db
from app.core.exceptions import register_exception_handlers
from app.core.middleware import RequestIDMiddleware
from app.core.responses import ok
from app.jobs.scheduler import start_scheduler, stop_scheduler
from app.modules.assignments.router import router as assignments_router
from app.modules.auth.router import router as auth_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.devices.router import router as devices_router
from app.modules.logs.router import router as logs_router
from app.modules.notifications.router import router as notifications_router
from app.modules.requests.router import router as requests_router
from app.modules.users.router import router as users_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        description="Internal IT Asset Management Backend API (FastAPI + SQLite WAL + SQLAlchemy 2.x)",
        lifespan=lifespan,
    )

    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    register_exception_handlers(app)

    @app.get("/health", tags=["System"])
    def health_check(db: Session = Depends(get_db)):
        db.execute(text("SELECT 1"))
        return ok({"status": "healthy", "database": "ok"})

    prefix = settings.API_V1_PREFIX
    app.include_router(auth_router, prefix=prefix)
    app.include_router(users_router, prefix=prefix)
    app.include_router(devices_router, prefix=prefix)
    app.include_router(assignments_router, prefix=prefix)
    app.include_router(requests_router, prefix=prefix)
    app.include_router(notifications_router, prefix=prefix)
    app.include_router(logs_router, prefix=prefix)
    app.include_router(dashboard_router, prefix=prefix)

    return app


app = create_app()
