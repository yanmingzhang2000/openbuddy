"""执行租约与 CAS 辅助函数。

提供租约获取、续约、释放和校验 helper，确保并发安全的状态迁移。

设计原则：
1. 所有终态写回必须校验 attempt_id、lease_owner 和当前状态
2. 旧 Worker 不得覆盖新 attempt 或 cancelled 状态
3. 任务只能通过 CAS 从 queued 进入 running
4. 过期 running 必须先进入 recovering，确认旧沙箱清理后才能重新排队
"""

from __future__ import annotations

import datetime as dt
import uuid

import structlog
from sqlalchemy import and_, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Task

logger = structlog.get_logger(__name__)


async def acquire_intent_lease(
    db: AsyncSession,
    task_id: uuid.UUID,
    expected_version: int,
    lease_ttl_seconds: int = 120,
) -> tuple[bool, uuid.UUID | None]:
    """获取意图评审租约。

    在短事务中 CAS 获取评审租约，写入 intent_attempt_id、intent_lease_owner、
    intent_lease_expires_at、intent_heartbeat_at，校验状态和 intent_version。

    返回：(success, attempt_id)
    """
    attempt_id = uuid.uuid4()
    now = dt.datetime.now(dt.UTC)
    expires_at = now + dt.timedelta(seconds=lease_ttl_seconds)

    # CAS 更新：只有任务在 clarifying 状态、版本匹配且没有有效租约时才能获取租约
    result = await db.execute(
        text("""
        UPDATE tasks
        SET intent_attempt_id = :attempt_id,
            intent_lease_owner = 'intent_reviewer',
            intent_lease_expires_at = :expires_at,
            intent_heartbeat_at = :now
        WHERE id = :task_id
          AND status = 'clarifying'
          AND intent_version = :expected_version
          AND (intent_lease_expires_at IS NULL OR intent_lease_expires_at < :now)
        RETURNING id
        """),
        {
            "attempt_id": attempt_id,
            "expires_at": expires_at,
            "now": now,
            "task_id": task_id,
            "expected_version": expected_version,
        },
    )
    
    row = result.fetchone()
    if row:
        await db.commit()
        logger.info("intent_lease_acquired", task_id=task_id, attempt_id=attempt_id)
        return True, attempt_id
    else:
        await db.rollback()
        logger.info("intent_lease_acquire_failed", task_id=task_id, expected_version=expected_version)
        return False, None


async def heartbeat_intent_lease(
    db: AsyncSession,
    task_id: uuid.UUID,
    attempt_id: uuid.UUID,
    lease_ttl_seconds: int = 120,
) -> bool:
    """续约意图评审租约。

    使用 CAS 验证当前仍持有租约，然后更新 heartbeat 和过期时间。
    """
    now = dt.datetime.now(dt.UTC)
    expires_at = now + dt.timedelta(seconds=lease_ttl_seconds)

    result = await db.execute(
        text("""
        UPDATE tasks
        SET intent_heartbeat_at = :now,
            intent_lease_expires_at = :expires_at
        WHERE id = :task_id
          AND intent_attempt_id = :attempt_id
          AND intent_lease_owner = 'intent_reviewer'
          AND intent_lease_expires_at > :now
        RETURNING id
        """),
        {
            "now": now,
            "expires_at": expires_at,
            "task_id": task_id,
            "attempt_id": attempt_id,
        },
    )
    
    row = result.fetchone()
    if row:
        await db.commit()
        return True
    else:
        await db.rollback()
        logger.warning("intent_lease_heartbeat_failed", task_id=task_id, attempt_id=attempt_id)
        return False


async def acquire_execution_lease(
    db: AsyncSession,
    task_id: uuid.UUID,
    worker_id: str,
    lease_ttl_seconds: int = 90,
) -> tuple[bool, uuid.UUID | None]:
    """获取执行租约。

    通过 CAS 将 queued 任务获取为当前 execution_attempt_id 的 running，
    同时写入 lease owner/expiry/heartbeat。

    返回：(success, attempt_id)
    """
    attempt_id = uuid.uuid4()
    now = dt.datetime.now(dt.UTC)
    expires_at = now + dt.timedelta(seconds=lease_ttl_seconds)

    result = await db.execute(
        text("""
        UPDATE tasks
        SET status = 'running',
            execution_attempt_id = :attempt_id,
            execution_lease_owner = :worker_id,
            execution_lease_expires_at = :expires_at,
            heartbeat_at = :now,
            started_at = :now
        WHERE id = :task_id
          AND status = 'queued'
        RETURNING id
        """),
        {
            "attempt_id": attempt_id,
            "worker_id": worker_id,
            "expires_at": expires_at,
            "now": now,
            "task_id": task_id,
        },
    )
    
    row = result.fetchone()
    if row:
        await db.commit()
        logger.info("execution_lease_acquired", task_id=task_id, attempt_id=attempt_id, worker_id=worker_id)
        return True, attempt_id
    else:
        await db.rollback()
        logger.info("execution_lease_acquire_failed", task_id=task_id, worker_id=worker_id)
        return False, None


