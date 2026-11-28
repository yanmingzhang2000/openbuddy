"""执行租约测试。"""

import datetime as dt
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Task
from app.execution.lease import (
    acquire_execution_lease,
    acquire_intent_lease,
    heartbeat_execution_lease,
    heartbeat_intent_lease,
    recover_expired_running,
    writeback_final_status,
)


@pytest.mark.asyncio
async def test_acquire_intent_lease(db_session: AsyncSession, task: Task):
    """测试获取意图评审租约。"""
    # 设置任务为 clarifying 状态
    task.status = "clarifying"
    task.intent_version = 0
    await db_session.commit()
    
    # 获取租约
    success, attempt_id = await acquire_intent_lease(
        db=db_session,
        task_id=task.id,
        expected_version=0,
        lease_ttl_seconds=120,
    )
    
    assert success is True
    assert attempt_id is not None
    
    # 验证任务字段已更新
    await db_session.refresh(task)
    assert task.intent_attempt_id == attempt_id
    assert task.intent_lease_owner == "intent_reviewer"
    assert task.intent_lease_expires_at is not None
    assert task.intent_heartbeat_at is not None


@pytest.mark.asyncio
async def test_acquire_intent_lease_fails_wrong_status(db_session: AsyncSession, task: Task):
    """测试任务不在 clarifying 状态时获取租约失败。"""
    task.status = "queued"  # 不是 clarifying
    task.intent_version = 0
    await db_session.commit()
    
    success, attempt_id = await acquire_intent_lease(
        db=db_session,
        task_id=task.id,
        expected_version=0,
    )
    
    assert success is False
    assert attempt_id is None


@pytest.mark.asyncio
async def test_acquire_intent_lease_fails_wrong_version(db_session: AsyncSession, task: Task):
    """测试版本不匹配时获取租约失败。"""
    task.status = "clarifying"
    task.intent_version = 1  # 当前版本是1
    await db_session.commit()
    
    success, attempt_id = await acquire_intent_lease(
        db=db_session,
        task_id=task.id,
        expected_version=0,  # 期望版本是0，不匹配
    )
    
    assert success is False
    assert attempt_id is None


@pytest.mark.asyncio
async def test_heartbeat_intent_lease(db_session: AsyncSession, task: Task):
    """测试续约意图评审租约。"""
    # 先获取租约
    task.status = "clarifying"
    task.intent_version = 0
    await db_session.commit()
    
    success, attempt_id = await acquire_intent_lease(
        db=db_session,
        task_id=task.id,
        expected_version=0,
    )
    
    assert success is True
    
    # 保存原始过期时间
    await db_session.refresh(task)
    original_expires = task.intent_lease_expires_at
    
    # 等待一小段时间
    import asyncio
    await asyncio.sleep(0.1)
    
    # 续约
    success = await heartbeat_intent_lease(
        db=db_session,
        task_id=task.id,
        attempt_id=attempt_id,
    )
    
    assert success is True
    
    # 验证过期时间已更新
    await db_session.refresh(task)
    assert task.intent_lease_expires_at > original_expires
    assert task.intent_heartbeat_at is not None


@pytest.mark.asyncio
async def test_heartbeat_intent_lease_fails_wrong_attempt(db_session: AsyncSession, task: Task):
    """测试错误的 attempt_id 续约失败。"""
    task.status = "clarifying"
    task.intent_version = 0
    await db_session.commit()
    
    # 获取租约
    success, correct_attempt_id = await acquire_intent_lease(
        db=db_session,
        task_id=task.id,
        expected_version=0,
    )
    assert success is True
    
    # 使用错误的 attempt_id 尝试续约
    wrong_attempt_id = uuid.uuid4()
    success = await heartbeat_intent_lease(
        db=db_session,
        task_id=task.id,
        attempt_id=wrong_attempt_id,
    )
    
    assert success is False


@pytest.mark.asyncio
async def test_acquire_execution_lease(db_session: AsyncSession, task: Task):
    """测试获取执行租约。"""
    task.status = "queued"
    await db_session.commit()
    
    worker_id = "test-worker-1"
    success, attempt_id = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker_id,
    )
    
    assert success is True
    assert attempt_id is not None
    
    # 验证任务字段已更新
    await db_session.refresh(task)
    assert task.status == "running"
    assert task.execution_attempt_id == attempt_id
    assert task.execution_lease_owner == worker_id
    assert task.execution_lease_expires_at is not None
    assert task.heartbeat_at is not None
    assert task.started_at is not None


@pytest.mark.asyncio
async def test_acquire_execution_lease_fails_wrong_status(db_session: AsyncSession, task: Task):
    """测试任务不在 queued 状态时获取租约失败。"""
    task.status = "running"  # 已经是 running
    await db_session.commit()
    
    worker_id = "test-worker-1"
    success, attempt_id = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker_id,
    )
    
    assert success is False
    assert attempt_id is None


