"""
集成测试 — 认证逻辑
"""

import hashlib
import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# 1. test_blacklist_check_raises_401
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_blacklist_check_raises_401(mock_redis):
    """token 在 Redis 黑名单中 → HTTPException(401)"""
    from src.auth import _check_blacklist

    token_hash = hashlib.sha256(b"revoked-key").hexdigest()
    mock_redis.get.return_value = '{"reason": "revoked"}'

    with patch("src.config._redis", mock_redis):
        with pytest.raises(HTTPException) as exc_info:
            await _check_blacklist(token_hash)

    assert exc_info.value.status_code == 401


# ---------------------------------------------------------------------------
# 2. test_blacklist_check_passes_when_not_blacklisted
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_blacklist_check_passes_when_not_blacklisted(mock_redis):
    """token 不在黑名单 → 不抛异常"""
    from src.auth import _check_blacklist

    token_hash = hashlib.sha256(b"valid-key").hexdigest()
    mock_redis.get.return_value = None

    with patch("src.config._redis", mock_redis):
        await _check_blacklist(token_hash)


# ---------------------------------------------------------------------------
# 3. test_admin_api_requires_master_key
# ---------------------------------------------------------------------------

def test_admin_api_requires_master_key(auth_client):
    """无有效 Authorization Header → 401"""
    response = auth_client.get(
        "/admin/v1/models",
        headers={"Authorization": "Bearer "},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# 4. test_admin_api_wrong_master_key
# ---------------------------------------------------------------------------

def test_admin_api_wrong_master_key(auth_client):
    """错误 master key → 401"""
    response = auth_client.get(
        "/admin/v1/models",
        headers={"Authorization": "Bearer wrong-key"},
    )
    assert response.status_code == 401
