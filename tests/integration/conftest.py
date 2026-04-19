"""
集成测试 fixtures — AI 网关
"""

import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# mock_redis
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_redis():
    """AsyncMock Redis 客户端。"""
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock(return_value=True)
    redis.delete = AsyncMock(return_value=1)
    redis.ping = AsyncMock(return_value=True)
    redis.keys = AsyncMock(return_value=[])

    # pipeline mock
    pipe = AsyncMock()
    pipe.zremrangebyscore = MagicMock(return_value=pipe)
    pipe.zcard = MagicMock(return_value=pipe)
    pipe.zadd = MagicMock(return_value=pipe)
    pipe.expire = MagicMock(return_value=pipe)
    pipe.execute = AsyncMock(return_value=[0, 0])
    redis.pipeline = MagicMock(return_value=pipe)

    return redis


# ---------------------------------------------------------------------------
# auth 测试
# ---------------------------------------------------------------------------

@pytest.fixture
def auth_client(mock_redis, monkeypatch):
    """测试客户端（mock Redis 和 Router，无需真实服务）。"""
    monkeypatch.setenv("LITELLM_MASTER_KEY", "test-master-key")

    async def _noop_init_redis():
        import src.config as cfg
        cfg._redis = mock_redis

    async def _noop_init_router():
        pass

    with patch("src.config._redis", mock_redis), \
         patch("src.config.init_redis", _noop_init_redis), \
         patch("src.router.init_router", _noop_init_router):
        from src.gateway import app
        with TestClient(app) as client:
            yield client
