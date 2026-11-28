# FrameMind Lite - 轻量级版本

针对个人和小团队使用的轻量级 FrameMind 版本，大幅简化了部署和运维复杂度。

## 🎯 为什么需要 Lite 版本？

完整版 FrameMind 设计了复杂的多租户安全架构，包含 7 个 Docker 服务（PostgreSQL、Valkey、控制面、Worker、Web 前端等），适合企业级 SaaS 部署。但对于个人或小团队使用来说，这种架构**过于沉重**。

Lite 版本的目标：
- ✅ **单进程架构**：所有功能整合到一个 Python 进程中
- ✅ **零外部依赖**：默认使用 SQLite 和内存队列，无需独立数据库和缓存
- ✅ **简化部署**：从 7 个服务减少到 1-2 个服务
- ✅ **配置极简**：环境变量从 40+ 减少到 15 个以内
- ✅ **灵活选择**：可以根据需要切换回完整组件

## 🚀 快速开始

### 方式1: Docker 部署（推荐）

```bash
# 1. 初始化配置
./start-lite.ps1 init   # Windows
# 或
./start-lite.sh init    # Linux/macOS

# 2. 编辑配置文件（可选）
# 编辑 .env.lite 文件，配置LLM模型等信息

# 3. 启动服务
./start-lite.ps1 start   # Windows
# 或
./start-lite.sh start    # Linux/macOS

# 4. 访问应用
# 打开浏览器访问 http://localhost:8000
```

### 方式2: 本地运行（无需 Docker）

```bash
# 需要 Python 3.12+
./start-lite.ps1 start-native   # Windows
# 或
./start-lite.sh start-native    # Linux/macOS
```

### 方式3: 手动配置运行

```bash
# 1. 复制配置文件
cp .env.lite.example .env.lite

# 2. 编辑 .env.lite 配置LLM等信息

# 3. 进入控制面目录
cd control-plane

# 4. 安装依赖
pip install -r requirements.txt

# 5. 运行应用
python -m app.simple_main
```

## 📋 配置文件说明

Lite 版本使用简化的配置系统，所有配置都以 `FRAMEMIND_` 为前缀：

### 核心配置（必填）

```ini
# LLM 配置
FRAMEMIND_LLM_MODEL=ollama/qwen2.5-coder:7b
FRAMEMIND_LLM_BASE_URL=http://localhost:11434
# FRAMEMIND_LLM_API_KEY=your-api-key  # 付费模型时需要
```

### 数据库配置（二选一）

```ini
# 选项1: SQLite（推荐，零运维）
FRAMEMIND_DATABASE_BACKEND=sqlite
FRAMEMIND_SQLITE_PATH=./data/framemind.db

# 选项2: PostgreSQL（需要已有PostgreSQL服务）
# FRAMEMIND_DATABASE_BACKEND=postgresql
# FRAMEMIND_POSTGRES_URL=postgresql+asyncpg://user:password@localhost:5432/framemind
```

### 队列配置（二选一）

```ini
# 选项1: 内存队列（推荐，单机部署）
FRAMEMIND_QUEUE_BACKEND=memory

# 选项2: Redis队列（分布式部署需要）
# FRAMEMIND_QUEUE_BACKEND=redis
# FRAMEMIND_REDIS_URL=redis://localhost:6379/0
```

### 沙箱配置（二选一）

```ini
# 选项1: 进程内执行（推荐，无Docker依赖）
FRAMEMIND_SANDBOX_MODE=process

# 选项2: Docker沙箱（安全隔离需要）
# FRAMEMIND_SANDBOX_MODE=docker
# FRAMEMIND_DOCKER_SOCKET_PATH=/var/run/docker.sock
```

## 🔄 与完整版对比

| 特性 | 完整版 | Lite 版 | 说明 |
|---|---|---|---|
| **服务数量** | 7个Docker服务 | 1-2个服务 | 大幅简化 |
| **数据库** | PostgreSQL + RLS | SQLite (可选PostgreSQL) | 零运维 vs 生产级 |
| **队列** | Valkey/Redis | 内存队列 (可选Redis) | 无外部依赖 |
| **沙箱** | Docker强制 | 进程内执行 (可选Docker) | 更灵活 |
| **多租户** | RLS强制隔离 | 应用层简单隔离 | 适合个人使用 |
| **配置复杂度** | 40+环境变量 | 15个以内 | 易于管理 |
| **部署时间** | 5-10分钟 | 1-2分钟 | 快速启动 |
| **资源占用** | 高 (2GB+) | 低 (500MB左右) | 适合小资源环境 |
| **适用场景** | 企业SaaS | 个人/小团队 | 定位不同 |

