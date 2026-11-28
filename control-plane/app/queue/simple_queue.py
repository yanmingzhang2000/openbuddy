"""简化队列系统，支持内存队列和Redis队列。"""

import asyncio
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Optional
import uuid

from app.core.simple_config import get_simple_settings

settings = get_simple_settings()


class BaseQueue(ABC):
    """队列基类。"""
    
    @abstractmethod
    async def enqueue(self, task_func: Callable, *args, **kwargs) -> str:
        """入队任务。"""
        pass
    
    @abstractmethod
    async def get_result(self, task_id: str) -> Optional[Any]:
        """获取任务结果。"""
        pass
    
    @abstractmethod
    async def shutdown(self):
        """关闭队列。"""
        pass


class MemoryQueue(BaseQueue):
    """内存队列实现。"""
    
    def __init__(self):
        self.tasks: Dict[str, asyncio.Task] = {}
        self.results: Dict[str, Any] = {}
    
    async def enqueue(self, task_func: Callable, *args, **kwargs) -> str:
        """立即执行任务（同步方式）。"""
        task_id = str(uuid.uuid4())
        
        # 立即执行任务
        try:
            result = await task_func(*args, **kwargs)
            self.results[task_id] = {
                'status': 'completed',
                'result': result,
                'error': None
            }
        except Exception as e:
            self.results[task_id] = {
                'status': 'failed',
                'result': None,
                'error': str(e)
            }
        
        return task_id
    
    async def get_result(self, task_id: str) -> Optional[Dict]:
        """获取任务结果。"""
        return self.results.get(task_id)
    
    async def shutdown(self):
        """关闭队列（内存队列无需特殊处理）。"""
        pass


class RedisQueue(BaseQueue):
    """Redis队列实现（兼容原有ARQ）。"""
    
    def __init__(self):
        try:
            import arq
            from arq.connections import RedisSettings
        except ImportError:
            raise ImportError("Redis队列需要安装arq和redis包")
        
        self.redis_settings = RedisSettings.from_dsn(settings.redis_url)
        self.pool = None
        self.worker = None
    
    async def enqueue(self, task_func: Callable, *args, **kwargs) -> str:
        """使用ARQ入队任务。"""
        import arq
        
        if self.pool is None:
            self.pool = await arq.create_pool(self.redis_settings)
        
        # 包装任务函数
        async def wrapped_task(ctx):
            return await task_func(*args, **kwargs)
        
        job = await self.pool.enqueue_job(wrapped_task.__name__)
        return job.job_id if job else str(uuid.uuid4())
    
    async def get_result(self, task_id: str) -> Optional[Dict]:
        """获取任务结果。"""
        if self.pool is None:
            return None
        
        job = await self.pool.job_result(task_id)
        if job:
            return {
                'status': job.status,
                'result': job.result,
                'error': job.exc_info
            }
        return None
    
    async def shutdown(self):
        """关闭Redis连接。"""
        if self.pool:
            await self.pool.close()
            self.pool = None


# 全局队列实例
_queue_instance: Optional[BaseQueue] = None


def get_queue() -> BaseQueue:
    """获取队列实例。"""
    global _queue_instance
    
    if _queue_instance is None:
        if settings.is_memory_queue:
            _queue_instance = MemoryQueue()
        else:
            _queue_instance = RedisQueue()
    
    return _queue_instance


async def enqueue_task(task_func: Callable, *args, **kwargs) -> str:
    """入队任务（快捷方式）。"""
    queue = get_queue()
    return await queue.enqueue(task_func, *args, **kwargs)


async def get_task_result(task_id: str) -> Optional[Dict]:
    """获取任务结果（快捷方式）。"""
    queue = get_queue()
    return await queue.get_result(task_id)


async def shutdown_queue():
    """关闭队列。"""
    global _queue_instance
    if _queue_instance:
        await _queue_instance.shutdown()
        _queue_instance = None


# 同步任务执行器（用于内存队列模式）
class SyncExecutor:
    """同步任务执行器，用于立即执行任务。"""
    
    @staticmethod
    async def execute(task_func: Callable, *args, **kwargs):
        """立即执行任务。"""
        return await task_func(*args, **kwargs)


# 任务装饰器
def task(func):
    """任务装饰器，标记函数为可排队任务。"""
    async def wrapper(*args, **kwargs):
        # 如果使用内存队列，立即执行
        if settings.is_memory_queue:
            return await func(*args, **kwargs)
        # 否则入队
        else:
            return await enqueue_task(func, *args, **kwargs)
    
    return wrapper