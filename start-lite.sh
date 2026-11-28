#!/bin/bash
# FrameMind Lite 启动脚本 (Linux/macOS)

set -e

echo "🚀 FrameMind Lite 轻量级启动脚本"
echo "========================================="

# 检查是否在正确目录
if [ ! -d "control-plane" ]; then
    echo "❌ 请在项目根目录运行此脚本"
    exit 1
fi

# 函数：显示配置状态
show_config_status() {
    echo -e "\n📋 当前配置状态:"
    
    # 检查.env文件
    if [ -f ".env.lite" ]; then
        echo "   ✅ 找到 .env.lite 配置文件"
    elif [ -f ".env" ]; then
        echo "   ⚠️  找到 .env 配置文件（完整版）"
        echo "     建议复制 .env.lite.example 为 .env.lite 进行轻量配置"
    else
        echo "   ❌ 未找到配置文件"
        echo "     请复制 .env.lite.example 为 .env.lite 并编辑配置"
    fi
    
    # 检查前端文件
    if [ -d "static" ]; then
        echo "   ✅ 找到前端静态文件 (static/)"
    else
        echo "   ⚠️  未找到前端静态文件"
        echo "     如需前端界面，请构建前端: npm run build (在 web/ 目录)"
        echo "     然后复制 build 输出到 static/ 目录"
    fi
    
    # 检查Docker
    if command -v docker &> /dev/null; then
        echo "   ✅ Docker 已安装"
    else
        echo "   ⚠️  Docker 未安装或未运行"
        echo "     进程内执行模式不需要Docker"
    fi
}

# 函数：启动服务
start_service() {
    local mode=${1:-"docker"}
    
    echo -e "\n▶️ 启动 FrameMind Lite..."
    
    if [ "$mode" = "docker" ]; then
        echo "   使用 Docker 容器模式"
        
        # 检查Docker
        if ! command -v docker &> /dev/null; then
            echo "❌ Docker 未安装或未运行。请先启动Docker。"
            exit 1
        fi
        
        # 检查Docker Compose
        if ! command -v docker compose &> /dev/null; then
            echo "❌ Docker Compose 未安装或版本太低。"
            exit 1
        fi
        
        # 启动服务
        echo "   启动 Docker 服务..."
        docker compose -f docker-compose-lite.yml up --build
        
    elif [ "$mode" = "native" ]; then
        echo "   使用本地运行模式（需要Python 3.12+）"
        
        # 检查Python
        if ! command -v python3 &> /dev/null; then
            echo "❌ Python 3 未安装"
            exit 1
        fi
        
        python_version=$(python3 --version 2>&1)
        if [[ ! "$python_version" =~ Python\ 3\.1[2-9] ]]; then
            echo "❌ 需要 Python 3.12 或更高版本"
            exit 1
        fi
        echo "   ✅ $python_version"
        
        # 进入目录
        cd control-plane
        
        # 检查虚拟环境
        if [ ! -d ".venv" ]; then
            echo "   创建虚拟环境..."
            python3 -m venv .venv
        fi
        
        # 激活虚拟环境
        if [ -f ".venv/bin/activate" ]; then
            source .venv/bin/activate
        elif [ -f ".venv/Scripts/activate" ]; then
            source .venv/Scripts/activate
        fi
        
        # 安装依赖
        echo "   安装 Python 依赖..."
        pip install -q -r requirements.txt 2>/dev/null || {
            echo "⚠️  pip install 失败，尝试安装核心依赖..."
            pip install -q fastapi uvicorn sqlalchemy aiosqlite pydantic-settings websockets httpx
        }
        
        # 运行应用
        echo "   启动应用..."
        python -m app.simple_main
        
        # 返回原目录
        cd ..
    fi
}

# 函数：停止服务
stop_service() {
    echo -e "\n⏹️ 停止 FrameMind Lite..."
    
    if command -v docker &> /dev/null; then
        docker compose -f docker-compose-lite.yml down 2>/dev/null || true
        echo "   ✅ 服务已停止"
    else
        echo "   ℹ️  Docker未运行"
    fi
}

# 函数：查看日志
show_logs() {
    echo -e "\n📝 查看日志..."
    
    if command -v docker &> /dev/null; then
        docker compose -f docker-compose-lite.yml logs -f
    else
        echo "❌ 无法查看日志，请确保服务正在运行"
    fi
}

# 函数：清理数据
clean_data() {
    echo -e "\n🧹 清理数据（危险！）..."
    read -p "这将删除所有数据，包括任务记录和数据库。确认吗？ (y/N): " confirm
    
    if [ "$confirm" = "y" ] || [ "$confirm" = "Y" ]; then
        echo "   停止并删除容器..."
        docker compose -f docker-compose-lite.yml down -v 2>/dev/null || true
        
        echo "   删除本地数据文件..."
        rm -rf data static 2>/dev/null || true
        
        echo "   ✅ 数据已清理"
    else
        echo "   ❌ 取消清理"
    fi
}

# 函数：初始化配置
init_config() {
    echo -e "\n⚙️ 初始化配置..."
    
    if [ ! -f ".env.lite" ]; then
        cp .env.lite.example .env.lite
        echo "   ✅ 已创建 .env.lite 配置文件"
        echo "     请编辑 .env.lite 文件配置LLM模型等选项"
    else
        echo "   ℹ️  .env.lite 已存在"
    fi
    
    if [ ! -d "static" ] && [ -d "web" ]; then
        echo -e "\n🌐 构建前端（可选）..."
        read -p "是否构建前端？这将需要Node.js和npm (y/N): " build_frontend
        
        if [ "$build_frontend" = "y" ] || [ "$build_frontend" = "Y" ]; then
            echo "   构建前端..."
            cd web
            npm install
            npm run build
            
            # 复制到static目录
            mkdir -p ../static
            cp -r build/* ../static/
            cd ..
            
            echo "   ✅ 前端已构建并复制到 static/ 目录"
        fi
    fi
}

# 函数：显示帮助
show_help() {
    echo -e "\n📖 使用说明:"
    echo "   ./start-lite.sh                   - 显示此帮助信息"
    echo "   ./start-lite.sh start            - 启动服务（Docker模式）"
    echo "   ./start-lite.sh start-native     - 本地运行（需要Python）"
    echo "   ./start-lite.sh stop             - 停止服务"
    echo "   ./start-lite.sh logs             - 查看日志"
    echo "   ./start-lite.sh init             - 初始化配置"
    echo "   ./start-lite.sh status           - 显示配置状态"
    echo "   ./start-lite.sh clean            - 清理所有数据（危险）"
    echo ""
    echo "💡 提示:"
    echo "   1. 首次运行前执行: ./start-lite.sh init"
    echo "   2. 编辑 .env.lite 配置LLM模型等信息"
    echo "   3. 启动: ./start-lite.sh start"
    echo "   4. 访问 http://localhost:8000"
}

# 主逻辑
if [ $# -eq 0 ]; then
    show_config_status
    show_help
    exit 0
fi

action=$1

case $action in
    "start")
        show_config_status
        start_service "docker"
        ;;
    "start-native")
        show_config_status
        start_service "native"
        ;;
    "stop")
        stop_service
        ;;
    "logs")
        show_logs
        ;;
    "init")
        init_config
        show_config_status
        ;;
    "status")
        show_config_status
        ;;
    "clean")
        clean_data
        ;;
    "help")
        show_help
        ;;
    *)
        echo "❌ 未知命令: $action"
        show_help
        exit 1
        ;;
esac