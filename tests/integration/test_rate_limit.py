"""
集成测试 — 限流逻辑

测试场景：
1. 请求数 < rpm_limit → 不抛异常
2. 请求数 >= rpm_limit → HTTPException(429) 含 Retry-After Header
3. 无限流配置 → 不抛异常
4. 不同 model_type 的限流计数独立
"""

import hashlib
import sys
import os
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# 辅助：构造限流配置 fetchrow 返回值
# ---------------------------------------------------------------------------

def _make_rate_limit_row(rpm_limit: int):
    row = MagicMock()
    row.__getitem__ = MagicMock(
        side_effect=lambda k: rpm_limit if k == "rpm_limit" else None
    )
    return row


# ---------------------------------------------------------------------------
# 1. test_rate_limit_allows_under_limit
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rate_limit_allows_under_limit(auth_handler, mock_redis, mock_pg_pool):
    """请求数 < rpm_limit → 不抛异常"""
    token_hash = hashlib.sha256(b"test-key").hexdigest()
    model_type = "llm"
    rpm_limit = 10

    # 无 Redis 缓存，从 DB 读取限流配置
    mock_redis.get.return_value = None
    mock_pg_pool.fetchrow.return_value = _make_rate_limit_row(rpm_limit)

    # pipeline 返回：[removed_count, current_count]，当前 5 个请求 < 10
    pipe = mock_redis.pipeline.return_value
    pipe.execute = AsyncMock(return_value=[0, 5])

    # 不应抛出异常
    await auth_handler._check_model_type_rate_limit(token_hash, model_type)


# ---------------------------------------------------------------------------
# 2. test_rate_limit_blocks_over_limit
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rate_limit_blocks_over_limit(auth_handler, mock_redis, mock_pg_pool):
    """请求数 >= rpm_limit → HTTPException(429) 含 Retry-After Header"""
    token_hash = hashlib.sha256(b"test-key").hexdigest()
    model_type = "llm"
    rpm_limit = 10

    # 无 Redis 缓存，从 DB 读取限流配置
    mock_redis.get.return_value = None
    mock_pg_pool.fetchrow.return_value = _make_rate_limit_row(rpm_limit)

    # pipeline 返回：当前 10 个请求 >= rpm_limit=10
    pipe = mock_redis.pipeline.return_value
    pipe.execute = AsyncMock(return_value=[0, 10])

    with pytest.raises(HTTPException) as exc_info:
        await auth_handler._check_model_type_rate_limit(token_hash, model_type)

    assert exc_info.value.status_code == 429
    assert "Retry-After" in exc_info.value.headers
    assert exc_info.value.headers["Retry-After"] == "60"


# ---------------------------------------------------------------------------
# 3. test_rate_limit_skipped_when_no_config
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rate_limit_skipped_when_no_config(auth_handler, mock_redis, mock_pg_pool):
    """无限流配置 → 不抛异常"""
    token_hash = hashlib.sha256(b"test-key").hexdigest()
    model_type = "llm"

    # 无 Redis 缓存，DB 也无配置
    mock_redis.get.return_value = None
    mock_pg_pool.fetchrow.return_value = None

    # 不应抛出异常，pipeline 不应被调用
    await auth_handler._check_model_type_rate_limit(token_hash, model_type)

    # pipeline 不应被调用（无配置时直接返回）
    mock_redis.pipeline.assert_not_called()


# ---------------------------------------------------------------------------
# 4. test_model_type_rate_limit_independent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_model_type_rate_limit_independent(auth_handler, mock_redis, mock_pg_pool):
    """不同 model_type 的限流计数独立"""
    token_hash = hashlib.sha256(b"test-key").hexdigest()
    rpm_limit = 5

    # 两种 model_type 都有限流配置
    mock_redis.get.return_value = None
    mock_pg_pool.fetchrow.return_value = _make_rate_limit_row(rpm_limit)

    # llm: 3 个请求（未超限）
    pipe_llm = AsyncMock()
    pipe_llm.zremrangebyscore = MagicMock(return_value=pipe_llm)
    pipe_llm.zcard = MagicMock(return_value=pipe_llm)
    pipe_llm.zadd = MagicMock(return_value=pipe_llm)
    pipe_llm.expire = MagicMock(return_value=pipe_llm)
    pipe_llm.execute = AsyncMock(return_value=[0, 3])

    mock_redis.pipeline.return_value = pipe_llm

    # llm 不超限，不抛异常
    await auth_handler._check_model_type_rate_limit(token_hash, "llm")

    # embedding: 6 个请求（超限）
    pipe_embedding = AsyncMock()
    pipe_embedding.zremrangebyscore = MagicMock(return_value=pipe_embedding)
    pipe_embedding.zcard = MagicMock(return_value=pipe_embedding)
    pipe_embedding.zadd = MagicMock(return_value=pipe_embedding)
    pipe_embedding.expire = MagicMock(return_value=pipe_embedding)
    pipe_embedding.execute = AsyncMock(return_value=[0, 6])

    mock_redis.pipeline.return_value = pipe_embedding

    # embedding 超限，抛 429
    with pytest.raises(HTTPException) as exc_info:
        await auth_handler._check_model_type_rate_limit(token_hash, "embedding")

    assert exc_info.value.status_code == 429
