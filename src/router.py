"""
LiteLLM Router 管理 — 动态更新 Router 配置。

Router 在启动时初始化，支持运行时重新加载模型配置。
"""

import logging
from typing import Optional

import litellm
from litellm import Router

from src.config import build_router_model_list, get_redis

logger = logging.getLogger(__name__)

# 全局 Router 实例
_router: Optional[Router] = None


def get_router() -> Optional[Router]:
    """获取 Router 实例。"""
    return _router


async def init_router() -> Router:
    """初始化 LiteLLM Router。"""
    global _router

    # 初始化 LiteLLM 缓存（Redis）
    import os
    redis_host = os.environ.get("REDIS_HOST", "localhost")
    redis_password = os.environ.get("REDIS_PASSWORD", "")

    from litellm.caching.caching import Cache
    litellm.cache = Cache(
        type="redis",
        host=redis_host,
        port=6379,
        password=redis_password,
        ttl=3600,
        supported_call_types=["acompletion", "aembedding", "aimage_generation"],
    )

    # 构建模型列表
    model_list = await build_router_model_list()

    # 创建 Router
    _router = Router(
        model_list=model_list,
        routing_strategy="simple-shuffle",
        num_retries=3,
        retry_after=5,
        allowed_fails=5,
        cooldown_time=60,
        timeout=30,
        set_verbose=False,
    )

    logger.info(f"Router initialized with {len(model_list)} model configs")
    return _router


async def reload_router() -> Router:
    """重新加载 Router 配置（模型配置更新后调用）。"""
    global _router

    model_list = await build_router_model_list()

    _router = Router(
        model_list=model_list,
        routing_strategy="simple-shuffle",
        num_retries=3,
        retry_after=5,
        allowed_fails=5,
        cooldown_time=60,
        timeout=30,
        set_verbose=False,
    )

    logger.info(f"Router reloaded with {len(model_list)} model configs")
    return _router
