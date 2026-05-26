#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
log_ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

cleanup() {
    log_info "正在停止所有服务..."
    [ -n "${BACKEND_PID:-}" ] && kill "$BACKEND_PID" 2>/dev/null && log_ok "后端服务已停止"
    [ -n "${FRONTEND_PID:-}" ] && kill "$FRONTEND_PID" 2>/dev/null && log_ok "前端服务已停止"
    wait 2>/dev/null
    log_ok "所有服务已停止，再见！"
    exit 0
}
trap cleanup SIGINT SIGTERM

echo ""
echo -e "${CYAN}╔══════════════════════════════════════════╗${NC}"
echo -e "${CYAN}║     GraphRAG Studio — 一键启动脚本      ║${NC}"
echo -e "${CYAN}╚══════════════════════════════════════════╝${NC}"
echo ""

# ─── 1. 检查 .env ───────────────────────────────────────────────
log_info "检查后端环境配置..."
if [ ! -f "$BACKEND_DIR/.env" ]; then
    log_error "未找到 backend/.env 文件！"
    log_info "正在从 .env.example 创建 .env（请手动填写 API Key）..."
    cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
    log_warn "请编辑 backend/.env 填写真实 API Key 后重新运行"
    exit 1
fi

if grep -q "your_deepseek_api_key_here" "$BACKEND_DIR/.env" 2>/dev/null; then
    log_warn "backend/.env 中的 DEEPSEEK_API_KEY 仍为占位符，QA 功能将不可用"
fi
log_ok "后端环境配置就绪"

# ─── 2. 后端虚拟环境 & 依赖 ─────────────────────────────────────
log_info "检查后端 Python 虚拟环境..."
if [ ! -d "$BACKEND_DIR/.venv" ]; then
    log_info "创建虚拟环境..."
    cd "$BACKEND_DIR"
    uv venv
    log_ok "虚拟环境创建完成"
fi

if [ ! -f "$BACKEND_DIR/.venv/bin/python" ]; then
    log_error "虚拟环境损坏，请删除 backend/.venv 后重新运行"
    exit 1
fi

BACKEND_PYTHON="$BACKEND_DIR/.venv/bin/python"

log_info "检查后端依赖..."
if ! "$BACKEND_PYTHON" -c "import fastapi" 2>/dev/null; then
    log_info "安装后端依赖（首次安装可能需要几分钟）..."
    cd "$BACKEND_DIR"
    uv pip install -e "."
    log_ok "后端依赖安装完成"
else
    log_ok "后端依赖已就绪"
fi

# ─── 3. 前端依赖 ────────────────────────────────────────────────
log_info "检查前端依赖..."
if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
    log_info "安装前端依赖..."
    cd "$FRONTEND_DIR"
    pnpm install
    pnpm rebuild @tailwindcss/oxide esbuild 2>/dev/null || true
    log_ok "前端依赖安装完成"
else
    log_ok "前端依赖已就绪"
fi

# ─── 4. 检查端口占用 ────────────────────────────────────────────
check_port() {
    lsof -ti:"$1" 2>/dev/null || true
}

BACKEND_PORT=8000
FRONTEND_PORT=5173

if [ -n "$(check_port $BACKEND_PORT)" ]; then
    log_warn "端口 $BACKEND_PORT 已被占用，尝试释放..."
    lsof -ti:"$BACKEND_PORT" | xargs kill -9 2>/dev/null || true
    sleep 1
fi

if [ -n "$(check_port $FRONTEND_PORT)" ]; then
    log_warn "端口 $FRONTEND_PORT 已被占用，尝试释放..."
    lsof -ti:"$FRONTEND_PORT" | xargs kill -9 2>/dev/null || true
    sleep 1
fi

# ─── 5. 启动后端 ────────────────────────────────────────────────
log_info "启动后端 FastAPI 服务 (端口 $BACKEND_PORT)..."
cd "$BACKEND_DIR"
"$BACKEND_DIR/.venv/bin/uvicorn" main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload &
BACKEND_PID=$!
log_ok "后端服务启动中... PID=$BACKEND_PID"

# ─── 6. 启动前端 ────────────────────────────────────────────────
log_info "启动前端 Vite 开发服务器 (端口 $FRONTEND_PORT)..."
cd "$FRONTEND_DIR"
pnpm dev &
FRONTEND_PID=$!
log_ok "前端服务启动中... PID=$FRONTEND_PID"

# ─── 7. 等待服务就绪 ────────────────────────────────────────────
log_info "等待服务就绪..."
MAX_WAIT=30
WAITED=0

while [ $WAITED -lt $MAX_WAIT ]; do
    if curl -s "http://localhost:$BACKEND_PORT/api/v1/health" > /dev/null 2>&1; then
        break
    fi
    sleep 1
    WAITED=$((WAITED + 1))
done

echo ""
echo -e "${GREEN}╔══════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║        🎉 GraphRAG Studio 已启动！      ║${NC}"
echo -e "${GREEN}╚══════════════════════════════════════════╝${NC}"
echo ""
echo -e "  ${CYAN}前端界面${NC}  →  http://localhost:$FRONTEND_PORT"
echo -e "  ${CYAN}后端 API${NC}  →  http://localhost:$BACKEND_PORT"
echo -e "  ${CYAN}API 文档${NC}  →  http://localhost:$BACKEND_PORT/docs"
echo -e "  ${CYAN}健康检查${NC}  →  http://localhost:$BACKEND_PORT/api/v1/health"
echo ""
echo -e "  ${YELLOW}按 Ctrl+C 停止所有服务${NC}"
echo ""

wait
