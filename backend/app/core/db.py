"""PostgreSQL 16 Async Engine Pool & Per-Transaction RLS Context (mgym_app NOBYPASSRLS)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


class DatabaseManager:
    """Manages separate least-privilege runtime pool (mgym_app) and admin pool (mgym_admin)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._app_engine: AsyncEngine | None = None
        self._admin_engine: AsyncEngine | None = None
        self._app_session_factory: async_sessionmaker[AsyncSession] | None = None
        self._admin_session_factory: async_sessionmaker[AsyncSession] | None = None

    def _ensure_app_engine(self) -> async_sessionmaker[AsyncSession]:
        if self._app_session_factory is None:
            self._app_engine = create_async_engine(
                self._settings.async_database_url,
                pool_size=10,
                max_overflow=10,
                pool_pre_ping=True,
                pool_recycle=1800,
            )
            self._app_session_factory = async_sessionmaker(
                self._app_engine, expire_on_commit=False, autoflush=False
            )
        return self._app_session_factory

    def _ensure_admin_engine(self) -> async_sessionmaker[AsyncSession]:
        if self._admin_session_factory is None:
            self._admin_engine = create_async_engine(
                self._settings.async_database_admin_url,
                pool_size=2,
                max_overflow=2,
                pool_pre_ping=True,
            )
            self._admin_session_factory = async_sessionmaker(
                self._admin_engine, expire_on_commit=False, autoflush=False
            )
        return self._admin_session_factory

    @asynccontextmanager
    async def tenant_session(
        self,
        tenant_id: UUID | str | None,
        role: str = "",
    ) -> AsyncIterator[AsyncSession]:
        """Open a DB transaction on mgym_app and apply transaction-local RLS GUCs."""
        factory = self._ensure_app_engine()
        async with factory() as session:
            async with session.begin():
                tid_str = str(tenant_id) if tenant_id is not None else ""
                await session.execute(
                    text("SELECT set_config('app.tenant_id', :tid, true)"),
                    {"tid": tid_str},
                )
                await session.execute(
                    text("SELECT set_config('app.role', :role, true)"),
                    {"role": role},
                )
                yield session

    @asynccontextmanager
    async def platform_session(self, tenant_id: UUID | str | None = None) -> AsyncIterator[AsyncSession]:
        """Open a DB transaction on mgym_app with platform_admin GUC (for worker queue claims / auth / admin ops)."""
        async with self.tenant_session(tenant_id=tenant_id, role="platform_admin") as session:
            yield session

    @asynccontextmanager
    async def admin_session(self) -> AsyncIterator[AsyncSession]:
        """Open a DB transaction on DATABASE_ADMIN_URL (schema DDL / seed ONLY)."""
        factory = self._ensure_admin_engine()
        async with factory() as session:
            async with session.begin():
                yield session

    async def ping(self) -> bool:
        try:
            async with self.tenant_session(tenant_id=None, role="") as session:
                res = await session.execute(text("SELECT 1"))
                return res.scalar() == 1
        except Exception:
            return False

    async def close(self) -> None:
        if self._app_engine is not None:
            await self._app_engine.dispose()
            self._app_engine = None
            self._app_session_factory = None
        if self._admin_engine is not None:
            await self._admin_engine.dispose()
            self._admin_engine = None
            self._admin_session_factory = None


db_manager = DatabaseManager()
