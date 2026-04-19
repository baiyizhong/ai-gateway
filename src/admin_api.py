"""
Admin API 扩展 — 自定义扩展管理端点。

提供以下管理端点（均需 Master Key 鉴权）：
  - POST   /admin/v1/route-configs          创建/更新路由扩展配置
  - GET    /admin/v1/route-configs          查询路由配置列表
  - POST   /admin/v1/blacklist              将凭证加入黑名单
  - DELETE /admin/v1/blacklist/{token_hash} 从黑名单移除
  - PUT    /admin/v1/rate-limits/{token_hash} 配置 Model_Type 级别限流

通过 LiteLLM Proxy 的 `custom_routers` 或直接挂载到 FastAPI app 使用。
"""

import logging
import os
from datetime import datetime, timezone
from typing import List, Optional

import asyncpg
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 模块级连接（懒加载单例）
# ---------------------------------------------------------------------------

_redis_client: Optional[aioredis.Redis] = None
_pg_pool: Optional[asyncpg.Pool] = None


def _get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            os.environ.get("REDIS_URL", "redis://localhost:6379"),
            decode_responses=True,
        )
    return _redis_client


async def _get_pool() -> asyncpg.Pool:
    global _pg_pool
    if _pg_pool is None:
        dsn = os.environ.get("DATABASE_URL", "")
        _pg_pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=10)
    return _pg_pool


# ---------------------------------------------------------------------------
# 8.1  APIRouter 骨架与 Master Key 鉴权
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/admin/v1", tags=["admin"])


async def verify_master_key(authorization: str = Header(...)) -> None:
    """
    Master Key 鉴权依赖函数。

    期望 Header 格式：Authorization: Bearer <master_key>
    与环境变量 LITELLM_MASTER_KEY 比较，不匹配则返回 HTTP 401。
    """
    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid master key")
    token = authorization[len("Bearer "):]
    if token != master_key:
        raise HTTPException(status_code=401, detail="Invalid master key")


# ---------------------------------------------------------------------------
# 8.2  路由配置端点
# ---------------------------------------------------------------------------

class RouteConfigRequest(BaseModel):
    model_name: str
    system_prompt: Optional[str] = None
    timeout_seconds: int = 30
    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600


@router.post("/route-configs", dependencies=[Depends(verify_master_key)])
async def upsert_route_config(body: RouteConfigRequest) -> dict:
    """
    创建或更新路由扩展配置。

    - Upsert route_configs 表（ON CONFLICT (model_name) DO UPDATE SET ...）
    - 使 Redis route_config:{model_name} 缓存失效
    """
    pool = await _get_pool()
    await pool.execute(
        """
        INSERT INTO route_configs
            (model_name, system_prompt, timeout_seconds, cache_enabled, cache_ttl_seconds, updated_at)
        VALUES ($1, $2, $3, $4, $5, NOW())
        ON CONFLICT (model_name) DO UPDATE SET
            system_prompt     = EXCLUDED.system_prompt,
            timeout_seconds   = EXCLUDED.timeout_seconds,
            cache_enabled     = EXCLUDED.cache_enabled,
            cache_ttl_seconds = EXCLUDED.cache_ttl_seconds,
            updated_at        = NOW()
        """,
        body.model_name,
        body.system_prompt,
        body.timeout_seconds,
        body.cache_enabled,
        body.cache_ttl_seconds,
    )

    # 使 Redis 缓存失效
    redis = _get_redis()
    try:
        await redis.delete(f"route_config:{body.model_name}")
    except Exception as exc:
        logger.warning("route_config_cache_invalidate_failed: %s", exc)

    return {"status": "ok", "model_name": body.model_name}


@router.get("/route-configs", dependencies=[Depends(verify_master_key)])
async def list_route_configs() -> List[dict]:
    """查询 route_configs 表所有记录。"""
    pool = await _get_pool()
    rows = await pool.fetch(
        """
        SELECT id, model_name, system_prompt, timeout_seconds,
               cache_enabled, cache_ttl_seconds, updated_at
        FROM route_configs
        ORDER BY model_name
        """
    )
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# 8.3  黑名单管理端点
# ---------------------------------------------------------------------------

