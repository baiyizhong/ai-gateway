"""
集成测试 — 限流逻辑
"""

import hashlib
import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# 1. test_rate_limit_allows_under_limit
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rate_limit_allows_under_limit(mock_redis):
    """请求数 < rpm_limit → 不抛异常"""
    from src.auth import _check_rate_limit

    token_hash = hashlib.sha256(b"test-key").hexdigest()

    # pipeline 返回：当前 5 个请求 < 10
    pipe = AsyncMock()
    pipe.zremrangebyscore = MagicMock(return_value=pipe)
    pipe.zcard = MagicMock(return_value=pipe)
    pipe.zadd = MagicMock(return_value=pipe)
    pipe.expire = MagicMock(return_value=pipe)
    pipe.execute = AsyncMock(return_value=[0, 5])
    mock_redis.pipeline = MagicMock(return_value=pipe)

    # 无限流配置
    mock_redis.get.return_value = None

    with patch("src.config._redis", mock_redis):
        # 无配置时不抛异常
        await _check_rate_limit(token_hash, "llm")


# ---------------------------------------------------------------------------
# 2. test_rate_limit_blocks_over_limit
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rate_limit_blocks_over_limit(mock_redis):
    """请求数 >= rpm_limit → HTTPException(429)"""
    from src.auth import _check_rate_limit

    token_hash = hashlib.sha256(b"test-key").hexdigest()

    # pipeline 返回：当前 10 个请求 >= rpm_limit=10
    pipe = AsyncMock()
    pipe.zremrangebyscore = MagicMock(return_value=pipe)
    pipe.zcard = MagicMock(return_value=pipe)
    pipe.zadd = MagicMock(return_value=pipe)
    pipe.expire = MagicMock(return_value=pipe)
    pipe.execute = AsyncMock(return_value=[0, 10])
    mock_redis.pipeline = MagicMock(return_value=pipe)

    # 有限流配置
    mock_redis.get.return_value = '{"rpm_limit": 10}'

    with patch("src.config._redis", mock_redis):
        with pytest.raises(HTTPException) as exc_info:
            await _check_rate_limit(token_hash, "llm")

    assert exc_info.value.status_code == 429


# ---------------------------------------------------------------------------
# 3. test_rate_limit_headers_on_429
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rate_limit_headers_on_429(mock_redis):
    """超限时响应 Header 包含 X-RateLimit-Limit、X-RateLimit-Remaining、X-RateLimit-Reset"""
    from src.auth import _check_rate_limit

    token_hash = hashlib.sha256(b"test-key").hexdigest()

    pipe = AsyncMock()
    pipe.zremrangebyscore = MagicMock(return_value=pipe)
    pipe.zcard = MagicMock(return_value=pipe)
    pipe.execute = AsyncMock(return_value=[0, 5])
    mock_redis.pipeline = MagicMock(return_value=pipe)

    mock_redis.get.return_value = '{"rpm_limit": 5}'

    with patch("src.auth._get_redis", return_value=mock_redis):
        with pytest.raises(HTTPException) as exc_info:
            await _check_rate_limit(token_hash, "llm")

    exc = exc_info.value
    assert exc.status_code == 429
    assert exc.headers.get("X-RateLimit-Limit") == "5"
    assert exc.headers.get("X-RateLimit-Remaining") == "0"
    assert "X-RateLimit-Reset" in exc.headers
    assert "Retry-After" in exc.headers


# ---------------------------------------------------------------------------
# 4. test_blacklist_ttl_set_on_add
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_blacklist_ttl_set_on_add(mock_redis):
    """加入黑名单时 Redis set 应携带 ex 参数（TTL）"""
    from src.auth import add_to_blacklist

    with patch("src.auth._get_redis", return_value=mock_redis):
        await add_to_blacklist("abc123", reason="test")

    mock_redis.set.assert_called_once()
    call_kwargs = mock_redis.set.call_args
    # 验证 ex 参数存在且为正整数
    ex_value = call_kwargs.kwargs.get("ex") or (call_kwargs.args[2] if len(call_kwargs.args) > 2 else None)
    assert ex_value is not None and ex_value > 0
