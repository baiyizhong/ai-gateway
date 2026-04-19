"""
配置管理 — 模型动态配置存储在 Redis 中。

模型配置格式（Redis key: "model:{model_name}"）：
{
    "model_name": "GLM-5",
    "provider": "openai",
    "model_id": "GLM-5",
    "api_key_env": "EDGEFN_API_KEY",
    "api_base": "https://api.edgefn.net/v1",
    "weight": 1,
    "enabled": true
}
"""

import json
import logging
import os
from typing import Any, Optional

import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

# 全局 Redis 客户端
_redis: Optional[aioredis.Redis] = None


def get_redis() -> aioredis.Redis:
    """获取 Redis 客户端单例。"""
    global _redis
    if _redis is None:
        redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379")
        _redis = aioredis.from_url(redis_url, decode_responses=True)
    return _redis


async def init_redis() -> None:
    """初始化 Redis 并加载默认模型配置。"""
    global _redis
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379")
    _redis = aioredis.from_url(redis_url, decode_responses=True)

    # 加载默认模型配置
    await _load_default_models()


async def close_redis() -> None:
    """关闭 Redis 连接。"""
    global _redis
    if _redis:
        await _redis.aclose()
        _redis = None


# ---------------------------------------------------------------------------
# 默认模型配置
# ---------------------------------------------------------------------------

