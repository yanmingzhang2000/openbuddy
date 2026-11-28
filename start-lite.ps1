#!/usr/bin/env pwsh
# FrameMind Lite 启动脚本 (Windows PowerShell)

$ErrorActionPreference = "Stop"

Write-Host "🚀 FrameMind Lite 轻量级启动脚本" -ForegroundColor Green
Write-Host "=========================================" -ForegroundColor Cyan

# 检查是否在正确目录
if (-not (Test-Path "control-plane")) {
    Write-Error "请在项目根目录运行此脚本"
    exit 1
}

# 函数：显示配置状态
function Show-ConfigStatus {
    Write-Host "`n📋 当前配置状态:" -ForegroundColor Yellow
    
    # 检查.env文件
    if (Test-Path ".env.lite") {
        Write-Host "   ✅ 找到 .env.lite 配置文件" -ForegroundColor Green
    } elseif (Test-Path ".env") {
        Write-Host "   ⚠️  找到 .env 配置文件（完整版）" -ForegroundColor Yellow
        Write-Host "     建议复制 .env.lite.example 为 .env.lite 进行轻量配置" -ForegroundColor Gray
    } else {
        Write-Host "   ❌ 未找到配置文件" -ForegroundColor Red
        Write-Host "     请复制 .env.lite.example 为 .env.lite 并编辑配置" -ForegroundColor Gray
    }
    
    # 检查前端文件
    if (Test-Path "static") {
        Write-Host "   ✅ 找到前端静态文件 (static/)" -ForegroundColor Green
    } else {
        Write-Host "   ⚠️  未找到前端静态文件" -ForegroundColor Yellow
        Write-Host "     如需前端界面，请构建前端: npm run build (在 web/ 目录)" -ForegroundColor Gray
        Write-Host "     然后复制 build 输出到 static/ 目录" -ForegroundColor Gray
    }
    
    # 检查Docker
    try {
        docker --version | Out-Null
        Write-Host "   ✅ Docker 已安装" -ForegroundColor Green
    } catch {
        Write-Host "   ⚠️  Docker 未安装或未运行" -ForegroundColor Yellow
        Write-Host "     进程内执行模式不需要Docker" -ForegroundColor Gray
    }
}

# 函数：启动服务
function Start-Service {
    param(
        [string]$Mode = "docker"
    )
    
    Write-Host "`n▶️ 启动 FrameMind Lite..." -ForegroundColor Green
    
    if ($Mode -eq "docker") {
        Write-Host "   使用 Docker 容器模式" -ForegroundColor Cyan
        
        # 检查Docker
        try {
            docker --version | Out-Null
        } catch {
            Write-Error "Docker 未安装或未运行。请先启动Docker Desktop。"
            exit 1
        }
        
        # 检查Docker Compose
        try {
            docker compose version | Out-Null
        } catch {
            Write-Error "Docker Compose 未安装或版本太低。"
            exit 1
        }
        
        # 启动服务
        Write-Host "   启动 Docker 服务..." -ForegroundColor Cyan
        docker compose -f docker-compose-lite.yml up --build
        
    } elseif ($Mode -eq "native") {
        Write-Host "   使用本地运行模式（需要Python 3.12+）" -ForegroundColor Cyan
        
        # 检查Python
        try {
            $pythonVersion = python --version
            if ($pythonVersion -notmatch "Python 3\.1[2-9]") {
                Write-Error "需要 Python 3.12 或更高版本"
                exit 1
            }
            Write-Host "   ✅ $pythonVersion" -ForegroundColor Green
        } catch {
            Write-Error "Python 未安装"
            exit 1
        }
        
        # 安装依赖
        Write-Host "   安装 Python 依赖..." -ForegroundColor Cyan
        Set-Location "control-plane"
        try {
            pip install -r requirements.txt 2>&1 | Out-Null
        } catch {
            Write-Warning "pip install 失败，尝试安装核心依赖..."
            pip install fastapi uvicorn sqlalchemy aiosqlite pydantic-settings websockets httpx
        }
        
        # 运行应用
        Write-Host "   启动应用..." -ForegroundColor Cyan
        python -m app.simple_main
    }
}

# 函数：停止服务
function Stop-Service {
    Write-Host "`n⏹️ 停止 FrameMind Lite..." -ForegroundColor Yellow
    
    try {
        docker compose -f docker-compose-lite.yml down
        Write-Host "   ✅ 服务已停止" -ForegroundColor Green
    } catch {
        Write-Host "   ℹ️  未找到运行的Docker容器或Docker未运行" -ForegroundColor Gray
    }
}

