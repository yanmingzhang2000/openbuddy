"""arq worker:消费任务队列,驱动 LangGraph 编排图执行。

更新版本，支持 Intent Gate 和租约管理。

启动方式:`arq app.queue.worker_updated.WorkerSettings`
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid

import structlog
from arq import cron
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.models import AuditLog, Task
from app.db.session import tenant_scoped_session
from app.execution.lease import (
    acquire_execution_lease,
    heartbeat_execution_lease,
    recover_expired_intent_reviews,
    recover_expired_running,
    writeback_final_status,
)
from app.orchestrator.checkpointer import get_checkpointer
from app.orchestrator.graph import build_orchestrator_graph
from app.queue.outbox import create_clarify_task_job
from app.sandbox.docker_provider import DockerSandboxProvider

logger = structlog.get_logger(__name__)


async def clarify_task(
    ctx: dict,
    task_id: str,
    tenant_id: str,
    expected_version: int,
    outbox_job_id: str,
    intent_edit_id: str | None = None,
) -> None:
    """arq job:执行意图评审。

    三阶段评审：
    1. 短事务获取评审租约
    2. 事务外调用 LLM
    3. 短事务 CAS 落库
    """
    worker_id = ctx.get("job_id", "unknown")
    
    try:
        # TODO: 实现完整的 Intent Reviewer
        # 第一阶段先实现租约和框架
        logger.info("clarify_task_started", 
                   task_id=task_id, expected_version=expected_version,
                   worker_id=worker_id)
        
        # 这里只是占位实现
        # 实际实现需要：
        # 1. 获取评审租约
        # 2. 收集 Context Snapshot
        # 3. 调用 LLM
        # 4. 解析和验证输出
        # 5. CAS 写入 Review
        
    except Exception as exc:
        logger.exception("clarify_task_failed", task_id=task_id, error=str(exc))
        
        # 创建重试的 Outbox 记录
        async with tenant_scoped_session(tenant_id) as db:
            await create_clarify_task_job(
                db=db,
                tenant_id=uuid.UUID(tenant_id),
                task_id=uuid.UUID(task_id),
                expected_version=expected_version,
                intent_edit_id=uuid.UUID(intent_edit_id) if intent_edit_id else None,
            )
        raise


async def run_task(ctx: dict, task_id: str, tenant_id: str, outbox_job_id: str) -> None:
    """arq job:执行一个已确认的任务。

    更新版本，支持执行租约和 CAS。
    """
    worker_id = ctx.get("job_id", "unknown")
    sandbox_provider = DockerSandboxProvider()
    
    async with tenant_scoped_session(tenant_id) as db:
        # 1. 获取执行租约
        success, attempt_id = await acquire_execution_lease(
            db=db,
            task_id=uuid.UUID(task_id),
            worker_id=worker_id,
            lease_ttl_seconds=get_settings().execution_lease_ttl_seconds,
        )
        
        if not success:
            logger.info("run_task_lease_failed", task_id=task_id, worker_id=worker_id)
            return
        
        task = await db.get(Task, uuid.UUID(task_id))
        if task is None:
            logger.error("task_not_found", task_id=task_id)
            return
        
        # 2. 校验确认的 Review
        if not task.confirmed_intent_review_id:
            logger.error("task_no_confirmed_review", task_id=task_id)
            await writeback_final_status(
                db=db,
                task_id=uuid.UUID(task_id),
                attempt_id=attempt_id,
                worker_id=worker_id,
                new_status="failed",
                error_message="任务没有确认的意图评审",
            )
            return
        
        # TODO: 加载确认的 Review 和生成 ExecutionBrief
        # 第一阶段先使用原始 instruction
        
    # 3. 执行期间 heartbeat
    heartbeat_task = asyncio.create_task(
        _heartbeat_during_execution(
            task_id=uuid.UUID(task_id),
            tenant_id=uuid.UUID(tenant_id),
            attempt_id=attempt_id,
            worker_id=worker_id,
        )
    )
    
    try:
        async with get_checkpointer() as checkpointer:
            graph = build_orchestrator_graph(sandbox_provider, checkpointer=checkpointer)
            initial_state = {
                "task_id": task_id,
                "tenant_id": tenant_id,
                "root_instruction": task.instruction,  # TODO: 替换为 ExecutionBrief
                "max_steps": task.max_steps,
                "timeout_seconds": task.timeout_seconds,
                "token_budget": task.token_budget,
                "cost_budget_usd": task.cost_budget_usd,
                "steps_used": 0,
                "tokens_used": 0,
                "cost_used_usd": 0.0,
                "delegation_plan": [],
                "subtask_results": [],
                "pending_approval": None,
                "approval_decision": None,
                "final_status": None,
                "final_summary": None,
            }
            config = {"configurable": {"thread_id": task_id}}
            
            result_state = await graph.ainvoke(initial_state, config=config)
            
            final_status = result_state.get("final_status") or (
                "awaiting_approval" if result_state.get("pending_approval") else "completed"
            )
            
            async with tenant_scoped_session(tenant_id) as db:
                await writeback_final_status(
                    db=db,
                    task_id=uuid.UUID(task_id),
                    attempt_id=attempt_id,
                    worker_id=worker_id,
                    new_status=final_status,
                    steps_used=result_state.get("steps_used", 0),
                    tokens_used=result_state.get("tokens_used", 0),
                    cost_used_usd=result_state.get("cost_used_usd", 0.0),
                    error_message=result_state.get("final_summary"),
                )
                
                db.add(
                    AuditLog(
                        id=uuid.uuid4(),
                        tenant_id=uuid.UUID(tenant_id),
                        task_id=uuid.UUID(task_id),
                        action="task_execution_finished",
                        detail={"final_status": final_status},
                    )
                )
            
            logger.info("task_finished", task_id=task_id, final_status=final_status)
            
    except Exception as exc:
        logger.exception("task_execution_failed", task_id=task_id)
        async with tenant_scoped_session(tenant_id) as db:
            await writeback_final_status(
                db=db,
                task_id=uuid.UUID(task_id),
                attempt_id=attempt_id,
                worker_id=worker_id,
                new_status="failed",
                error_message=str(exc),
            )
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass


async def terminate_sandbox(
    ctx: dict,
    task_id: str,
    tenant_id: str,
    attempt_id: str,
    sandbox_container_ids: list[str],
    outbox_job_id: str,
) -> None:
    """arq job:终止沙箱容器。"""
    worker_id = ctx.get("job_id", "unknown")
    sandbox_provider = DockerSandboxProvider()
    
    logger.info("terminate_sandbox_started", 
               task_id=task_id, attempt_id=attempt_id,
               container_count=len(sandbox_container_ids))
    
    try:
        success_count = 0
        for container_id in sandbox_container_ids:
            try:
                await sandbox_provider.terminate_workspace(container_id)
                success_count += 1
                logger.info("sandbox_terminated", 
                          task_id=task_id, container_id=container_id)
            except Exception as exc:
                logger.error("sandbox_terminate_failed", 
                           task_id=task_id, container_id=container_id, error=str(exc))
        
        # 如果所有沙箱都成功终止，任务可以重新排队
        if success_count == len(sandbox_container_ids):
            async with tenant_scoped_session(tenant_id) as db:
                # CAS 从 recovering 改为 queued
                now = dt.datetime.now(dt.UTC)
                result = await db.execute(
                    """
                    UPDATE tasks
                    SET status = 'queued',
                        execution_attempt_id = NULL,
                        execution_lease_owner = NULL,
                        execution_lease_expires_at = NULL,
                        heartbeat_at = NULL,
                        recovery_started_at = NULL
                    WHERE id = :task_id
                      AND tenant_id = :tenant_id
                      AND status = 'recovering'
                      AND execution_attempt_id = :attempt_id
                    RETURNING id
                    """,
                    {
                        "task_id": uuid.UUID(task_id),
                        "tenant_id": uuid.UUID(tenant_id),
                        "attempt_id": uuid.UUID(attempt_id),
                        "now": now,
                    }
                )
                
                if result.fetchone():
                    from app.queue.outbox import create_run_task_job
                    await create_run_task_job(
                        db=db,
                        tenant_id=uuid.UUID(tenant_id),
                        task_id=uuid.UUID(task_id),
                    )
                    await db.commit()
                    logger.info("task_recovered_and_requeued", task_id=task_id)
                else:
                    await db.rollback()
                    logger.warning("task_recovery_cas_failed", task_id=task_id)
        
    except Exception as exc:
        logger.exception("terminate_sandbox_failed", task_id=task_id, error=str(exc))


async def _heartbeat_during_execution(
    task_id: uuid.UUID,
    tenant_id: uuid.UUID,
    attempt_id: uuid.UUID,
    worker_id: str,
) -> None:
    """执行期间的心跳任务。"""
    heartbeat_interval = get_settings().execution_heartbeat_seconds
    
    while True:
        await asyncio.sleep(heartbeat_interval)
        
        try:
            async with tenant_scoped_session(str(tenant_id)) as db:
                success = await heartbeat_execution_lease(
                    db=db,
                    task_id=task_id,
                    attempt_id=attempt_id,
                    worker_id=worker_id,
                    lease_ttl_seconds=get_settings().execution_lease_ttl_seconds,
                )
                
                if not success:
                    logger.warning("execution_heartbeat_failed", 
                                 task_id=task_id, attempt_id=attempt_id)
                    break
        except Exception as exc:
            logger.exception("heartbeat_error", task_id=task_id, error=str(exc))
            break


async def lease_recovery_cron(ctx: dict) -> None:
    """定时任务：恢复过期租约。"""
    worker_id = ctx.get("job_id", "cron")
    
    logger.info("lease_recovery_started", worker_id=worker_id)
    
    # 恢复过期 running 任务
    try:
        # 需要跨租户扫描，应该使用专门的系统级函数
        # 这里简化为占位实现，实际应该：
        # 1. 查询所有租户
        # 2. 对每个租户使用 tenant_scoped_session
        # 3. 或者使用专门的系统级数据库角色
        logger.warning("lease_recovery_needs_system_implementation", 
                     detail="需要实现跨租户扫描的系统级函数")
        
    except Exception as exc:
        logger.exception("running_recovery_failed", error=str(exc))
    
    # 恢复过期 intent 评审
    try:
        logger.warning("intent_review_recovery_needs_system_implementation",
                     detail="需要实现跨租户扫描的系统级函数")
    except Exception as exc:
        logger.exception("intent_review_recovery_failed", error=str(exc))
    
    logger.info("lease_recovery_finished", worker_id=worker_id)


async def startup(ctx: dict) -> None:
    configure_logging(get_settings().log_level)
    logger.info("arq_worker_started")


class WorkerSettings:
    functions = [clarify_task, run_task, terminate_sandbox]
    cron_jobs = [
        cron(lease_recovery_cron, minute=set(range(0, 60, 2))),  # 每2分钟运行一次
    ]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 10