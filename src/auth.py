"""
认证中间件 — 统一认证入口。

支持：
1. Master Key 直接通过
2. JWT Token 认证（动态 API Key）
3. API Key 黑名单检查（Redis）
4. 限流检查（Redis 滑动窗口），返回 X-RateLimit-* Header
"""

import hashlib
import json
import logging
import os
import time
from typing import Optional

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)


def _get_redis():
    """获取 Redis 客户端（统一使用 config.py 的单例）。"""
    from src.config import get_redis
    return get_redis()


# ---------------------------------------------------------------------------
# 认证入口
# ---------------------------------------------------------------------------

async def authenticate(request: Request) -> str:
    """
    统一认证入口。

    Returns:
        api_key: 认证通过的 API Key 或 JWT Token

    Raises:
        HTTPException: 认证失败（401）、限流（429）、预算超限（402）
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = auth_header[len("Bearer "):]
    if not token:
        raise HTTPException(status_code=401, detail="Empty token")

    master_key = os.environ.get("LITELLM_MASTER_KEY", "")

    # Master Key 直接通过
    if token == master_key:
        return token

    # 尝试 JWT 认证
    jwt_info = await _verify_jwt(token)
    if jwt_info:
        # JWT 认证成功，进行限流检查
        user_id = jwt_info.get("user_id", "unknown")
        channel = jwt_info.get("channel", "api")
        model_type = _detect_model_type(request.url.path)

        # 使用 user_id + channel 作为限流 key
        rate_limit_key = f"{user_id}:{channel}"
        await _check_rate_limit(rate_limit_key, model_type, jwt_info.get("rate_limits"))

        return token

    # 传统 API Key 认证
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    await _check_blacklist(token_hash)

    model_type = _detect_model_type(request.url.path)
    await _check_rate_limit(token_hash, model_type)

    return token


async def _verify_jwt(token: str) -> Optional[dict]:
    """验证 JWT Token。"""
    from src.jwt_auth import verify_jwt_token
    return await verify_jwt_token(token)


def _detect_model_type(path: str) -> str:
    """根据请求路径判断 model_type。"""
    if "/images/generations" in path:
        return "image"
    if "/embeddings" in path:
        return "embedding"
    if "/rerank" in path:
        return "rerank"
    return "llm"


# ---------------------------------------------------------------------------
# 黑名单检查
# ---------------------------------------------------------------------------

async def _check_blacklist(token_hash: str) -> None:
    """检查黑名单。"""
    redis = _get_redis()
    try:
        value = await redis.get(f"blacklist:{token_hash}")
        if value:
            raise HTTPException(status_code=401, detail="Token has been revoked")
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"blacklist_check_failed: {exc}")


# ---------------------------------------------------------------------------
# 限流检查（滑动窗口）
# ---------------------------------------------------------------------------

async def _check_rate_limit(
    token_hash: str,
    model_type: str,
    jwt_rate_limits: Optional[dict] = None,
) -> None:
    """
    检查限流（Redis 滑动窗口）。

    超限时抛出 HTTPException(429)，Header 包含：
      - Retry-After: 60
      - X-RateLimit-Limit: <rpm_limit>
      - X-RateLimit-Remaining: 0
      - X-RateLimit-Reset: <unix_timestamp>

    Args:
        token_hash: Token 哈希或 user_id:channel
        model_type: 模型类型（llm, embedding, image, rerank）
        jwt_rate_limits: JWT 中携带的限流配置
    """
    redis = _get_redis()

    # 优先使用 JWT 中的限流配置
    if jwt_rate_limits and model_type in jwt_rate_limits:
        rpm_limit = jwt_rate_limits[model_type]
        config = {"rpm_limit": rpm_limit}
    else:
        config = await _get_rate_limit_config(token_hash, model_type)

    if not config or not config.get("rpm_limit"):
        return

    rpm_limit = config["rpm_limit"]
    key = f"ratelimit:{token_hash}:{model_type}:rpm"
    now_ms = int(time.time() * 1000)
    window_ms = 60_000
    reset_ts = int(time.time()) + 60

    try:
        # 滑动窗口：清理过期记录 + 计数
        pipe = redis.pipeline()
        pipe.zremrangebyscore(key, 0, now_ms - window_ms)
        pipe.zcard(key)
        results = await pipe.execute()

        count = results[1]
        if count >= rpm_limit:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded",
                headers={
                    "Retry-After": "60",
                    "X-RateLimit-Limit": str(rpm_limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(reset_ts),
                },
            )

        # 记录本次请求
        pipe2 = redis.pipeline()
        pipe2.zadd(key, {str(now_ms): now_ms})
        pipe2.expire(key, 60)
        await pipe2.execute()

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"rate_limit_check_failed: {exc}")


async def _get_rate_limit_config(token_hash: str, model_type: str) -> Optional[dict]:
    """获取限流配置（Redis 缓存）。"""
    redis = _get_redis()
    cache_key = f"rl_config:{token_hash}:{model_type}"

    try:
        cached = await redis.get(cache_key)
        if cached:
            return json.loads(cached)
    except Exception as exc:
        logger.error(f"rate_limit_config_read_failed: {exc}")

    return None


# ---------------------------------------------------------------------------
# 黑名单管理
# ---------------------------------------------------------------------------

async def add_to_blacklist(
    token_hash: str,
    reason: Optional[str] = None,
    ttl_seconds: Optional[int] = None,
) -> None:
    """
    将 token 加入黑名单。

    Args:
        token_hash: SHA-256 哈希后的 token
        reason: 撤销原因
        ttl_seconds: 黑名单 TTL（秒）。若为 None 则默认保留 30 天，
                     凭证自然过期后自动清除（需求 2.9）。
    """
    redis = _get_redis()
    data = json.dumps({"reason": reason, "revoked_at": time.time()})
    # 默认 TTL 30 天，防止黑名单无限增长（需求 2.9）
    effective_ttl = ttl_seconds if ttl_seconds is not None else 30 * 24 * 3600
    await redis.set(f"blacklist:{token_hash}", data, ex=effective_ttl)


async def remove_from_blacklist(token_hash: str) -> None:
    """从黑名单移除 token。"""
    redis = _get_redis()
    await redis.delete(f"blacklist:{token_hash}")


async def is_blacklisted(token_hash: str) -> bool:
    """检查 token 是否在黑名单中。"""
    redis = _get_redis()
    value = await redis.get(f"blacklist:{token_hash}")
    return value is not None


# ---------------------------------------------------------------------------
# 限流配置管理
# ---------------------------------------------------------------------------

async def set_rate_limit_config(token_hash: str, model_type: str, rpm_limit: int) -> None:
    """设置限流配置（TTL 1 天）。"""
    redis = _get_redis()
    cache_key = f"rl_config:{token_hash}:{model_type}"
    config = {"rpm_limit": rpm_limit}
    await redis.set(cache_key, json.dumps(config), ex=86400)