class BlacklistRequest(BaseModel):
    token_hash: str
    expires_at: Optional[datetime] = None
    reason: Optional[str] = None


@router.post("/blacklist", dependencies=[Depends(verify_master_key)])
async def add_to_blacklist(body: BlacklistRequest) -> dict:
    """
    将凭证加入黑名单。

    - 写入 token_blacklist 表（ON CONFLICT (token_hash) DO UPDATE SET ...）
    - 写入 Redis blacklist:{token_hash}（若有 expires_at 则计算 TTL，否则不设 TTL）
    """
    pool = await _get_pool()
    await pool.execute(
        """
        INSERT INTO token_blacklist (token_hash, expires_at, reason, revoked_at)
        VALUES ($1, $2, $3, NOW())
        ON CONFLICT (token_hash) DO UPDATE SET
            expires_at = EXCLUDED.expires_at,
            reason     = EXCLUDED.reason,
            revoked_at = NOW()
        """,
        body.token_hash,
        body.expires_at,
        body.reason,
    )

    # 写入 Redis
    redis = _get_redis()
    try:
        if body.expires_at is not None:
            # 计算 TTL（秒），至少 1 秒
            now = datetime.now(tz=timezone.utc)
            expires = body.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            ttl_seconds = max(1, int((expires - now).total_seconds()))
            await redis.set(f"blacklist:{body.token_hash}", "1", ex=ttl_seconds)
        else:
            await redis.set(f"blacklist:{body.token_hash}", "1")
    except Exception as exc:
        logger.warning("blacklist_redis_write_failed: %s", exc)

    return {"status": "ok", "token_hash": body.token_hash}


@router.delete("/blacklist/{token_hash}", dependencies=[Depends(verify_master_key)])
async def remove_from_blacklist(token_hash: str) -> dict:
    """
    从黑名单移除凭证。

    - 从 token_blacklist 表删除
    - 从 Redis 删除 blacklist:{token_hash}
    """
    pool = await _get_pool()
    await pool.execute(
        "DELETE FROM token_blacklist WHERE token_hash = $1",
        token_hash,
    )

    redis = _get_redis()
    try:
        await redis.delete(f"blacklist:{token_hash}")
    except Exception as exc:
        logger.warning("blacklist_redis_delete_failed: %s", exc)

    return {"status": "ok"}


# ---------------------------------------------------------------------------
# 8.4  Model_Type 限流配置端点
# ---------------------------------------------------------------------------

class RateLimitConfig(BaseModel):
    model_type: str  # llm | multimodal | image | embedding | rerank
    rpm_limit: Optional[int] = None
    tpm_limit: Optional[int] = None


@router.put("/rate-limits/{token_hash}", dependencies=[Depends(verify_master_key)])
async def upsert_rate_limits(
    token_hash: str,
    configs: List[RateLimitConfig],
) -> dict:
    """
    配置 Model_Type 级别限流。

    - 对每个配置 upsert model_type_rate_limits 表
    - 使 Redis rl_config:{token_hash}:{model_type} 缓存失效
    """
    pool = await _get_pool()
    redis = _get_redis()

    for cfg in configs:
        await pool.execute(
            """
            INSERT INTO model_type_rate_limits
                (token_hash, model_type, rpm_limit, tpm_limit, updated_at)
            VALUES ($1, $2, $3, $4, NOW())
            ON CONFLICT (token_hash, model_type) DO UPDATE SET
                rpm_limit  = EXCLUDED.rpm_limit,
                tpm_limit  = EXCLUDED.tpm_limit,
                updated_at = NOW()
            """,
            token_hash,
            cfg.model_type,
            cfg.rpm_limit,
            cfg.tpm_limit,
        )

        # 使 Redis 缓存失效
        try:
            await redis.delete(f"rl_config:{token_hash}:{cfg.model_type}")
        except Exception as exc:
            logger.warning("rate_limit_cache_invalidate_failed: %s", exc)

    return {"status": "ok", "updated": len(configs)}
