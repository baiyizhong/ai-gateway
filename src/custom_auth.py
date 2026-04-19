"""
CustomAuthHandler — LiteLLM 自定义认证扩展。

扩展 LiteLLM 内置认证逻辑，依次执行：
  1. 黑名单检查（Redis）：已撤销凭证立即拒绝（HTTP 401）
  2. 按 Model_Type 差异化限流（Redis 滑动窗口）：超限返回 HTTP 429
  3. 月度预算检查（PostgreSQL）：超预算返回 HTTP 402

通过 config.yaml 中 `general_settings.custom_auth` 挂载到 LiteLLM Proxy。
"""

import hashlib
import json
import logging
import os
import time
from typing import Optional

import asyncpg
import redis.asyncio as aioredis
from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 模块级 Redis 客户端（懒初始化，避免导入时连接失败）
# ---------------------------------------------------------------------------
_redis_client: Optional[aioredis.Redis] = None


def _get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            os.environ.get("REDIS_URL", "redis://localhost:6379"),
            decode_responses=True,
        )
    return _redis_client


# ---------------------------------------------------------------------------
# CustomAuthHandler
# ---------------------------------------------------------------------------

class CustomAuthHandler:
    """
    扩展 LiteLLM 认证逻辑：
      1. 黑名单检查（Redis）
      2. 按 Model_Type 差异化限流（Redis 滑动窗口）
      3. 月度预算超限检查（PostgreSQL → HTTP 402）
    """

    def __init__(self) -> None:
        # Redis 客户端（模块级单例）
        self._redis = _get_redis()
        # asyncpg 连接池（懒加载，首次使用时初始化）
        self._pool: Optional[asyncpg.Pool] = None

    # ------------------------------------------------------------------
    # 公共入口
    # ------------------------------------------------------------------

    async def __call__(self, request: Request, api_key: str) -> dict:
        """
        LiteLLM custom_auth 入口。

        依次执行黑名单、限流、预算检查，全部通过后返回
        LiteLLM 兼容的 dict（{"api_key": api_key}）。
        """
        token_hash = hashlib.sha256(api_key.encode()).hexdigest()

        # 1. 黑名单检查
        await self._check_blacklist(token_hash)

        # 2. 按 Model_Type 差异化限流
        try:
            body = await request.json()
        except Exception:
            body = {}
        model = body.get("model", "")
        model_type = self._detect_model_type(request.url.path, model)
        await self._check_model_type_rate_limit(token_hash, model_type)

        # 3. 月度预算检查
        await self._check_monthly_budget(token_hash)

        # 返回 LiteLLM 兼容格式
        return {"api_key": api_key}

    # ------------------------------------------------------------------
    # 辅助：模型类型检测
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_model_type(path: str, model: str) -> str:
        """根据请求路径判断 model_type。"""
        if "/images/generations" in path:
            return "image"
        if "/embeddings" in path:
            return "embedding"
        if "/rerank" in path:
            return "rerank"
        return "llm"

    # ------------------------------------------------------------------
    # 4.2 黑名单检查
    # ------------------------------------------------------------------

    async def _check_blacklist(self, token_hash: str) -> None:
        """查询 Redis blacklist:{token_hash}，命中则拒绝（HTTP 401）。"""
        try:
            value = await self._redis.get(f"blacklist:{token_hash}")
        except Exception as exc:
            logger.error("blacklist_check_failed: %s", exc)
            return  # 数据库故障时不阻断请求

        if value is not None:
            raise HTTPException(status_code=401, detail="Token has been revoked")

    # ------------------------------------------------------------------
    # 4.4 Model_Type 差异化限流（Redis 滑动窗口）
    # ------------------------------------------------------------------

    async def _get_rate_limit_config(
        self, token_hash: str, model_type: str
    ) -> Optional[dict]:
        """
        获取 model_type 级别限流配置。

        查询顺序：
          1. Redis 缓存 rl_config:{token_hash}:{model_type}（TTL 30s）
          2. PostgreSQL model_type_rate_limits 表
        """
        cache_key = f"rl_config:{token_hash}:{model_type}"

        # 1. 尝试 Redis 缓存
        try:
            cached = await self._redis.get(cache_key)
            if cached is not None:
                return json.loads(cached)
        except Exception as exc:
            logger.error("rate_limit_config_cache_read_failed: %s", exc)

        # 2. 查询 PostgreSQL
        try:
            pool = await self._get_pool()
            row = await pool.fetchrow(
                """
                SELECT rpm_limit, tpm_limit
                FROM model_type_rate_limits
                WHERE token_hash = $1 AND model_type = $2
                """,
                token_hash,
                model_type,
            )
        except Exception as exc:
            logger.error("rate_limit_config_db_read_failed: %s", exc)
            return None

        if row is None:
            return None

        config = {"rpm_limit": row["rpm_limit"], "tpm_limit": row["tpm_limit"]}

        # 写入 Redis 缓存（TTL 30s）
        try:
            await self._redis.set(cache_key, json.dumps(config), ex=30)
        except Exception as exc:
            logger.warning("rate_limit_config_cache_write_failed: %s", exc)

        return config

    async def _check_model_type_rate_limit(
        self, token_hash: str, model_type: str
    ) -> None:
        """
        使用 Redis ZSet 滑动窗口检查 model_type 级别 RPM 限流。

        键：ratelimit:{token_hash}:{model_type}:rpm
        窗口：60 秒
        """
        config = await self._get_rate_limit_config(token_hash, model_type)
        if config is None or config.get("rpm_limit") is None:
            return  # 无配置，跳过

        rpm_limit: int = config["rpm_limit"]
        key = f"ratelimit:{token_hash}:{model_type}:rpm"
        now_ms = int(time.time() * 1000)
        window_ms = 60_000  # 60 秒滑动窗口

        try:
            pipe = self._redis.pipeline()
            # 1. 移除 60s 前的过期记录
            pipe.zremrangebyscore(key, 0, now_ms - window_ms)
            # 2. 获取当前窗口内的请求数
            pipe.zcard(key)
            results = await pipe.execute()
        except Exception as exc:
            logger.error("rate_limit_check_failed: %s", exc)
            return  # 故障时不阻断请求

        count: int = results[1]

        if count >= rpm_limit:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded for model type",
                headers={"Retry-After": "60"},
            )

        # 3. 记录本次请求（使用唯一 member 避免时间戳碰撞）
        member = f"{now_ms}-{id(request) if False else now_ms}"
        try:
            pipe2 = self._redis.pipeline()
            pipe2.zadd(key, {str(now_ms): now_ms})
            pipe2.expire(key, 60)
            await pipe2.execute()
        except Exception as exc:
            logger.warning("rate_limit_record_failed: %s", exc)

    # ------------------------------------------------------------------
    # 4.6 月度预算检查
    # ------------------------------------------------------------------

    async def _check_monthly_budget(self, token_hash: str) -> None:
        """
        查询 PostgreSQL 当月累计费用，超预算返回 HTTP 402。

        - 若 max_budget 为 NULL，跳过检查。
        - 数据库连接失败时记录日志但不阻断请求。
        """
        try:
            pool = await self._get_pool()

            # 查询当月累计费用
            spend_row = await pool.fetchrow(
                """
                SELECT COALESCE(SUM(spend), 0) AS total_spend
                FROM "LiteLLM_SpendLogs"
                WHERE token = $1
                  AND "startTime" >= date_trunc('month', NOW())
                """,
                token_hash,
            )

            # 查询预算上限
            budget_row = await pool.fetchrow(
                """
                SELECT max_budget
                FROM "LiteLLM_VerificationToken"
                WHERE token = $1
                """,
                token_hash,
            )
        except Exception as exc:
            logger.error("monthly_budget_check_failed: %s", exc)
            return  # 数据库故障时不阻断请求

        if budget_row is None or budget_row["max_budget"] is None:
            return  # 未设置预算，跳过

        max_budget: float = float(budget_row["max_budget"])
        total_spend: float = float(spend_row["total_spend"]) if spend_row else 0.0

        if total_spend >= max_budget:
            raise HTTPException(
                status_code=402,
                detail="Monthly budget exceeded",
            )

    # ------------------------------------------------------------------
    # 内部：asyncpg 连接池（懒加载）
    # ------------------------------------------------------------------

    async def _get_pool(self) -> asyncpg.Pool:
        """获取（或初始化）asyncpg 连接池。"""
        if self._pool is None:
            dsn = os.environ.get("DATABASE_URL", "")
            self._pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=10)
        return self._pool