@pytest.mark.asyncio
async def test_concurrent_acquire_execution_lease(db_session: AsyncSession, task: Task):
    """测试并发获取执行租约只有一个成功。"""
    task.status = "queued"
    await db_session.commit()
    
    worker1_id = "worker-1"
    worker2_id = "worker-2"
    
    # 模拟并发：两个worker几乎同时尝试获取租约
    # 在真实并发中，数据库的 CAS 操作会确保只有一个成功
    success1, attempt_id1 = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker1_id,
    )
    
    # 第一个成功获取后，状态变为 running，第二个应该失败
    success2, attempt_id2 = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker2_id,
    )
    
    assert success1 is True
    assert success2 is False
    assert attempt_id1 is not None
    assert attempt_id2 is None
    
    await db_session.refresh(task)
    assert task.status == "running"
    assert task.execution_lease_owner == worker1_id


@pytest.mark.asyncio
async def test_heartbeat_execution_lease(db_session: AsyncSession, task: Task):
    """测试续约执行租约。"""
    # 先获取租约
    task.status = "queued"
    await db_session.commit()
    
    worker_id = "test-worker"
    success, attempt_id = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker_id,
    )
    
    assert success is True
    
    # 保存原始过期时间
    await db_session.refresh(task)
    original_expires = task.execution_lease_expires_at
    
    # 等待一小段时间
    import asyncio
    await asyncio.sleep(0.1)
    
    # 续约
    success = await heartbeat_execution_lease(
        db=db_session,
        task_id=task.id,
        attempt_id=attempt_id,
        worker_id=worker_id,
    )
    
    assert success is True
    
    # 验证过期时间已更新
    await db_session.refresh(task)
    assert task.execution_lease_expires_at > original_expires
    assert task.heartbeat_at is not None


@pytest.mark.asyncio
async def test_writeback_final_status(db_session: AsyncSession, task: Task):
    """测试终态写回。"""
    # 先获取租约
    task.status = "queued"
    await db_session.commit()
    
    worker_id = "test-worker"
    success, attempt_id = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker_id,
    )
    
    assert success is True
    
    # 写回完成状态
    success = await writeback_final_status(
        db=db_session,
        task_id=task.id,
        attempt_id=attempt_id,
        worker_id=worker_id,
        new_status="completed",
        steps_used=10,
        tokens_used=1000,
        cost_used_usd=0.5,
    )
    
    assert success is True
    
    # 验证任务状态已更新
    await db_session.refresh(task)
    assert task.status == "completed"
    assert task.steps_used == 10
    assert task.tokens_used == 1000
    assert task.cost_used_usd == 0.5
    assert task.finished_at is not None


@pytest.mark.asyncio
async def test_writeback_final_status_fails_wrong_attempt(db_session: AsyncSession, task: Task):
    """测试错误的 attempt_id 写回失败。"""
    # 先获取租约
    task.status = "queued"
    await db_session.commit()
    
    worker_id = "test-worker"
    success, correct_attempt_id = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker_id,
    )
    
    assert success is True
    
    # 使用错误的 attempt_id 尝试写回
    wrong_attempt_id = uuid.uuid4()
    success = await writeback_final_status(
        db=db_session,
        task_id=task.id,
        attempt_id=wrong_attempt_id,
        worker_id=worker_id,
        new_status="completed",
    )
    
    assert success is False
    
    # 任务状态应该没有改变
    await db_session.refresh(task)
    assert task.status == "running"  # 仍然是 running


@pytest.mark.asyncio
async def test_writeback_cancelled_overrides_old_worker(db_session: AsyncSession, task: Task):
    """测试取消可以覆盖旧 Worker 的终态写回。"""
    # 先获取租约
    task.status = "queued"
    await db_session.commit()
    
    worker_id = "test-worker"
    success, attempt_id = await acquire_execution_lease(
        db=db_session,
        task_id=task.id,
        worker_id=worker_id,
    )
    
    assert success is True
    
    # 模拟取消请求（来自API，使用相同的 attempt_id）
    success = await writeback_final_status(
        db=db_session,
        task_id=task.id,
        attempt_id=attempt_id,
        worker_id=worker_id,
        new_status="cancelled",
    )
    
    assert success is True
    
    # 现在模拟旧 Worker 尝试写回完成状态（应该失败）
    success = await writeback_final_status(
        db=db_session,
        task_id=task.id,
        attempt_id=attempt_id,
        worker_id=worker_id,
        new_status="completed",
    )
    
    assert success is False  # 应该失败，因为状态已经是 cancelled
    
    await db_session.refresh(task)
    assert task.status == "cancelled"  # 保持 cancelled 状态


@pytest.mark.asyncio
async def test_recover_expired_running(db_session: AsyncSession, task: Task):
    """测试恢复过期 running 任务。"""
    # 创建过期的 running 任务
    task.status = "running"
    task.execution_attempt_id = uuid.uuid4()
    task.execution_lease_owner = "old-worker"
    task.execution_lease_expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=60)  # 已过期
    await db_session.commit()
    
    # 恢复过期任务
    worker_id = "recovery-worker"
    recovered = await recover_expired_running(
        db=db_session,
        worker_id=worker_id,
        batch_size=10,
    )
    
    # 应该恢复这个任务
    assert len(recovered) == 1
    recovered_task_id, old_attempt_id = recovered[0]
    assert recovered_task_id == task.id
    assert old_attempt_id == task.execution_attempt_id
    
    # 验证任务状态已改为 recovering
    await db_session.refresh(task)
    assert task.status == "recovering"
    assert task.recovery_started_at is not None
    # execution_attempt_id 应该保持不变（用于清理）