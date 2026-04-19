"""
用量追踪 — Token 使用记录与统计。

使用 Redis 存储用量数据，支持按用户、渠道、时间维度查询。
"""

import json
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from src.config import get_redis

logger = logging.getLogger(__name__)

# Redis 键前缀
USAGE_KEY_PREFIX = "usage:"


# ---------------------------------------------------------------------------
# 记录用量
# ---------------------------------------------------------------------------

async def record_usage(
    api_key: str,
    model: str,
    provider: str,
    input_tokens: int,
    output_tokens: int,
    request_id: str = "",
    user_id: str = None,
    channel: str = None,
) -> None:
    """
    记录一次请求的 Token 用量。

    数据结构（Redis Hash）：
        usage:{date}:{user_id}:{channel} = {
            "total_input_tokens": 1234,
            "total_output_tokens": 567,
            "request_count": 10,
            "models": {"gpt-4o": {"input": 100, "output": 50}, ...}
        }
    """
    redis = get_redis()

    # 提取用户和渠道信息
    if not user_id or not channel:
        # 尝试从 JWT Token 中提取
        from src.jwt_auth import extract_user_from_token, extract_channel_from_token
        user_id = extract_user_from_token(api_key)
        channel = extract_channel_from_token(api_key)

    # 构建存储 key
    date_str = datetime.now().strftime("%Y-%m-%d")
    redis_key = f"{USAGE_KEY_PREFIX}{date_str}:{user_id}:{channel}"

    # 更新用量数据
    try:
        # 获取当前数据
        raw_data = await redis.hgetall(redis_key)
        if not raw_data:
            current = {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "request_count": 0,
                "models": {},
                "user_id": user_id,
                "channel": channel,
            }
        else:
            # 转换类型
            current = {
                "total_input_tokens": int(raw_data.get("total_input_tokens", 0)),
                "total_output_tokens": int(raw_data.get("total_output_tokens", 0)),
                "request_count": int(raw_data.get("request_count", 0)),
                "models": json.loads(raw_data.get("models", "{}")),
                "user_id": raw_data.get("user_id", user_id),
                "channel": raw_data.get("channel", channel),
            }

        # 累加
        current["total_input_tokens"] += input_tokens
        current["total_output_tokens"] += output_tokens
        current["request_count"] += 1

        # 按模型统计
        models = current["models"]
        if model not in models:
            models[model] = {"input": 0, "output": 0, "provider": provider}
        models[model]["input"] += input_tokens
        models[model]["output"] += output_tokens

        # 写回 Redis
        await redis.hset(redis_key, mapping={
            "total_input_tokens": str(current["total_input_tokens"]),
            "total_output_tokens": str(current["total_output_tokens"]),
            "request_count": str(current["request_count"]),
            "models": json.dumps(current["models"]),
            "user_id": user_id,
            "channel": channel,
        })

        # 设置过期时间（30天）
        await redis.expire(redis_key, 30 * 24 * 3600)

    except Exception as exc:
        logger.error(f"record_usage_failed: {exc}")


# ---------------------------------------------------------------------------
# 查询用量
# ---------------------------------------------------------------------------

async def get_usage_by_date(date: str) -> List[Dict]:
    """
    查询指定日期的用量统计。

    Args:
        date: 日期字符串，格式 YYYY-MM-DD

    Returns:
        按用户+渠道分组的用量列表
    """
    redis = get_redis()
    pattern = f"{USAGE_KEY_PREFIX}{date}:*"

    keys = await redis.keys(pattern)
    results = []

    for key in keys:
        data = await redis.hgetall(key)
        if data:
            results.append({
                "date": date,
                "user_id": data.get("user_id", "unknown"),
                "channel": data.get("channel", "api"),
                "total_input_tokens": int(data.get("total_input_tokens", 0)),
                "total_output_tokens": int(data.get("total_output_tokens", 0)),
                "total_tokens": int(data.get("total_input_tokens", 0)) + int(data.get("total_output_tokens", 0)),
                "request_count": int(data.get("request_count", 0)),
                "models": json.loads(data.get("models", "{}")),
            })

    return sorted(results, key=lambda x: x["total_tokens"], reverse=True)