## 🛠️ 管理命令

```bash
# 显示状态
./start-lite.ps1 status

# 查看日志
./start-lite.ps1 logs

# 停止服务
./start-lite.ps1 stop

# 清理所有数据（危险！）
./start-lite.ps1 clean

# 显示帮助
./start-lite.ps1 help
```

## 🌐 前端界面

Lite 版本支持集成前端界面：

```bash
# 1. 进入web目录
cd web

# 2. 安装依赖并构建
npm install
npm run build

# 3. 复制构建结果
# 返回项目根目录
cd ..
mkdir -p static
cp -r web/build/* static/

# 4. 启动服务（会自动检测并服务前端）
./start-lite.ps1 start
```

## 🔧 高级配置

### 切换回完整组件

如果你需要某个完整组件，可以随时切换：

```ini
# 使用PostgreSQL替代SQLite
FRAMEMIND_DATABASE_BACKEND=postgresql
FRAMEMIND_POSTGRES_URL=postgresql+asyncpg://user:pass@localhost:5432/framemind

# 使用Redis队列
FRAMEMIND_QUEUE_BACKEND=redis
FRAMEMIND_REDIS_URL=redis://localhost:6379/0

# 使用Docker沙箱
FRAMEMIND_SANDBOX_MODE=docker
```

### 资源限制配置

```ini
# 并发任务限制
FRAMEMIND_MAX_CONCURRENT_TASKS=5

# 默认任务限制
FRAMEMIND_DEFAULT_MAX_STEPS=50
FRAMEMIND_DEFAULT_TIMEOUT_SECONDS=1800
FRAMEMIND_DEFAULT_TOKEN_BUDGET=200000
FRAMEMIND_DEFAULT_COST_BUDGET_USD=5.0
```

## 🐛 常见问题

### Q: Lite版本缺少哪些功能？
A: 主要是企业级功能：
- 多租户RLS强制隔离
- 完整的审计日志系统  
- 分布式任务调度
- 生产级监控和告警

对于个人使用，这些功能通常不是必需的。

### Q: 进程内执行安全吗？
A: 进程内执行模式通过以下方式保证安全：
1. 文件访问限制在指定工作目录
2. 子进程资源限制（CPU/内存）
3. 网络访问控制
4. 超时和步数限制

对于高安全要求场景，建议使用 Docker 沙箱模式。

### Q: 如何从完整版迁移到Lite版？
A: 数据迁移需要：
1. 导出完整版的任务数据
2. 导入到Lite版的SQLite数据库
3. 调整配置使用新的环境变量格式

建议在新环境中部署Lite版，而非直接迁移。

### Q: 性能相比完整版如何？
A: 对于单机部署，Lite版性能通常更好：
- 无跨进程通信开销
- SQLite对于单用户场景足够快
- 内存队列比网络队列延迟更低

分布式场景下完整版更有优势。

## 📊 技术架构

```
简化版架构 (Lite):
┌─────────────────────────────────────────┐
│          FastAPI 单进程应用              │
├─────────────────────────────────────────┤
│ • HTTP API + WebSocket                   │
│ • 同步任务执行                           │
│ • SQLite数据库                           │
│ • 内存队列系统                           │
│ • 进程内执行引擎                         │
│ • 静态前端服务（可选）                   │
└─────────────────────────────────────────┘

对比完整版架构:
┌─────────┬─────────┬─────────┬─────────┐
│ Postgres│ Valkey  │ Control │ Worker  │
├─────────┼─────────┼─────────┼─────────┤
│   Web   │ Migrate │ Sandbox │   ...   │
└─────────┴─────────┴─────────┴─────────┘
```

## 🤝 贡献

Lite 版本还在开发中，欢迎贡献：

1. 报告问题：GitHub Issues
2. 提交功能请求
3. 贡献代码
4. 改进文档

## 📄 许可证

Apache-2.0 License，与主项目一致。

## 🙏 致谢

感谢 OpenHands 项目提供的优秀基础，以及所有贡献者和用户的支持。