# 函数：查看日志
function Show-Logs {
    Write-Host "`n📝 查看日志..." -ForegroundColor Cyan
    
    try {
        docker compose -f docker-compose-lite.yml logs -f
    } catch {
        Write-Error "无法查看日志，请确保服务正在运行"
    }
}

# 函数：清理数据
function Clean-Data {
    Write-Host "`n🧹 清理数据（危险！）..." -ForegroundColor Red
    $confirm = Read-Host "这将删除所有数据，包括任务记录和数据库。确认吗？ (y/N)"
    
    if ($confirm -eq "y") {
        Write-Host "   停止并删除容器..." -ForegroundColor Yellow
        docker compose -f docker-compose-lite.yml down -v 2>&1 | Out-Null
        
        Write-Host "   删除本地数据文件..." -ForegroundColor Yellow
        if (Test-Path "data") {
            Remove-Item -Recurse -Force "data" -ErrorAction SilentlyContinue
        }
        if (Test-Path "static") {
            Remove-Item -Recurse -Force "static" -ErrorAction SilentlyContinue
        }
        
        Write-Host "   ✅ 数据已清理" -ForegroundColor Green
    } else {
        Write-Host "   ❌ 取消清理" -ForegroundColor Gray
    }
}

# 函数：初始化配置
function Init-Config {
    Write-Host "`n⚙️ 初始化配置..." -ForegroundColor Cyan
    
    if (-not (Test-Path ".env.lite")) {
        Copy-Item ".env.lite.example" ".env.lite" -Force
        Write-Host "   ✅ 已创建 .env.lite 配置文件" -ForegroundColor Green
        Write-Host "     请编辑 .env.lite 文件配置LLM模型等选项" -ForegroundColor Gray
    } else {
        Write-Host "   ℹ️  .env.lite 已存在" -ForegroundColor Gray
    }
    
    if (-not (Test-Path "static") -and (Test-Path "web")) {
        Write-Host "`n🌐 构建前端（可选）..." -ForegroundColor Cyan
        $buildFrontend = Read-Host "是否构建前端？这将需要Node.js和npm (y/N)"
        
        if ($buildFrontend -eq "y") {
            Write-Host "   构建前端..." -ForegroundColor Cyan
            Set-Location "web"
            npm install
            npm run build
            
            # 复制到static目录
            New-Item -ItemType Directory -Path "../static" -Force | Out-Null
            Copy-Item -Recurse "build/*" "../static/" -Force
            Set-Location ".."
            
            Write-Host "   ✅ 前端已构建并复制到 static/ 目录" -ForegroundColor Green
        }
    }
}

# 函数：显示帮助
function Show-Help {
    Write-Host "`n📖 使用说明:" -ForegroundColor Cyan
    Write-Host "   ./start-lite.ps1                   - 显示此帮助信息" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 start            - 启动服务（Docker模式）" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 start-native     - 本地运行（需要Python）" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 stop             - 停止服务" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 logs             - 查看日志" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 init             - 初始化配置" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 status           - 显示配置状态" -ForegroundColor Gray
    Write-Host "   ./start-lite.ps1 clean            - 清理所有数据（危险）" -ForegroundColor Gray
    Write-Host ""
    Write-Host "💡 提示:" -ForegroundColor Yellow
    Write-Host "   1. 首次运行前执行: ./start-lite.ps1 init" -ForegroundColor Gray
    Write-Host "   2. 编辑 .env.lite 配置LLM模型等信息" -ForegroundColor Gray
    Write-Host "   3. 启动: ./start-lite.ps1 start" -ForegroundColor Gray
    Write-Host "   4. 访问 http://localhost:8000" -ForegroundColor Gray
}

# 主逻辑
if ($args.Count -eq 0) {
    Show-ConfigStatus
    Show-Help
    exit 0
}

$action = $args[0].ToLower()

switch ($action) {
    "start" {
        Show-ConfigStatus
        Start-Service -Mode "docker"
    }
    "start-native" {
        Show-ConfigStatus
        Start-Service -Mode "native"
    }
    "stop" {
        Stop-Service
    }
    "logs" {
        Show-Logs
    }
    "init" {
        Init-Config
        Show-ConfigStatus
    }
    "status" {
        Show-ConfigStatus
    }
    "clean" {
        Clean-Data
    }
    "help" {
        Show-Help
    }
    default {
        Write-Error "未知命令: $action"
        Show-Help
        exit 1
    }
}