async def heartbeat_execution_lease(
    db: AsyncSession,
    task_id: uuid.UUID,
    attempt_id: uuid.UUID,
    worker_id: str,
    lease_ttl_seconds: int = 90,
) -> bool:
    """续约执行租约。

    使用 CAS 验证当前仍持有租约，然后更新 heartbeat 和过期时间。
    """
    now = dt.datetime.now(dt.UTC)
    expires_at = now + dt.timedelta(seconds=lease_ttl_seconds)

    result = await db.execute(
        text("""
        UPDATE tasks
        SET heartbeat_at = :now,
            execution_lease_expires_at = :expires_at
        WHERE id = :task_id
          AND execution_attempt_id = :attempt_id
          AND execution_lease_owner = :worker_id
          AND execution_lease_expires_at > :now
          AND status = 'running'
        RETURNING id
        """),
        {
            "now": now,
            "expires_at": expires_at,
            "task_id": task_id,
            "attempt_id": attempt_id,
            "worker_id": worker_id,
        },
    )
    
    row = result.fetchone()
    if row:
        await db.commit()
        return True
    else:
        await db.rollback()
        logger.warning("execution_lease_heartbeat_failed", 
                      task_id=task_id, attempt_id=attempt_id, worker_id=worker_id)
        return False


async def writeback_final_status(
    db: AsyncSession,
    task_id: uuid.UUID,
    attempt_id: uuid.UUID,
    worker_id: str,
    new_status: str,
    **updates,
) -> bool:
    """终态写回 CAS。

    所有终态写回必须校验 attempt_id、lease_owner 和当前状态。
    防止旧 Worker 覆盖新 attempt 或 cancelled 状态。

    返回：是否成功
    """
    allowed_transitions = {
        "running": ["completed", "failed", "timeout", "budget_exceeded", 
                   "max_steps_exceeded", "cancelled", "awaiting_approval"],
    }
    
    # 构建更新语句
    update_fields = ["status = :new_status"]
    params = {
        "task_id": task_id,
        "attempt_id": attempt_id,
        "worker_id": worker_id,
        "new_status": new_status,
        "now": dt.datetime.now(dt.UTC),
    }
    
    # 添加额外更新字段
    for key, value in updates.items():
        if key == "error_message":
            update_fields.append("error_message = :error_message")
            params["error_message"] = value
        elif key == "finished_at" and new_status in ["completed", "failed", "timeout", 
                                                   "budget_exceeded", "max_steps_exceeded", "cancelled"]:
            update_fields.append("finished_at = :finished_at")
            params["finished_at"] = value or params["now"]
        elif key in ["steps_used", "tokens_used", "cost_used_usd"]:
            update_fields.append(f"{key} = :{key}")
            params[key] = value
    
    where_clause = """
        WHERE id = :task_id
          AND execution_attempt_id = :attempt_id
          AND execution_lease_owner = :worker_id
          AND status = 'running'
    """
    
    # 如果目标状态是 cancelled，需要允许从其他状态转换
    if new_status == "cancelled":
        where_clause = """
            WHERE id = :task_id
              AND execution_attempt_id = :attempt_id
              AND execution_lease_owner = :worker_id
              AND status != 'cancelled'
              AND status NOT IN ('completed', 'failed', 'timeout', 'budget_exceeded', 'max_steps_exceeded')
        """
    
    query = text(f"""
        UPDATE tasks
        SET {', '.join(update_fields)}
        {where_clause}
        RETURNING id
    """)
    
    result = await db.execute(query, params)
    row = result.fetchone()
    
    if row:
        await db.commit()
        logger.info("final_status_written", task_id=task_id, attempt_id=attempt_id, 
                   new_status=new_status)
        return True
    else:
        await db.rollback()
        logger.warning("final_status_writeback_failed", task_id=task_id, 
                      attempt_id=attempt_id, new_status=new_status)
        return False


async def recover_expired_running(
    db: AsyncSession,
    worker_id: str,
    batch_size: int = 10,
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """恢复过期 running 任务。

    将过期 running 任务 CAS 改为 recovering，保留旧 execution_attempt_id，
    并返回 (task_id, old_attempt_id) 列表用于后续清理。
    """
    now = dt.datetime.now(dt.UTC)
    
    # 先查询已过期的任务
    result = await db.execute(
        text("""
        SELECT id, execution_attempt_id
        FROM tasks
        WHERE status = 'running'
          AND execution_lease_expires_at <= :now
        LIMIT :batch_size
        FOR UPDATE SKIP LOCKED
        """),
        {"now": now, "batch_size": batch_size},
    )
    
    expired_tasks = result.fetchall()
    
    recovered = []
    for task_id, old_attempt_id in expired_tasks:
        # CAS 更新为 recovering，保留旧 attempt_id
        update_result = await db.execute(
            text("""
            UPDATE tasks
            SET status = 'recovering',
                recovery_started_at = :now
            WHERE id = :task_id
              AND status = 'running'
              AND execution_attempt_id = :old_attempt_id
            RETURNING id
            """),
            {"now": now, "task_id": task_id, "old_attempt_id": old_attempt_id},
        )
        
        if update_result.fetchone():
            recovered.append((task_id, old_attempt_id))
            logger.info("task_recovering_started", task_id=task_id, 
                       old_attempt_id=old_attempt_id, worker_id=worker_id)
    
    await db.commit()
    return recovered


async def recover_expired_intent_reviews(
    db: AsyncSession,
    batch_size: int = 10,
) -> list[tuple[uuid.UUID, int]]:
    """恢复过期意图评审租约。

    为任务创建新的 clarify_task Outbox 记录，丢弃旧 attempt 的结果。
    """
    now = dt.datetime.now(dt.UTC)
    
    result = await db.execute(
        text("""
        SELECT id, intent_version
        FROM tasks
        WHERE status = 'clarifying'
          AND intent_lease_expires_at <= :now
        LIMIT :batch_size
        FOR UPDATE SKIP LOCKED
        """),
        {"now": now, "batch_size": batch_size},
    )
    
    expired_reviews = result.fetchall()
    
    # 这里只返回需要重新评审的任务列表
    # 实际的 Outbox 记录会在调用者处创建
    return expired_reviews