"""
AI Gateway — 基于 LiteLLM SDK + FastAPI 的 AI 模型网关

启动方式：
    uvicorn src.gateway:app --host 0.0.0.0 --port 4000
    或：
    make dev
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from src.config import init_redis, close_redis
from src.router import init_router
from src.routes import (
    chat_router,
    embeddings_router,
    images_router,
    rerank_router,
    models_router,
    admin_router,
    usage_router,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理。"""
    await init_redis()
    await init_router()

    logger.info("AI Gateway started")
    yield

    await close_redis()
    logger.info("AI Gateway stopped")


# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

app = FastAPI(
    title="AI Gateway",
    description="基于 LiteLLM SDK 的 AI 模型网关",
    version="2.0.0",
    lifespan=lifespan,
)

# 注册路由
app.include_router(chat_router)
app.include_router(embeddings_router)
app.include_router(images_router)
app.include_router(rerank_router)
app.include_router(models_router)
app.include_router(admin_router)
app.include_router(usage_router)

# 静态文件服务（用量统计页面）
import os
from fastapi.responses import FileResponse

static_dir = os.path.join(os.path.dirname(__file__), "routes", "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/usage", response_class=FileResponse)
async def usage_page():
    """用量统计页面入口。"""
    return os.path.join(static_dir, "usage.html")


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    """健康检查端点。"""
    from src.config import get_redis

    status = {"status": "healthy", "components": {}}
    http_status = 200

    try:
        redis = get_redis()
        await redis.ping()
        status["components"]["redis"] = "healthy"
    except Exception as exc:
        status["components"]["redis"] = f"unhealthy: {exc}"
        status["status"] = "degraded"
        http_status = 503

    from src.router import get_router
    status["components"]["router"] = "healthy" if get_router() else "not_initialized"

    return JSONResponse(content=status, status_code=http_status)
