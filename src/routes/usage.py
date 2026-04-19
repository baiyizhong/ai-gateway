"""
用量统计路由 — Token 使用查询 API。
"""

import logging
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Query

from src.usage import get_usage_by_date, get_usage_by_user, get_usage_summary

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("/summary")
async def usage_summary(days: int = Query(7, ge=1, le=30)) -> dict:
    """
    获取用量汇总。

    Query params:
        days: 查询天数（1-30），默认 7 天

    Returns:
        total_input_tokens: 总输入 Token
        total_output_tokens: 总输出 Token
        total_tokens: 总 Token
        total_requests: 总请求数
        by_date: 按日期统计
        by_user: 按用户统计
        by_channel: 按渠道统计
        by_user_channel: 按用户+渠道统计
        by_model: 按模型统计
    """
    return await get_usage_summary(days)


@router.get("/by-date/{date}")
async def usage_by_date(date: str) -> list:
    """
    查询指定日期的用量统计。

    Path params:
        date: 日期，格式 YYYY-MM-DD

    Returns:
        按用户+渠道分组的用量列表
    """
    return await get_usage_by_date(date)


@router.get("/by-user/{user_id}")
async def usage_by_user(
    user_id: str,
    channel: Optional[str] = Query(None, description="渠道过滤"),
    days: int = Query(7, ge=1, le=30),
) -> list:
    """
    查询指定用户的用量统计。

    Path params:
        user_id: 用户 ID

    Query params:
        channel: 渠道过滤（可选）
        days: 查询天数（1-30），默认 7 天

    Returns:
        按日期分组的用量列表
    """
    return await get_usage_by_user(user_id, channel, days)