async def get_usage_by_user(user_id: str, channel: str = None, days: int = 7) -> List[Dict]:
    """
    查询指定用户最近 N 天的用量统计。

    Args:
        user_id: 用户 ID
        channel: 渠道（可选，不指定则查询所有渠道）
        days: 查询天数

    Returns:
        按日期分组的用量列表
    """
    redis = get_redis()
    results = []

    for i in range(days):
        date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")

        if channel:
            # 查询特定渠道
            redis_key = f"{USAGE_KEY_PREFIX}{date}:{user_id}:{channel}"
            data = await redis.hgetall(redis_key)
            if data:
                results.append({
                    "date": date,
                    "user_id": user_id,
                    "channel": channel,
                    "total_input_tokens": int(data.get("total_input_tokens", 0)),
                    "total_output_tokens": int(data.get("total_output_tokens", 0)),
                    "total_tokens": int(data.get("total_input_tokens", 0)) + int(data.get("total_output_tokens", 0)),
                    "request_count": int(data.get("request_count", 0)),
                    "models": json.loads(data.get("models", "{}")),
                })
        else:
            # 查询所有渠道
            pattern = f"{USAGE_KEY_PREFIX}{date}:{user_id}:*"
            keys = await redis.keys(pattern)
            for key in keys:
                data = await redis.hgetall(key)
                if data:
                    results.append({
                        "date": date,
                        "user_id": user_id,
                        "channel": data.get("channel", "api"),
                        "total_input_tokens": int(data.get("total_input_tokens", 0)),
                        "total_output_tokens": int(data.get("total_output_tokens", 0)),
                        "total_tokens": int(data.get("total_input_tokens", 0)) + int(data.get("total_output_tokens", 0)),
                        "request_count": int(data.get("request_count", 0)),
                        "models": json.loads(data.get("models", "{}")),
                    })

    return sorted(results, key=lambda x: x["date"])


async def get_usage_summary(days: int = 7) -> Dict:
    """
    获取最近 N 天的用量汇总。

    Returns:
        {
            "total_input_tokens": 12345,
            "total_output_tokens": 6789,
            "total_tokens": 19134,
            "total_requests": 100,
            "by_date": [...],
            "by_user": {...},  # 按用户汇总
            "by_channel": {...},  # 按渠道汇总
            "by_user_channel": {...},  # 按用户+渠道汇总
            "by_model": {...}
        }
    """
    redis = get_redis()

    summary = {
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_tokens": 0,
        "total_requests": 0,
        "by_date": [],
        "by_user": {},
        "by_channel": {},
        "by_user_channel": {},
        "by_model": {},
    }

    # 遍历最近 N 天
    for i in range(days):
        date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        pattern = f"{USAGE_KEY_PREFIX}{date}:*"
        keys = await redis.keys(pattern)

        date_total = {
            "date": date,
            "input_tokens": 0,
            "output_tokens": 0,
            "requests": 0,
        }

        for key in keys:
            data = await redis.hgetall(key)
            if not data:
                continue

            input_tokens = int(data.get("total_input_tokens", 0))
            output_tokens = int(data.get("total_output_tokens", 0))
            requests = int(data.get("request_count", 0))
            user_id = data.get("user_id", "unknown")
            channel = data.get("channel", "api")

            # 汇总
            summary["total_input_tokens"] += input_tokens
            summary["total_output_tokens"] += output_tokens
            summary["total_requests"] += requests

            # 按日期
            date_total["input_tokens"] += input_tokens
            date_total["output_tokens"] += output_tokens
            date_total["requests"] += requests

            # 按用户
            if user_id not in summary["by_user"]:
                summary["by_user"][user_id] = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "requests": 0,
                }
            summary["by_user"][user_id]["input_tokens"] += input_tokens
            summary["by_user"][user_id]["output_tokens"] += output_tokens
            summary["by_user"][user_id]["requests"] += requests

            # 按渠道
            if channel not in summary["by_channel"]:
                summary["by_channel"][channel] = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "requests": 0,
                }
            summary["by_channel"][channel]["input_tokens"] += input_tokens
            summary["by_channel"][channel]["output_tokens"] += output_tokens
            summary["by_channel"][channel]["requests"] += requests

            # 按用户+渠道
            user_channel_key = f"{user_id}:{channel}"
            if user_channel_key not in summary["by_user_channel"]:
                summary["by_user_channel"][user_channel_key] = {
                    "user_id": user_id,
                    "channel": channel,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "requests": 0,
                }
            summary["by_user_channel"][user_channel_key]["input_tokens"] += input_tokens
            summary["by_user_channel"][user_channel_key]["output_tokens"] += output_tokens
            summary["by_user_channel"][user_channel_key]["requests"] += requests

            # 按模型
            models = json.loads(data.get("models", "{}"))
            for model, stats in models.items():
                if model not in summary["by_model"]:
                    summary["by_model"][model] = {"input": 0, "output": 0, "provider": stats.get("provider", "")}
                summary["by_model"][model]["input"] += stats.get("input", 0)
                summary["by_model"][model]["output"] += stats.get("output", 0)

        summary["by_date"].append(date_total)

    summary["total_tokens"] = summary["total_input_tokens"] + summary["total_output_tokens"]
    summary["by_date"] = sorted(summary["by_date"], key=lambda x: x["date"])

    return summary