DEFAULT_MODELS = [
    # GLM-5（Z.ai / EdgeFN）
    {
        "model_name": "GLM-5",
        "provider": "openai",
        "model_id": "GLM-5",
        "api_key_env": "EDGEFN_API_KEY",
        "api_base": "https://api.edgefn.net/v1",
        "weight": 1,
        "enabled": True,
    },
    # GLM-4.5V（多模态）
    {
        "model_name": "GLM-4.5V",
        "provider": "openai",
        "model_id": "GLM-4.5V",
        "api_key_env": "EDGEFN_API_KEY",
        "api_base": "https://api.edgefn.net/v1",
        "weight": 1,
        "enabled": True,
    },
    # GPT-4o
    {
        "model_name": "gpt-4o",
        "provider": "openai",
        "model_id": "gpt-4o",
        "api_key_env": "OPENAI_API_KEY_1",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    # GPT-4o 第二个 key（轮询）
    {
        "model_name": "gpt-4o",
        "provider": "openai",
        "model_id": "gpt-4o",
        "api_key_env": "OPENAI_API_KEY_2",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    # Claude
    {
        "model_name": "claude-3-5-sonnet",
        "provider": "anthropic",
        "model_id": "claude-3-5-sonnet-20241022",
        "api_key_env": "ANTHROPIC_API_KEY",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    # Gemini
    {
        "model_name": "gemini-1.5-pro",
        "provider": "gemini",
        "model_id": "gemini-1.5-pro",
        "api_key_env": "GEMINI_API_KEY",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    # DALL-E 3
    {
        "model_name": "dall-e-3",
        "provider": "openai",
        "model_id": "dall-e-3",
        "api_key_env": "OPENAI_API_KEY_1",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    # Embeddings
    {
        "model_name": "text-embedding-3-small",
        "provider": "openai",
        "model_id": "text-embedding-3-small",
        "api_key_env": "OPENAI_API_KEY_1",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    {
        "model_name": "text-embedding-3-large",
        "provider": "openai",
        "model_id": "text-embedding-3-large",
        "api_key_env": "OPENAI_API_KEY_1",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
    # Rerank
    {
        "model_name": "rerank-english-v3.0",
        "provider": "cohere",
        "model_id": "rerank-english-v3.0",
        "api_key_env": "COHERE_API_KEY",
        "api_base": None,
        "weight": 1,
        "enabled": True,
    },
]


async def _load_default_models() -> None:
    """加载默认模型配置到 Redis（仅当 key 不存在时）。"""
    redis = get_redis()

    for model in DEFAULT_MODELS:
        key = f"model:{model['model_name']}:{model['api_key_env']}"
        exists = await redis.exists(key)
        if not exists:
            await redis.set(key, json.dumps(model))


# ---------------------------------------------------------------------------
# 模型配置 CRUD
# ---------------------------------------------------------------------------

async def get_model_config(model_name: str) -> list[dict]:
    """获取指定模型名称的所有配置（可能有多个 key）。"""
    redis = get_redis()
    keys = await redis.keys(f"model:{model_name}:*")

    configs = []
    for key in keys:
        data = await redis.get(key)
        if data:
            config = json.loads(data)
            if config.get("enabled", True):
                configs.append(config)

    return configs


async def get_all_models() -> list[dict]:
    """获取所有模型配置。"""
    redis = get_redis()
    keys = await redis.keys("model:*")

    configs = []
    seen_names = set()

    for key in keys:
        data = await redis.get(key)
        if data:
            config = json.loads(data)
            if config.get("enabled", True):
                name = config.get("model_name")
                if name not in seen_names:
                    seen_names.add(name)
                    configs.append({"model_name": name, "enabled": True})

    return sorted(configs, key=lambda x: x["model_name"])


async def set_model_config(config: dict) -> None:
    """设置模型配置。"""
    redis = get_redis()
    model_name = config.get("model_name")
    api_key_env = config.get("api_key_env", "default")

    key = f"model:{model_name}:{api_key_env}"
    await redis.set(key, json.dumps(config))


async def delete_model_config(model_name: str, api_key_env: Optional[str] = None) -> int:
    """删除模型配置。"""
    redis = get_redis()

    if api_key_env:
        key = f"model:{model_name}:{api_key_env}"
        return await redis.delete(key)
    else:
        keys = await redis.keys(f"model:{model_name}:*")
        if keys:
            return await redis.delete(*keys)
        return 0


# ---------------------------------------------------------------------------
# LiteLLM Router 配置生成
# ---------------------------------------------------------------------------

def _build_litellm_params(config: dict) -> dict:
    """将存储的配置转换为 LiteLLM 参数格式。"""
    provider = config.get("provider", "openai")
    model_id = config.get("model_id", config.get("model_name"))
    api_key_env = config.get("api_key_env", "")
    api_base = config.get("api_base")
    weight = config.get("weight", 1)

    api_key = os.environ.get(api_key_env, "")

    # 构建 LiteLLM model 格式
    model = f"{provider}/{model_id}"

    params = {
        "model": model,
        "api_key": api_key,
    }

    if api_base:
        params["api_base"] = api_base

    if weight and weight != 1:
        params["weight"] = weight

    return params


async def build_router_model_list() -> list[dict]:
    """构建 LiteLLM Router 所需的 model_list。"""
    redis = get_redis()
    keys = await redis.keys("model:*")

    model_list = []

    for key in keys:
        data = await redis.get(key)
        if not data:
            continue

        config = json.loads(data)
        if not config.get("enabled", True):
            continue

        params = _build_litellm_params(config)
        model_list.append({
            "model_name": config.get("model_name"),
            "litellm_params": params,
        })

    return model_list


# ---------------------------------------------------------------------------
# 路由配置 CRUD（System Prompt、超时、缓存策略）
# ---------------------------------------------------------------------------

_ROUTE_CONFIG_TTL = 30  # Redis 缓存 TTL（秒），需求 10.2


async def get_route_config(model_name: str) -> Optional[dict]:
    """获取路由配置（优先从 Redis 缓存读取）。"""
    redis = get_redis()
    cache_key = f"route_config:{model_name}"
    try:
        cached = await redis.get(cache_key)
        if cached:
            return json.loads(cached)
    except Exception as exc:
        logger.error(f"route_config_read_failed: {exc}")
    return None


async def set_route_config(model_name: str, config: dict) -> None:
    """设置路由配置，同时写入 Redis 缓存。"""
    redis = get_redis()
    cache_key = f"route_config:{model_name}"
    await redis.set(cache_key, json.dumps(config), ex=_ROUTE_CONFIG_TTL)


async def delete_route_config(model_name: str) -> None:
    """删除路由配置缓存。"""
    redis = get_redis()
    await redis.delete(f"route_config:{model_name}")


async def get_all_route_configs() -> list[dict]:
    """获取所有路由配置。"""
    redis = get_redis()
    keys = await redis.keys("route_config:*")
    configs = []
    for key in keys:
        data = await redis.get(key)
        if data:
            configs.append(json.loads(data))
    return configs
