"""Outbox 测试。"""

import datetime as dt
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Task, Tenant, User
from app.queue.outbox import (
    create_clarify_task_job,
    create_outbox_job,
    create_run_task_job,
    create_terminate_sandbox_job,
    mark_job_failed,
    mark_job_published,
    OutboxJob,
)


@pytest.mark.asyncio
async def test_create_outbox_job(db_session: AsyncSession):
    """测试创建 Outbox 记录。"""
    tenant_id = uuid.uuid4()
    task_id = uuid.uuid4()
    
    job = await create_outbox_job(
        db=db_session,
        tenant_id=tenant_id,
        job_type="test_job",
        payload={"test": "data"},
        job_key=f"test:{task_id}",
        task_id=task_id,
    )
    
    assert job is not None
    assert job.tenant_id == tenant_id
    assert job.job_type == "test_job"
    assert job.task_id == task_id
    assert job.job_key == f"test:{task_id}"
    assert job.published_at is None
    assert job.dead_lettered_at is None
    assert job.attempt_count == 0


@pytest.mark.asyncio
async def test_create_outbox_job_idempotent(db_session: AsyncSession):
    """测试 Outbox 记录幂等性。"""
    tenant_id = uuid.uuid4()
    task_id = uuid.uuid4()
    job_key = f"test:{task_id}"
    
    # 第一次创建
    job1 = await create_outbox_job(
        db=db_session,
        tenant_id=tenant_id,
        job_type="test_job",
        payload={"test": "data1"},
        job_key=job_key,
        task_id=task_id,
    )
    
    # 第二次创建相同 job_key
    job2 = await create_outbox_job(
        db=db_session,
        tenant_id=tenant_id,
        job_type="test_job",
        payload={"test": "data2"},  # 不同的 payload
        job_key=job_key,
        task_id=task_id,
    )
    
    # 应该返回同一个记录
    assert job1.id == job2.id
    # payload 应该没有改变（不可变）
    # 注意：当前实现使用 ON CONFLICT DO NOTHING，所以会返回第一次的记录


@pytest.mark.asyncio
async def test_create_clarify_task_job(db_session: AsyncSession):
    """测试创建 clarify_task Outbox 记录。"""
    tenant_id = uuid.uuid4()
    task_id = uuid.uuid4()
    expected_version = 1
    
    job = await create_clarify_task_job(
        db=db_session,
        tenant_id=tenant_id,
        task_id=task_id,
        expected_version=expected_version,
    )
    
    assert job is not None
    assert job.job_type == "clarify_task"
    assert job.job_key == f"clarify:{task_id}:v{expected_version}"
    assert "task_id" in str(job.payload)
    assert "expected_version" in str(job.payload)


@pytest.mark.asyncio
async def test_create_run_task_job(db_session: AsyncSession):
    """测试创建 run_task Outbox 记录。"""
    tenant_id = uuid.uuid4()
    task_id = uuid.uuid4()
    
    job = await create_run_task_job(
        db=db_session,
        tenant_id=tenant_id,
        task_id=task_id,
    )
    
    assert job is not None
    assert job.job_type == "run_task"
    assert job.job_key == f"run:{task_id}"


@pytest.mark.asyncio
async def test_create_terminate_sandbox_job(db_session: AsyncSession):
    """测试创建 terminate_sandbox Outbox 记录。"""
    tenant_id = uuid.uuid4()
    task_id = uuid.uuid4()
    attempt_id = uuid.uuid4()
    sandbox_ids = ["container1", "container2"]
    
    job = await create_terminate_sandbox_job(
        db=db_session,
        tenant_id=tenant_id,
        task_id=task_id,
        attempt_id=attempt_id,
        sandbox_container_ids=sandbox_ids,
    )
    
    assert job is not None
    assert job.job_type == "terminate_sandbox"
    assert job.job_key == f"terminate:{task_id}:{attempt_id}"


