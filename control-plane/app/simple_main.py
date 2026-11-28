"""简化版主应用，整合所有功能到单进程。"""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn

from app.core.simple_config import get_simple_settings
from app.db.simple_session import close_db, init_db, get_db
from app.queue.simple_queue import shutdown_queue

# 配置日志
logging.basicConfig(
    level=get_simple_settings().log_level,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

settings = get_simple_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理。"""
    # 启动时
    logger.info("Starting FrameMind Lite...")
    logger.info(f"Database backend: {settings.database_backend}")
    logger.info(f"Queue backend: {settings.queue_backend}")
    logger.info(f"Sandbox mode: {settings.sandbox_mode}")
    
    # 初始化数据库
    await init_db()
    
    yield
    
    # 关闭时
    logger.info("Shutting down FrameMind Lite...")
    await close_db()
    await shutdown_queue()


# 创建FastAPI应用
app = FastAPI(
    title="FrameMind Lite",
    description="轻量级Intent-First AI Agent工作台",
    version="1.0.0",
    lifespan=lifespan,
)

# 添加CORS中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 简化配置，生产环境应限制
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 如果启用前端服务，挂载静态文件
if settings.should_serve_frontend:
    static_path = Path(settings.frontend_static_path)
    if static_path.exists():
        app.mount("/", StaticFiles(directory=static_path, html=True), name="static")
        logger.info(f"Serving frontend from {static_path}")
    else:
        logger.warning(f"Frontend static path {static_path} does not exist, frontend disabled")


# === 健康检查端点 ===
@app.get("/api/health")
async def health_check():
    """健康检查端点。"""
    return {
        "status": "healthy",
        "service": "FrameMind Lite",
        "version": "1.0.0",
        "config": {
            "database_backend": settings.database_backend,
            "queue_backend": settings.queue_backend,
            "sandbox_mode": settings.sandbox_mode,
            "max_concurrent_tasks": settings.max_concurrent_tasks,
        }
    }


@app.get("/api/health/llm")
async def llm_health_check():
    """LLM健康检查。"""
    try:
        # 尝试连接LLM服务
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{settings.llm_base_url}/api/tags")
            if response.status_code == 200:
                return {
                    "status": "connected",
                    "provider": "ollama" if "ollama/" in settings.llm_model else "unknown",
                    "model": settings.llm_model,
                }
            else:
                return {
                    "status": "error",
                    "error": f"LLM service returned {response.status_code}",
                }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
        }


# === 任务管理端点 ===
@app.post("/api/tasks")
async def create_task():
    """创建任务（简化版本）。"""
    # TODO: 实现任务创建逻辑
    return {"message": "Task endpoint placeholder", "task_id": "demo-task-id"}


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    """获取任务状态。"""
    # TODO: 实现任务查询逻辑
    return {
        "id": task_id,
        "status": "queued",
        "message": "Task endpoint placeholder"
    }


# === WebSocket端点 ===
from fastapi import WebSocket, WebSocketDisconnect


@app.websocket("/api/ws/{task_id}")
async def websocket_endpoint(websocket: WebSocket, task_id: str):
    """WebSocket连接，用于实时事件流。"""
    await websocket.accept()
    
    try:
        # 发送连接确认
        await websocket.send_json({
            "type": "connected",
            "task_id": task_id,
            "message": "WebSocket connected"
        })
        
        # 保持连接
        while True:
            # 等待客户端消息（简化版本，实际应处理事件）
            data = await websocket.receive_json()
            logger.debug(f"Received WebSocket message: {data}")
            
            # 回显消息
            await websocket.send_json({
                "type": "echo",
                "data": data
            })
            
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected for task {task_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        await websocket.close()


# === 错误处理 ===
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """全局异常处理器。"""
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Internal server error",
    )


def main():
    """主函数入口。"""
    # 检查前端文件是否存在（如果启用）
    if settings.should_serve_frontend:
        frontend_path = Path(settings.frontend_static_path)
        if not frontend_path.exists():
            print(f"⚠️  Frontend directory {frontend_path} does not exist.")
            print("   To build frontend, run: npm run build in web/ directory")
            print("   Then copy build output to static/ directory")
            print("   Or disable frontend by setting FRAMEMIND_SERVE_FRONTEND=false")
    
    # 启动服务器
    print(f"🚀 FrameMind Lite starting on http://{settings.host}:{settings.port}")
    print(f"   Database: {settings.database_backend} ({settings.database_url})")
    print(f"   Queue: {settings.queue_backend}")
    print(f"   Sandbox: {settings.sandbox_mode}")
    print(f"   LLM Model: {settings.llm_model}")
    
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()