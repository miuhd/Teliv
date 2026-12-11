import base64
import os
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Provide deterministic test-only cryptographic keys before importing app settings.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TELIV_MASTER_KEY_B64", base64.b64encode(b"0123456789abcdef0123456789abcdef").decode())
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-key-at-least-32-bytes")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.db.base import Base  # noqa: E402
from app.db.seed import seed_defaults  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest_asyncio.fixture
async def db_session(tmp_path) -> AsyncGenerator[AsyncSession, None]:
    db_file = tmp_path / "teliv_test.db"
    test_url = os.environ.get("TELIV_TEST_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    engine = create_async_engine(test_url, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with session_factory() as session:
        await seed_defaults(session)
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    app = create_app(run_seed_on_startup=False)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
