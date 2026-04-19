.PHONY: help dev dev-deps docker-up docker-down docker-build docker-logs test test-unit test-int install

# 默认目标
help:
	@echo ""
	@echo "AI Gateway - 可用命令："
	@echo ""
	@echo "  本地开发（推荐）："
	@echo "    make dev-deps     仅启动 PostgreSQL + Redis 容器（供本地 litellm 连接）"
	@echo "    make dev          本地启动 LiteLLM（连接本地 postgres/redis）"
	@echo "    make install      安装 Python 依赖（uv sync + prisma generate）"
	@echo ""
	@echo "  Docker 完整模式："
	@echo "    make docker-up    启动所有 Docker 服务（litellm + postgres + redis）"
	@echo "    make docker-down  停止所有 Docker 服务"
	@echo "    make docker-build 重新构建 LiteLLM Docker 镜像"
	@echo "    make docker-logs  实时查看 LiteLLM 日志"
	@echo ""
	@echo "  测试："
	@echo "    make test         运行单元 + 集成测试"
	@echo "    make test-unit    仅运行属性测试"
	@echo "    make test-int     仅运行集成测试"
	@echo ""

# ─── 安装依赖 ─────────────────────────────────────────────────────────────────

install:
	uv sync
	uv run prisma generate --schema .venv/lib/python3.13/site-packages/litellm/proxy/schema.prisma

# ─── 本地开发 ────────────────────────────────────────────────────────────────

# 仅启动 postgres + redis，供本地 litellm 连接
dev-deps:
	@echo ">>> 启动 PostgreSQL + Redis 容器..."
	docker compose up -d postgres redis
	@echo ">>> 等待服务就绪..."
	@sleep 8
	@docker compose ps postgres redis

# 本地启动 LiteLLM（从 .env 加载环境变量，连接本地 postgres/redis）
dev:
	@echo ">>> 本地启动 AI Gateway（端口 4000）..."
	@echo ">>> 配置文件：config/config.local.yaml"
	@echo ">>> 确保已运行：make dev-deps"
	@echo ""
	uv run litellm --config config/config.local.yaml --port 4000

# ─── Docker 完整模式 ──────────────────────────────────────────────────────────

docker-build:
	docker compose build litellm

docker-up:
	@echo ">>> 启动 Docker 服务（litellm + postgres + redis）..."
	docker compose up -d postgres redis
	@sleep 8
	docker compose up -d litellm
	@echo ">>> 查看日志：make docker-logs"

docker-up-full:
	@echo ">>> 启动完整服务（含 Prometheus + Grafana）..."
	docker compose up -d

docker-down:
	docker compose down

docker-logs:
	docker compose logs litellm -f --tail=50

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
