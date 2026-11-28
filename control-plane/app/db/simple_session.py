"""简化数据库会话管理，支持SQLite和PostgreSQL。"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.simple_config import get_simple_settings

settings = get_simple_settings()

# 创建异步引擎
engine = create_async_engine(
    settings.database_url,
    echo=settings.log_level == "DEBUG",
    # SQLite特定配置
    connect_args={"check_same_thread": False} if settings.is_sqlite else {},
    pool_size=10 if not settings.is_sqlite else 1,  # SQLite并发限制
    max_overflow=20 if not settings.is_sqlite else 0,
)

# 创建会话工厂
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """获取数据库会话（简化版本，无多租户隔离）。"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    """初始化数据库，创建表结构。"""
    from app.db.models import Base
    
    if settings.is_sqlite:
        # SQLite需要特殊处理
        import os
        os.makedirs(os.path.dirname(settings.sqlite_path), exist_ok=True)
    
    async with engine.begin() as conn:
        # 创建所有表
        await conn.run_sync(Base.metadata.create_all)
    
    print(f"Database initialized: {settings.database_url}")


async def close_db() -> None:
    """关闭数据库连接。"""
    await engine.dispose()