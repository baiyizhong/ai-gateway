"""
集成测试 — 认证与鉴权逻辑

测试场景：
1. token 在 Redis 黑名单中 → HTTPException(401)
2. token 不在黑名单 → 不抛异常
3. 当月费用 >= max_budget → HTTPException(402)
4. 当月费用 < max_budget → 不抛异常
5. max_budget 为 NULL → 不抛异常
6. 无 Authorization Header → 401
7. 错误 master key → 401
"""

import hashlib
import sys
import os
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _make_spend_row(total_spend: float):
    row = MagicMock()
    row.__getitem__ = lambda self, key: total_spend if key == "total_spend" else None
    return row


def _make_budget_row(max_budget):
    row = MagicMock()
    row.__getitem__ = lambda self, key: max_budget if key == "max_budget" else None
    return row


# ---------------------------------------------------------------------------
# 1. test_blacklist_check_raises_401
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_blacklist_check_raises_401(auth_handler, mock_redis):
    """token 在 Redis 黑名单中 → HTTPException(401)"""
    token_hash = hashlib.sha256(b"revoked-key").hexdigest()

    # 黑名单命中
    mock_redis.get.return_value = "1"

    with pytest.raises(HTTPException) as exc_info:
        await auth_handler._check_blacklist(token_hash)

    assert exc_info.value.status_code == 401
    assert "revoked" in exc_info.value.detail.lower()


# ---------------------------------------------------------------------------
# 2. test_blacklist_check_passes_when_not_blacklisted
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_blacklist_check_passes_when_not_blacklisted(auth_handler, mock_redis):
    """token 不在黑名单 → 不抛异常"""
    token_hash = hashlib.sha256(b"valid-key").hexdigest()

    # 黑名单未命中
    mock_redis.get.return_value = None

    # 不应抛出异常
    await auth_handler._check_blacklist(token_hash)


# ---------------------------------------------------------------------------
# 3. test_monthly_budget_raises_402
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_monthly_budget_raises_402(auth_handler, mock_pg_pool):
    """当月费用 >= max_budget → HTTPException(402)"""
    token_hash = hashlib.sha256(b"over-budget-key").hexdigest()

    # 当月费用 = 100.0，预算 = 50.0
    spend_row = MagicMock()
    spend_row.__getitem__ = MagicMock(side_effect=lambda k: 100.0 if k == "total_spend" else None)

    budget_row = MagicMock()
    budget_row.__getitem__ = MagicMock(side_effect=lambda k: 50.0 if k == "max_budget" else None)

    mock_pg_pool.fetchrow.side_effect = [spend_row, budget_row]

    with pytest.raises(HTTPException) as exc_info:
        await auth_handler._check_monthly_budget(token_hash)

    assert exc_info.value.status_code == 402


# ---------------------------------------------------------------------------
# 4. test_monthly_budget_passes_when_under_budget
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_monthly_budget_passes_when_under_budget(auth_handler, mock_pg_pool):
    """当月费用 < max_budget → 不抛异常"""
    token_hash = hashlib.sha256(b"under-budget-key").hexdigest()

    # 当月费用 = 10.0，预算 = 100.0
    spend_row = MagicMock()
    spend_row.__getitem__ = MagicMock(side_effect=lambda k: 10.0 if k == "total_spend" else None)

    budget_row = MagicMock()
    budget_row.__getitem__ = MagicMock(side_effect=lambda k: 100.0 if k == "max_budget" else None)

    mock_pg_pool.fetchrow.side_effect = [spend_row, budget_row]

    # 不应抛出异常
    await auth_handler._check_monthly_budget(token_hash)


# ---------------------------------------------------------------------------
# 5. test_monthly_budget_skipped_when_no_budget
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_monthly_budget_skipped_when_no_budget(auth_handler, mock_pg_pool):
    """max_budget 为 NULL → 不抛异常"""
    token_hash = hashlib.sha256(b"no-budget-key").hexdigest()

    # 无预算记录
    mock_pg_pool.fetchrow.return_value = None

    # 不应抛出异常
    await auth_handler._check_monthly_budget(token_hash)


# ---------------------------------------------------------------------------
# 6. test_admin_api_requires_master_key
# ---------------------------------------------------------------------------

def test_admin_api_requires_master_key(admin_client):
    """无有效 Authorization Header → 401（发送空 Bearer token）"""
    response = admin_client.get(
        "/admin/v1/route-configs",
        headers={"Authorization": "Bearer "},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# 7. test_admin_api_wrong_master_key
# ---------------------------------------------------------------------------

def test_admin_api_wrong_master_key(admin_client):
    """错误 master key → 401"""
    response = admin_client.get(
        "/admin/v1/route-configs",
        headers={"Authorization": "Bearer wrong-key"},
    )
    assert response.status_code == 401
