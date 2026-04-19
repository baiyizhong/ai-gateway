"""
GatewayCallbackHandler — LiteLLM 自定义回调扩展。

扩展 LiteLLM 内置回调逻辑，依次执行：
  1. X-Request-ID 生成与透传（async_pre_call_hook）
  2. System Prompt 注入（async_pre_call_hook，仅 acompletion）
  3. Rerank 响应格式统一（async_post_call_success_hook）
  4. API Key 脱敏结构化日志（async_log_success_event / async_log_failure_event）

通过 config.yaml 中 `litellm_settings.success_callback` /
`failure_callback` 挂载到 LiteLLM Proxy。
"""

import json
import logging
import os
import uuid
from typing import Any, Optional

import asyncpg
import redis.asyncio as aioredis
from litellm.integrations.custom_logger import CustomLogger

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 模块级 Redis 客户端（懒初始化单例）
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
# GatewayCallbackHandler
# ---------------------------------------------------------------------------

class GatewayCallbackHandler(CustomLogger):
    """
    扩展 LiteLLM 回调逻辑：
      1. X-Request-ID 生成与透传
      2. System Prompt 注入（acompletion 调用类型）
      3. Rerank 响应格式统一
      4. API Key 脱敏结构化日志
    """

    def __init__(self) -> None:
        super().__init__()
        # Redis 客户端（模块级单例）
        self._redis = _get_redis()
        # asyncpg 连接池（懒加载，首次使用时初始化）
        self._pool: Optional[asyncpg.Pool] = None

    # ------------------------------------------------------------------
    # 内部：asyncpg 连接池（懒加载）
    # ------------------------------------------------------------------

    async def _get_pool(self) -> asyncpg.Pool:
        """获取（或初始化）asyncpg 连接池。"""
        if self._pool is None:
            dsn = os.environ.get("DATABASE_URL", "")
            self._pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=10)
        return self._pool

    # ------------------------------------------------------------------
    # 路由配置查询（Redis 缓存 + PostgreSQL 回源）
    # ------------------------------------------------------------------

    async def _get_route_config(self, model: str) -> Optional[dict]:
        """
        获取路由扩展配置（system_prompt、timeout_seconds 等）。

        查询顺序：
          1. Redis 缓存 route_config:{model}（TTL 30s）
          2. PostgreSQL route_configs 表
        数据库故障时记录日志并返回 None。
        """
        if not model:
            return None

        cache_key = f"route_config:{model}"

        # 1. 尝试 Redis 缓存
        try:
            cached = await self._redis.get(cache_key)
            if cached is not None:
                return json.loads(cached)
        except Exception as exc:
            logger.error("route_config_cache_read_failed: %s", exc)

        # 2. 查询 PostgreSQL
        try:
            pool = await self._get_pool()
            row = await pool.fetchrow(
                """
                SELECT system_prompt, timeout_seconds, cache_enabled, cache_ttl_seconds
                FROM route_configs
                WHERE model_name = $1
                """,
                model,
            )
        except Exception as exc:
            logger.error("route_config_db_read_failed: %s", exc)
            return None

        if row is None:
            return None

        config = {
            "system_prompt": row["system_prompt"],
            "timeout_seconds": row["timeout_seconds"],
            "cache_enabled": row["cache_enabled"],
            "cache_ttl_seconds": row["cache_ttl_seconds"],
        }

        # 写入 Redis 缓存（TTL 30s）
        try:
            await self._redis.set(cache_key, json.dumps(config), ex=30)
        except Exception as exc:
            logger.warning("route_config_cache_write_failed: %s", exc)

        return config

    # ------------------------------------------------------------------
    # 6.2 + 6.4  async_pre_call_hook
    # ------------------------------------------------------------------

    async def async_pre_call_hook(
        self,
        user_api_key_dict: Any,
        cache: Any,
        data: dict,
        call_type: str,
    ) -> dict:
        """
        请求预处理钩子：
          1. 生成或透传 X-Request-ID
          2. 注入 System Prompt（仅 acompletion）
        """
        # --- 6.2 X-Request-ID 生成与透传 ---
        # 优先使用 Client 传入的 Header 值
        client_request_id = (
            data.get("metadata", {})
            .get("headers", {})
            .get("x-request-id")
        )

        if client_request_id:
            # Client 已提供，写入 metadata
            data.setdefault("metadata", {})["x-request-id"] = client_request_id
        elif not data.get("metadata", {}).get("x-request-id"):
            # 未提供，自动生成
            data.setdefault("metadata", {})["x-request-id"] = str(uuid.uuid4())

        # --- 6.4 System Prompt 注入（仅 acompletion） ---
        if call_type == "acompletion":
            route_config = await self._get_route_config(data.get("model", ""))
            system_prompt = (route_config or {}).get("system_prompt")

            if system_prompt:
                messages = data.get("messages", [])
                system_msg = {"role": "system", "content": system_prompt}

                if messages and messages[0].get("role") == "system":
                    # 替换已有的 system 消息
                    messages[0] = system_msg
                else:
                    # 在首位插入 system 消息
                    data["messages"] = [system_msg] + messages

        return data

    # ------------------------------------------------------------------
    # 6.6  async_post_call_success_hook
    # ------------------------------------------------------------------

    async def async_post_call_success_hook(
        self,
        user_api_key_dict: Any,
        response: Any,
    ) -> Any:
        """
        响应后处理钩子：统一 Rerank 响应格式。
        """
        if hasattr(response, "results"):
            return self._normalize_rerank_response(response)
        return response

    def _normalize_rerank_response(self, response: Any) -> dict:
        """
        将 Cohere 等 Provider 的 Rerank 响应统一为标准格式。

        输出：{"results": [{"index": int, "document": str, "relevance_score": float}]}
        按 relevance_score 降序排列。
        """
        sorted_results = sorted(
            response.results,
            key=lambda r: r.relevance_score,
            reverse=True,
        )
        return {
            "results": [
                {
                    "index": r.index,
                    "document": (
                        r.document.text
                        if hasattr(r.document, "text")
                        else r.document
                    ),
                    "relevance_score": r.relevance_score,
                }
                for r in sorted_results
            ]
        }

    # ------------------------------------------------------------------
    # 6.8  async_log_success_event / async_log_failure_event
    # ------------------------------------------------------------------

    async def async_log_success_event(
        self, kwargs: dict, response_obj: Any, start_time: Any, end_time: Any
    ) -> None:
        """
        成功请求结构化日志（API Key 脱敏）。
        """
        api_key: str = kwargs.get("litellm_params", {}).get("api_key", "") or ""
        api_key_prefix = (api_key[:8] + "****") if len(api_key) > 8 else "****"

        latency_ms = int((end_time - start_time).total_seconds() * 1000)

        usage = getattr(response_obj, "usage", None)
        input_tokens: Optional[int] = None
        output_tokens: Optional[int] = None
        if usage is not None:
            input_tokens = getattr(usage, "prompt_tokens", None)
            output_tokens = getattr(usage, "completion_tokens", None)

        logger.info(
            "request_completed",
            extra={
                "request_id": kwargs.get("metadata", {}).get("x-request-id"),
                "api_key_prefix": api_key_prefix,
                "model": kwargs.get("model"),
                "provider": kwargs.get("custom_llm_provider"),
                "status": 200,
                "latency_ms": latency_ms,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            },
        )

    async def async_log_failure_event(
        self, kwargs: dict, response_obj: Any, start_time: Any, end_time: Any
    ) -> None:
        """
        失败请求结构化日志（API Key 脱敏）。
        """
        api_key: str = kwargs.get("litellm_params", {}).get("api_key", "") or ""
        api_key_prefix = (api_key[:8] + "****") if len(api_key) > 8 else "****"

        latency_ms = int((end_time - start_time).total_seconds() * 1000)

        # 从 exception 中提取状态码，默认 500
        exception = kwargs.get("exception")
        status = 500
        if exception is not None:
            status = getattr(exception, "status_code", 500) or 500

        logger.error(
            "request_failed",
            extra={
                "request_id": kwargs.get("metadata", {}).get("x-request-id"),
                "api_key_prefix": api_key_prefix,
                "model": kwargs.get("model"),
                "provider": kwargs.get("custom_llm_provider"),
                "status": status,
                "latency_ms": latency_ms,
                "error": str(exception) if exception else None,
            },
        )
