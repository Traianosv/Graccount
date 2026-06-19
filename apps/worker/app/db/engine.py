"""
Async SQLAlchemy engine and session factory.
Connects to the same PostgreSQL database defined by Prisma.
"""

import os
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from dotenv import load_dotenv

load_dotenv(override=True)

# Convert the Prisma-style DATABASE_URL to asyncpg format
# Prisma:  postgresql://user:pass@host:port/db
# asyncpg: postgresql+asyncpg://user:pass@host:port/db
_raw_url = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/graccount",
)
DATABASE_URL = _raw_url.replace("postgresql://", "postgresql+asyncpg://", 1)

# Strip Prisma query params like ?schema=public that asyncpg doesn't understand
if "?" in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.split("?")[0]

engine = create_async_engine(
    DATABASE_URL,
    echo=os.environ.get("SQL_ECHO", "false").lower() == "true",
    pool_size=5,
    max_overflow=10,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session() -> AsyncSession:
    """Dependency for FastAPI route injection."""
    async with AsyncSessionLocal() as session:
        yield session
