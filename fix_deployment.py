#!/usr/bin/env python3
"""修复部署问题的脚本。"""

import os
import sys
from pathlib import Path

def check_env_file():
    """检查并更新.env文件。"""
    env_path = Path(".env")
    
    if not env_path.exists():
        print("错误: .env 文件不存在")
        sys.exit(1)
    
    with open(env_path, 'r') as f:
        content = f.read()
    
    # 检查缺失的配置项
    missing_configs = []
    
    # Intent Gate 配置
    intent_configs = [
        "INTENT_MAX_QUESTIONS=3",
        "INTENT_MAX_ROUNDS=2",
        "INTENT_CONFIDENCE_THRESHOLD=0.75",
        "INTENT_REVIEW_MAX_TOKENS=4000",
        "INTENT_LEASE_TTL_SECONDS=120",
        "INTENT_HEARTBEAT_SECONDS=30",
        "EXECUTION_LEASE_TTL_SECONDS=90",
        "EXECUTION_HEARTBEAT_SECONDS=30",
        "EXECUTION_RECOVERY_RETRY_SECONDS=30",
        "OUTBOX_POLL_INTERVAL_SECONDS=2",
        "OUTBOX_MAX_ATTEMPTS=10",
        "INTENT_CONTEXT_MAX_FILES=20",
        "INTENT_CONTEXT_MAX_BYTES=65536",
        "INTENT_CONTEXT_FILE_MAX_BYTES=16384"
    ]
    
    for config in intent_configs:
        key = config.split('=')[0]
        if key not in content:
            missing_configs.append(config)
    
    # Dispatcher 数据库URL
    if "DISPATCHER_DATABASE_URL" not in content:
        missing_configs.append("DISPATCHER_DATABASE_URL=postgresql+asyncpg://outbox_dispatcher:change-me-in-production-dispatcher@postgres:5432/agentforge")
    
    if missing_configs:
        print("发现缺失的配置项:")
        for config in missing_configs:
            print(f"  - {config}")
        
        # 添加缺失配置
        with open(env_path, 'a') as f:
            f.write("\n# --- Intent Gate 新增配置 ---\n")
            for config in missing_configs:
                f.write(f"{config}\n")
        
        print(f"\n已更新 {env_path} 文件")
    else:
        print(".env 文件配置完整")

def check_migration_issues():
    """检查迁移问题。"""
    print("\n检查迁移问题...")
    
    # 建议的SQL命令来检查外键问题
    sql_commands = [
        """-- 1. 检查 tasks 表的外键约束
SELECT conname, conrelid::regclass, confrelid::regclass 
FROM pg_constraint 
WHERE conrelid = 'tasks'::regclass 
  AND contype = 'f';""",
        
        """-- 2. 检查是否有任务因为外键无法创建
SELECT COUNT(*) as total_tasks FROM tasks;""",
        
        """-- 3. 检查 confirmed_intent_review_id 的外键
SELECT conname, pg_get_constraintdef(oid) 
FROM pg_constraint 
WHERE conrelid = 'tasks'::regclass 
  AND conname LIKE '%confirmed_intent_review%';"""
    ]
    
    print("建议运行以下SQL查询来诊断问题:")
    for i, sql in enumerate(sql_commands, 1):
        print(f"\n--- 查询 {i} ---")
        print(sql)

def main():
    print("=== OpenBuddy 部署问题诊断 ===\n")
    
    # 1. 检查环境配置
    check_env_file()
    
    # 2. 检查迁移问题
    check_migration_issues()
    
    print("\n=== 快速修复步骤 ===")
    print("1. 确保已运行所有迁移:")
    print("   cd control-plane && alembic upgrade head")
    print("\n2. 如果迁移失败，可能需要修复外键:")
    print("   -- 临时禁用有问题的外键:")
    print("   ALTER TABLE tasks DROP CONSTRAINT IF EXISTS fk_tasks_confirmed_intent_review_id;")
    print("\n3. 重启服务:")
    print("   docker-compose down && docker-compose up -d")
    print("\n4. 检查日志:")
    print("   docker-compose logs -f control-plane")

if __name__ == "__main__":
    main()