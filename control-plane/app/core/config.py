"""全局配置。所有配置项从环境变量读取,不在代码中硬编码任何密钥或凭证。"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- LLM ---
    llm_provider: str = "ollama"
    llm_model: str = "ollama/qwen2.5-coder:7b"
    llm_base_url: str = "http://host.docker.internal:11434"
    llm_api_key: str = "ollama-local-no-key-needed"

    # --- 数据库 ---
    # database_url:owner 角色连接串,仅供 alembic 迁移使用。
    database_url: str = (
        "postgresql+asyncpg://agentforge:change-me@localhost:5432/agentforge"
    )
    # app_database_url:受限角色连接串,业务 API/worker 必须使用这个,
    # 否则 Postgres 对表 owner 的 RLS 豁免会让多租户隔离失效。
    app_database_url: str = (
        "postgresql+asyncpg://agentforge_app:change-me@localhost:5432/agentforge"
    )

    # --- 队列 ---
    redis_url: str = "redis://localhost:6379/0"

    # --- 控制平面 ---
    control_plane_secret_key: str = "dev-only-change-this"
    control_plane_host: str = "0.0.0.0"
    control_plane_port: int = 8000
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720

    # --- 预算护栏默认值 ---
    default_max_steps: int = 50
    default_timeout_seconds: int = 1800
    default_token_budget: int = 200_000
    default_cost_budget_usd: float = 5.00

    # --- 沙箱 ---
    sandbox_image: str = "agentforge/sandbox-runtime:latest"
    sandbox_provider: str = "docker"
    sandbox_network_mode: str = "bridge"
    docker_host: str = "unix:///var/run/docker.sock"

    # --- 可观测 ---
    log_level: str = "INFO"
    audit_log_retention_days: int = 90

    # --- Intent Gate ---
    intent_max_questions: int = 3
    intent_max_rounds: int = 2
    intent_confidence_threshold: float = 0.75
    intent_review_max_tokens: int = 4000
    intent_lease_ttl_seconds: int = 120
    intent_heartbeat_seconds: int = 30
    execution_lease_ttl_seconds: int = 90
    execution_heartbeat_seconds: int = 30
    execution_recovery_retry_seconds: int = 30
    outbox_poll_interval_seconds: int = 2
    outbox_max_attempts: int = 10
    intent_context_max_files: int = 20
    intent_context_max_bytes: int = 65536
    intent_context_file_max_bytes: int = 16384

    # --- Outbox Dispatcher ---
    dispatcher_database_url: str = (
        "postgresql+asyncpg://outbox_dispatcher:change-me-in-production-dispatcher@localhost:5432/agentforge"
    )

    # --- ARQ 设置 ---
    redis_settings: dict = {
        "host": "localhost",
        "port": 6379,
        "database": 0,
        "password": None,
        "ssl": False,
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()
