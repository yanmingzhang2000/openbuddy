"""Transactional Outbox 仓储。

提供同事务写入 Outbox 的 Repository，支持 job key 幂等、重试、指数退避、最大尝试次数。

业务代码不得在数据库事务提交前直接调用 enqueue_task()，必须通过此模块写入 Outbox。
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

import structlog
from sqlalchemy import and_, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Base
from sqlalchemy import UUID, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

logger = structlog.get_logger(__name__)


class OutboxJob(Base):
    """Transactional Outbox 表。"""
    __tablename__ = "outbox_jobs"
    
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"))
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)  # clarify_task|run_task|terminate_sandbox
    payload: Mapped[str] = mapped_column(Text, nullable=False)  # 存储为 JSON 字符串
    job_key: Mapped[str] = mapped_column(String(255), nullable=False)
    available_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=lambda: dt.datetime.now(dt.UTC))
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dead_lettered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=lambda: dt.datetime.now(dt.UTC))


async def create_outbox_job(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    job_type: str,
    payload: dict,
    job_key: str,
    task_id: uuid.UUID | None = None,
    available_at: dt.datetime | None = None,
) -> OutboxJob:
    """创建 Outbox 记录。

    必须在业务事务中调用，确保业务状态和 Outbox 记录同事务提交。
    
    Args:
        db: 数据库会话
        tenant_id: 租户 ID
        job_type: 作业类型
        payload: 作业负载
        job_key: 幂等键
        task_id: 关联的任务 ID（可选）
        available_at: 可用时间（默认为当前时间）
        
    Returns:
        创建的 OutboxJob 对象
    """
    if available_at is None:
        available_at = dt.datetime.now(dt.UTC)
    
    # 使用 upsert 确保 job_key 唯一
    stmt = insert(OutboxJob).values(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        task_id=task_id,
        job_type=job_type,
        payload=json.dumps(payload),  # 存储为 JSON 字符串
        job_key=job_key,
        available_at=available_at,
        created_at=dt.datetime.now(dt.UTC),
    ).on_conflict_do_nothing(index_elements=["tenant_id", "job_key"])
    
    await db.execute(stmt)
    
    # 获取创建的记录
    result = await db.execute(
        text("""
        SELECT * FROM outbox_jobs 
        WHERE tenant_id = :tenant_id AND job_key = :job_key
        """),
        {"tenant_id": tenant_id, "job_key": job_key}
    )
    
    return result.fetchone()


async def create_clarify_task_job(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    task_id: uuid.UUID,
    expected_version: int,
    intent_edit_id: uuid.UUID | None = None,
) -> OutboxJob:
    """创建 clarify_task Outbox 记录。"""
    job_key = f"clarify:{task_id}:v{expected_version}"
    payload = {
        "task_id": str(task_id),
        "tenant_id": str(tenant_id),
        "expected_version": expected_version,
        "intent_edit_id": str(intent_edit_id) if intent_edit_id else None,
    }
    
    return await create_outbox_job(
        db=db,
        tenant_id=tenant_id,
        job_type="clarify_task",
        payload=payload,
        job_key=job_key,
        task_id=task_id,
    )


async def create_run_task_job(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    task_id: uuid.UUID,
) -> OutboxJob:
    """创建 run_task Outbox 记录。"""
    job_key = f"run:{task_id}"
    payload = {
        "task_id": str(task_id),
        "tenant_id": str(tenant_id),
    }
    
    return await create_outbox_job(
        db=db,
        tenant_id=tenant_id,
        job_type="run_task",
        payload=payload,
        job_key=job_key,
        task_id=task_id,
    )


async def create_terminate_sandbox_job(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    task_id: uuid.UUID,
    attempt_id: uuid.UUID,
    sandbox_container_ids: list[str],
) -> OutboxJob:
    """创建 terminate_sandbox Outbox 记录。"""
    job_key = f"terminate:{task_id}:{attempt_id}"
    payload = {
        "task_id": str(task_id),
        "tenant_id": str(tenant_id),
        "attempt_id": str(attempt_id),
        "sandbox_container_ids": sandbox_container_ids,
    }
    
    return await create_outbox_job(
        db=db,
        tenant_id=tenant_id,
        job_type="terminate_sandbox",
        payload=payload,
        job_key=job_key,
        task_id=task_id,
    )


async def mark_job_published(
    db: AsyncSession,
    job_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> bool:
    """标记作业为已发布。"""
    now = dt.datetime.now(dt.UTC)
    
    result = await db.execute(
        text("""
        UPDATE outbox_jobs
        SET published_at = :now
        WHERE id = :job_id
          AND tenant_id = :tenant_id
          AND published_at IS NULL
          AND dead_lettered_at IS NULL
        RETURNING id
        """),
        {"now": now, "job_id": job_id, "tenant_id": tenant_id},
    )
    
    row = result.fetchone()
    if row:
        await db.commit()
        return True
    else:
        await db.rollback()
        return False


async def mark_job_failed(
    db: AsyncSession,
    job_id: uuid.UUID,
    tenant_id: uuid.UUID,
    error: str,
    max_attempts: int = 10,
) -> tuple[bool, bool]:
    """标记作业失败并重试。

    返回：(success, is_dead_letter)
    """
    now = dt.datetime.now(dt.UTC)
    
    # 先获取当前尝试次数
    result = await db.execute(
        text("""
        SELECT attempt_count 
        FROM outbox_jobs 
        WHERE id = :job_id AND tenant_id = :tenant_id
        """),
        {"job_id": job_id, "tenant_id": tenant_id},
    )
    
    row = result.fetchone()
    if not row:
        return False, False
    
    attempt_count = row.attempt_count + 1
    
    if attempt_count >= max_attempts:
        # 达到最大尝试次数，进入死信
        result = await db.execute(
            text("""
            UPDATE outbox_jobs
            SET dead_lettered_at = :now,
                attempt_count = :attempt_count,
                last_error = :error
            WHERE id = :job_id
              AND tenant_id = :tenant_id
              AND published_at IS NULL
              AND dead_lettered_at IS NULL
            RETURNING id
            """),
            {"now": now, "attempt_count": attempt_count, "error": error,
             "job_id": job_id, "tenant_id": tenant_id},
        )
        
        if result.fetchone():
            await db.commit()
            logger.error("outbox_job_dead_lettered", job_id=job_id, error=error)
            return True, True
    
    # 指数退避：2^(attempt_count-1) 分钟
    delay_minutes = 2 ** (attempt_count - 1)
    next_available = now + dt.timedelta(minutes=delay_minutes)
    
    result = await db.execute(
        text("""
        UPDATE outbox_jobs
        SET available_at = :next_available,
            attempt_count = :attempt_count,
            last_error = :error
        WHERE id = :job_id
          AND tenant_id = :tenant_id
          AND published_at IS NULL
          AND dead_lettered_at IS NULL
          AND dead_lettered_at IS NULL
        RETURNING id
        """),
        {"next_available": next_available, "attempt_count": attempt_count,
         "error": error, "job_id": job_id, "tenant_id": tenant_id},
    )
    
    if result.fetchone():
        await db.commit()
        logger.warning("outbox_job_retry_scheduled", job_id=job_id, 
                      attempt_count=attempt_count, next_available=next_available)
        return True, False
    
    await db.rollback()
    return False, False