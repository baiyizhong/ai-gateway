"""
集成测试 fixtures — AI 网关

提供以下 fixtures：
- mock_redis：AsyncMock，mock redis.asyncio 客户端
- mock_pg_pool：AsyncMock，mock asyncpg 连接池
- auth_handler：CustomAuthHandler 实例，注入 mock 依赖
- callback_handler：GatewayCallbackHandler 实例，注入 mock 依赖
- admin_router：FastAPI TestClient，挂载 admin_api.router
"""

import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.custom_auth import CustomAuthHandler
from src.custom_callbacks import GatewayCallbackHandler
import src.admin_api as admin_api_module


# ---------------------------------------------------------------------------
# mock_redis
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_redis():
    """AsyncMock Redis 客户端，支持 get/set/delete/pipeline 操作。"""
    redis = AsyncMock()

    # 默认返回值
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock(return_value=True)
    redis.delete = AsyncMock(return_value=1)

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
# mock_pg_pool
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_pg_pool():
    """AsyncMock asyncpg 连接池，fetchrow/fetch/execute 返回合理 mock 数据。"""
    pool = AsyncMock()

    # 默认返回 None（无记录）
    pool.fetchrow = AsyncMock(return_value=None)
    pool.fetch = AsyncMock(return_value=[])
    pool.execute = AsyncMock(return_value="INSERT 0 1")

    return pool


# ---------------------------------------------------------------------------
# auth_handler
# ---------------------------------------------------------------------------

@pytest.fixture
def auth_handler(mock_redis, mock_pg_pool):
    """CustomAuthHandler 实例，注入 mock_redis 和 mock_pg_pool。"""
    with patch("src.custom_auth._get_redis", return_value=mock_redis):
        handler = CustomAuthHandler()
    handler._redis = mock_redis
    handler._pool = mock_pg_pool
    return handler


# ---------------------------------------------------------------------------
# callback_handler
# ---------------------------------------------------------------------------

@pytest.fixture
def callback_handler(mock_redis, mock_pg_pool):
    """GatewayCallbackHandler 实例，注入 mock_redis 和 mock_pg_pool。"""
    with patch("src.custom_callbacks._get_redis", return_value=mock_redis):
        handler = GatewayCallbackHandler()
    handler._redis = mock_redis
    handler._pool = mock_pg_pool
    return handler


# ---------------------------------------------------------------------------
# admin_router
# ---------------------------------------------------------------------------

@pytest.fixture
def admin_client(mock_redis, mock_pg_pool, monkeypatch):
    """FastAPI TestClient，挂载 admin_api.router，注入 mock 依赖。"""
    monkeypatch.setenv("LITELLM_MASTER_KEY", "test-master-key")

    # 注入 mock 依赖到 admin_api 模块
    admin_api_module._redis_client = mock_redis
    admin_api_module._pg_pool = mock_pg_pool

    app = FastAPI()
    app.include_router(admin_api_module.router)

    with TestClient(app) as client:
        yield client

    # 清理模块级单例
    admin_api_module._redis_client = None
    admin_api_module._pg_pool = None
