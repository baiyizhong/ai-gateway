"""
路由模块 — 所有 API 端点。
"""

from src.routes.chat import router as chat_router
from src.routes.embeddings import router as embeddings_router
from src.routes.images import router as images_router
from src.routes.rerank import router as rerank_router
from src.routes.models import router as models_router
from src.routes.admin import router as admin_router
from src.routes.usage import router as usage_router

__all__ = [
    "chat_router",
    "embeddings_router",
    "images_router",
    "rerank_router",
    "models_router",
    "admin_router",
    "usage_router",
]
