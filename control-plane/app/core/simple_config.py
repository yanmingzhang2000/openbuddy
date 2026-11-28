"""简化配置系统，支持多种后端选择。"""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SimpleSettings(BaseSettings):
    """简化配置，支持多种后端选择。"""
    
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_prefix="FRAMEMIND_")
    
    # === 核心配置（必填） ===
    
    # LLM 配置
    llm_model: str = "ollama/qwen2.5-coder:7b"
    llm_base_url: str = "http://localhost:11434"
    llm_api_key: str = ""
    
    # 数据库后端选择
    database_backend: str = "sqlite"  # sqlite | postgresql
    sqlite_path: str = "./data/framemind.db"
    postgres_url: str = "postgresql+asyncpg://framemind:change-me@localhost:5432/framemind"
    
    # 队列后端选择  
    queue_backend: str = "memory"  # memory | redis
    redis_url: str = "redis://localhost:6379/0"
    
    # 沙箱模式选择
    sandbox_mode: str = "process"  # process | docker
    docker_socket_path: str = "/var/run/docker.sock"
    
    # 安全配置
    secret_key: str = "dev-secret-key-change-in-production"
    jwt_expire_hours: int = 24
    
    # === 可选配置（有合理默认值） ===
    
    # 服务器配置
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"
    
    # 资源限制
    max_concurrent_tasks: int = 5
    default_max_steps: int = 50
    default_timeout_seconds: int = 1800
    default_token_budget: int = 200_000
    default_cost_budget_usd: float = 5.0
    
    # 前端配置
    serve_frontend: bool = True
    frontend_static_path: str = "./static"
    
    # === 验证器 ===
    
    @field_validator('database_backend')
    @classmethod
    def validate_database_backend(cls, v):
        allowed = {'sqlite', 'postgresql'}
        if v not in allowed:
            raise ValueError(f'database_backend must be one of {allowed}')
        return v
    
    @field_validator('queue_backend')
    @classmethod
    def validate_queue_backend(cls, v):
        allowed = {'memory', 'redis'}
        if v not in allowed:
            raise ValueError(f'queue_backend must be one of {allowed}')
        return v
    
    @field_validator('sandbox_mode')
    @classmethod
    def validate_sandbox_mode(cls, v):
        allowed = {'process', 'docker'}
        if v not in allowed:
            raise ValueError(f'sandbox_mode must be one of {allowed}')
        return v
    
    @field_validator('sqlite_path')
    @classmethod
    def validate_sqlite_path(cls, v, info):
        # 确保SQLite路径存在
        path = Path(v)
        if not path.parent.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
        return str(path)
    
    # === 计算属性 ===
    
    @property
    def database_url(self) -> str:
        """根据backend返回合适的数据库URL。"""
        if self.database_backend == 'sqlite':
            # SQLite使用aiosqlite驱动
            return f"sqlite+aiosqlite:///{self.sqlite_path}"
        else:
            return self.postgres_url
    
    @property
    def is_sqlite(self) -> bool:
        return self.database_backend == 'sqlite'
    
    @property
    def is_memory_queue(self) -> bool:
        return self.queue_backend == 'memory'
    
    @property
    def is_process_sandbox(self) -> bool:
        return self.sandbox_mode == 'process'
    
    @property
    def should_serve_frontend(self) -> bool:
        return self.serve_frontend and Path(self.frontend_static_path).exists()
    
    # === 迁移助手 ===
    
    def to_legacy_config(self) -> dict:
        """转换为旧配置格式，用于逐步迁移。"""
        return {
            'llm_provider': 'ollama' if 'ollama/' in self.llm_model else 'openai',
            'llm_model': self.llm_model,
            'llm_base_url': self.llm_base_url,
            'llm_api_key': self.llm_api_key,
            'database_url': self.database_url,
            'app_database_url': self.database_url,  # 简化版本不需要双角色
            'redis_url': self.redis_url,
            'control_plane_secret_key': self.secret_key,
            'control_plane_host': self.host,
            'control_plane_port': self.port,
            'jwt_algorithm': 'HS256',
            'jwt_expire_minutes': self.jwt_expire_hours * 60,
            'default_max_steps': self.default_max_steps,
            'default_timeout_seconds': self.default_timeout_seconds,
            'default_token_budget': self.default_token_budget,
            'default_cost_budget_usd': self.default_cost_budget_usd,
            'sandbox_provider': self.sandbox_mode,
            'docker_host': f"unix://{self.docker_socket_path}" if self.sandbox_mode == 'docker' else "",
            'log_level': self.log_level,
        }


@lru_cache
def get_simple_settings() -> SimpleSettings:
    return SimpleSettings()