.PHONY: help dev dev-deps docker-up docker-down docker-build docker-logs test test-unit test-int install

# 默认目标
help:
	@echo ""
	@echo "AI Gateway - 可用命令："
	@echo ""
	@echo "  本地开发（推荐）："
	@echo "    make dev-deps     仅启动 PostgreSQL + Redis 容器（供本地 gateway 连接）"
	@echo "    make dev          本地启动 AI Gateway（FastAPI + LiteLLM SDK）"
	@echo "    make install      安装 Python 依赖（uv sync）"
	@echo ""
	@echo "  Docker 完整模式："
	@echo "    make docker-up    启动所有 Docker 服务（gateway + postgres + redis）"
	@echo "    make docker-down  停止所有 Docker 服务"
	@echo "    make docker-build 重新构建 Gateway Docker 镜像"
	@echo "    make docker-logs  实时查看 Gateway 日志"
	@echo ""
	@echo "  测试："
	@echo "    make test         运行单元 + 集成测试"
	@echo "    make test-unit    仅运行属性测试"
	@echo "    make test-int     仅运行集成测试"
	@echo ""

# ─── 安装依赖 ─────────────────────────────────────────────────────────────────

install:
	uv sync

# ─── 本地开发 ────────────────────────────────────────────────────────────────

# 仅启动 postgres + redis，供本地 litellm 连接
dev-deps:
	@echo ">>> 启动 Redis 容器..."
	docker compose up -d redis
	@echo ">>> 等待服务就绪..."
	@sleep 3
	@docker compose ps redis

# 本地启动 AI Gateway（FastAPI + LiteLLM SDK）
dev:
	@echo ">>> 本地启动 AI Gateway（端口 4000）..."
	@echo ">>> 使用 LiteLLM SDK 模式（非 Proxy 服务器）"
	@echo ">>> 确保已运行：make dev-deps"
	@echo ""
	set -a && source .env && set +a && uv run uvicorn src.gateway:app --host 0.0.0.0 --port 4000 --reload

# ─── Docker 完整模式 ──────────────────────────────────────────────────────────

docker-build:
	docker compose build gateway

docker-up:
	@echo ">>> 启动 Docker 服务（gateway + redis）..."
	docker compose up -d redis
	@sleep 3
	docker compose up -d gateway
	@echo ">>> 查看日志：make docker-logs"

docker-down:
	docker compose down

docker-logs:
	docker compose logs gateway -f --tail=50

docker-ps:
	docker compose ps

# ─── 测试 ────────────────────────────────────────────────────────────────────

test:
	uv run pytest tests/unit tests/integration -v

test-unit:
	uv run pytest tests/unit/test_properties.py -v

test-int:
	uv run pytest tests/integration -v

test-e2e:
	GATEWAY_E2E_ENABLED=1 uv run pytest -m e2e tests/e2e/ -v