@pytest.mark.asyncio
async def test_mark_job_published(db_session: AsyncSession):
    """测试标记作业为已发布。"""
    tenant_id = uuid.uuid4()
    
    # 创建测试记录
    job = OutboxJob(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        job_type="test_job",
        payload="{}",
        job_key="test:key",
    )
    db_session.add(job)
    await db_session.commit()
    
    # 标记为已发布
    success = await mark_job_published(
        db=db_session,
        job_id=job.id,
        tenant_id=tenant_id,
    )
    
    assert success is True
    
    # 验证记录已更新
    await db_session.refresh(job)
    assert job.published_at is not None
    assert job.dead_lettered_at is None


@pytest.mark.asyncio
async def test_mark_job_published_fails_when_already_published(db_session: AsyncSession):
    """测试已发布的作业不能再次标记。"""
    tenant_id = uuid.uuid4()
    
    # 创建已发布的记录
    job = OutboxJob(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        job_type="test_job",
        payload="{}",
        job_key="test:key",
        published_at=dt.datetime.now(dt.UTC),
    )
    db_session.add(job)
    await db_session.commit()
    
    # 尝试再次标记
    success = await mark_job_published(
        db=db_session,
        job_id=job.id,
        tenant_id=tenant_id,
    )
    
    assert success is False


@pytest.mark.asyncio
async def test_mark_job_failed_with_retry(db_session: AsyncSession):
    """测试标记作业失败并重试。"""
    tenant_id = uuid.uuid4()
    
    # 创建测试记录
    job = OutboxJob(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        job_type="test_job",
        payload="{}",
        job_key="test:key",
    )
    db_session.add(job)
    await db_session.commit()
    
    # 第一次失败
    error_msg = "Test error"
    success, is_dead_letter = await mark_job_failed(
        db=db_session,
        job_id=job.id,
        tenant_id=tenant_id,
        error=error_msg,
        max_attempts=3,
    )
    
    assert success is True
    assert is_dead_letter is False
    
    await db_session.refresh(job)
    assert job.attempt_count == 1
    assert job.last_error == error_msg
    assert job.available_at > dt.datetime.now(dt.UTC)  # 应该有退避延迟


@pytest.mark.asyncio
async def test_mark_job_failed_dead_letter(db_session: AsyncSession):
    """测试作业达到最大尝试次数进入死信。"""
    tenant_id = uuid.uuid4()
    
    # 创建接近最大尝试次数的记录
    job = OutboxJob(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        job_type="test_job",
        payload="{}",
        job_key="test:key",
        attempt_count=2,  # 已经是第3次尝试（0-based）
    )
    db_session.add(job)
    await db_session.commit()
    
    # 第三次失败应该进入死信
    error_msg = "Final error"
    success, is_dead_letter = await mark_job_failed(
        db=db_session,
        job_id=job.id,
        tenant_id=tenant_id,
        error=error_msg,
        max_attempts=3,
    )
    
    assert success is True
    assert is_dead_letter is True
    
    await db_session.refresh(job)
    assert job.attempt_count == 3
    assert job.dead_lettered_at is not None
    assert job.last_error == error_msg


@pytest.mark.asyncio
async def test_outbox_transaction_rollback(db_session: AsyncSession, tenant: Tenant, user: User):
    """测试事务回滚时 Outbox 记录也不提交。"""
    # 创建任务但故意失败
    task_id = uuid.uuid4()
    
    try:
        # 开始事务
        task = Task(
            id=task_id,
            tenant_id=tenant.id,
            created_by=user.id,
            title="Test Task",
            instruction="Test instruction",
            status="clarifying",
        )
        db_session.add(task)
        
        # 创建 Outbox 记录
        await create_clarify_task_job(
            db=db_session,
            tenant_id=tenant.id,
            task_id=task_id,
            expected_version=0,
        )
        
        # 故意引发异常
        raise ValueError("Simulated error")
        
    except ValueError:
        await db_session.rollback()
    
    # 验证任务和 Outbox 记录都没有提交
    task = await db_session.get(Task, task_id)
    assert task is None
    
    # 查询 Outbox 记录
    from sqlalchemy import select
    result = await db_session.execute(
        select(OutboxJob).where(OutboxJob.job_key == f"clarify:{task_id}:v0")
    )
    job = result.scalar_one_or_none()
    assert job is None