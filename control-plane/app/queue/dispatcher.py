"""Outbox Dispatcher。

使用 FOR UPDATE SKIP LOCKED 或等价的并发安全领取方式投递 Outbox 记录到 Redis/ARQ。

设计原则：
1. 业务角色只允许追加 Outbox
2. Dispatcher 使用独立角色，只允许读取和更新投递元数据
3. Dispatcher 不得修改 payload、job key、任务路由字段
4. 实现最小权限 SQL，不使用 system_session() 读写业务数据
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid

import structlog
from arq import create_pool
from arq.connections import ArqRedis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.queue.outbox import mark_job_failed, mark_job_published

logger = structlog.get_logger(__name__)


class OutboxDispatcher:
    """Outbox 调度器。"""
    
    def __init__(
        self,
        poll_interval_seconds: int = 2,
        batch_size: int = 10,
        max_attempts: int = 10,
    ):
        self.poll_interval_seconds = poll_interval_seconds
        self.batch_size = batch_size
        self.max_attempts = max_attempts
        self._running = False
        self._redis_pool: ArqRedis | None = None
        self._engine = create_async_engine(get_settings().dispatcher_database_url)
    
    async def start(self) -> None:
        """启动调度器。"""
        self._running = True
        from arq.connections import RedisSettings
        
        self._redis_pool = await create_pool(
            RedisSettings.from_dsn(get_settings().redis_url)
        )
        
        logger.info("outbox_dispatcher_started", 
                   poll_interval=self.poll_interval_seconds,
                   batch_size=self.batch_size)
        
        while self._running:
            try:
                await self._dispatch_batch()
            except Exception as e:
                logger.exception("outbox_dispatch_error", error=str(e))
            
            await asyncio.sleep(self.poll_interval_seconds)
    
    async def stop(self) -> None:
        """停止调度器。"""
        self._running = False
        if self._redis_pool:
            await self._redis_pool.close()
        logger.info("outbox_dispatcher_stopped")
    
    async def _dispatch_batch(self) -> None:
        """处理一批 Outbox 记录。"""
        async with AsyncSession(self._engine) as session:
            # 获取待处理的作业
            jobs = await self._fetch_pending_jobs(session)
            
            for job in jobs:
                try:
                    success = await self._dispatch_job(session, job)
                    if not success:
                        await self._handle_dispatch_failure(session, job, "dispatch_failed")
                except Exception as e:
                    logger.exception("outbox_job_dispatch_exception", job_id=job["id"])
                    await self._handle_dispatch_failure(session, job, str(e))
            
            await session.commit()
    
    async def _fetch_pending_jobs(self, session: AsyncSession) -> list[dict]:
        """获取待处理的 Outbox 作业。"""
        now = dt.datetime.now(dt.UTC)
        
        result = await session.execute(
            text("""
            SELECT id, tenant_id, job_type, payload, job_key, task_id
            FROM outbox_jobs
            WHERE published_at IS NULL
              AND dead_lettered_at IS NULL
              AND available_at <= :now
            ORDER BY available_at, created_at
            LIMIT :batch_size
            FOR UPDATE SKIP LOCKED
            """),
            {"now": now, "batch_size": self.batch_size},
        )
        
        return [
            {
                "id": row[0],
                "tenant_id": row[1],
                "job_type": row[2],
                "payload": row[3],  # 注意：这里是字符串
                "job_key": row[4],
                "task_id": row[5],
            }
            for row in result.fetchall()
        ]
    
    async def _dispatch_job(self, session: AsyncSession, job: dict) -> bool:
        """投递单个作业到 Redis/ARQ。"""
        try:
            # 解析 payload（存储为JSON字符串）
            import json
            try:
                payload = json.loads(job["payload"])
            except (json.JSONDecodeError, TypeError):
                logger.error("outbox_payload_invalid_json", job_id=job["id"])
                return False
            
            # 投递到 ARQ
            if self._redis_pool:
                if job["job_type"] == "clarify_task":
                    await self._redis_pool.enqueue_job(
                        "clarify_task",
                        payload.get("task_id"),
                        payload.get("tenant_id"),
                        payload.get("expected_version"),
                        str(job["id"]),
                        payload.get("intent_edit_id"),
                        _job_id=f"clarify:{job['id']}",
                    )
                elif job["job_type"] == "run_task":
                    await self._redis_pool.enqueue_job(
                        "run_task",
                        payload.get("task_id"),
                        payload.get("tenant_id"),
                        str(job["id"]),
                        _job_id=f"run:{job['id']}",
                    )
                elif job["job_type"] == "terminate_sandbox":
                    await self._redis_pool.enqueue_job(
                        "terminate_sandbox",
                        payload.get("task_id"),
                        payload.get("tenant_id"),
                        payload.get("attempt_id"),
                        payload.get("sandbox_container_ids"),
                        str(job["id"]),
                        _job_id=f"terminate:{job['id']}",
                    )
                else:
                    logger.error("unknown_job_type", job_type=job["job_type"])
                    return False
                
                # 标记为已发布
                success = await mark_job_published(session, job["id"], job["tenant_id"])
                if success:
                    logger.info("outbox_job_published", 
                              job_id=job["id"], job_type=job["job_type"])
                    return True
                
            return False
            
        except Exception as e:
            logger.exception("outbox_job_dispatch_error", job_id=job["id"])
            raise
    
    async def _handle_dispatch_failure(
        self,
        session: AsyncSession,
        job: dict,
        error: str,
    ) -> None:
        """处理投递失败。"""
        success, is_dead_letter = await mark_job_failed(
            session, job["id"], job["tenant_id"], error, self.max_attempts
        )
        
        if not success:
            logger.error("outbox_job_failure_mark_failed", job_id=job["id"])
        
        if is_dead_letter:
            # 发送告警
            logger.critical("outbox_job_dead_letter", 
                          job_id=job["id"], job_type=job["job_type"], error=error)
    
    async def cleanup_dead_letters(
        self,
        older_than_hours: int = 24,
        batch_size: int = 100,
    ) -> int:
        """清理旧的死信记录。"""
        cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(hours=older_than_hours)
        
        async with AsyncSession(self._engine) as session:
            result = await session.execute(
                text("""
                SELECT COUNT(*) as count
                FROM outbox_jobs
                WHERE dead_lettered_at <= :cutoff
                """),
                {"cutoff": cutoff},
            )
            
            count = result.scalar() or 0
            
            if count > 0:
                # 这里可以选择归档或删除死信记录
                # 对于 MVP，我们只记录日志
                logger.info("dead_letters_found", count=count, cutoff=cutoff)
            
            await session.commit()
            return count