# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import analytics, auth, connections, projects, roles, runs, schedules, suites, test_cases, users
from app.core.config import settings
from app.core.security import SecretScrubbingFilter
from app.db.base import Base
from app.db.seed import seed_defaults
from app.db.session import AsyncSessionLocal, engine


def _configure_logging() -> None:
    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        handler.addFilter(SecretScrubbingFilter())


def create_app(run_seed_on_startup: bool = True) -> FastAPI:
    """Create and configure the FastAPI application."""
    _configure_logging()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if run_seed_on_startup:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with AsyncSessionLocal() as session:
                await seed_defaults(session)
        yield

    application = FastAPI(
        title="Teliv Control Plane API",
        version="0.1.0",
        description="Enterprise ETL, Big Data Reconciliation & Data Quality Platform",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(auth.router)
    application.include_router(projects.router)
    application.include_router(connections.router)
    application.include_router(users.router)
    application.include_router(roles.router)
    application.include_router(analytics.router)
    application.include_router(test_cases.router)
    application.include_router(runs.router)
    application.include_router(suites.router)
    application.include_router(schedules.router)

    @application.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "teliv-backend"}

    return application


app = create_app()
