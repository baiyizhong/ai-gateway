"""
JWT 认证模块 — 动态生成 API Key。

JWT Payload 结构：
{
    "sub": "user_id",           # 用户 ID
    "channel": "web|mobile|api", # 渠道
    "iat": 1234567890,          # 签发时间
    "exp": 1234567890,          # 过期时间
    "models": ["gpt-4o", ...],  # 可用模型（可选）
    "rate_limit": {             # 限流配置（可选）
        "llm": 100,
        "embedding": 500
    }
}
"""

import json
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import jwt
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# JWT 配置
JWT_SECRET = os.environ.get("JWT_SECRET", "ai-gateway-jwt-secret-key-2024")
JWT_ALGORITHM = "HS256"
JWT_DEFAULT_EXPIRE_HOURS = int(os.environ.get("JWT_EXPIRE_HOURS", "24"))


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class JWTTokenRequest(BaseModel):
    """JWT Token 请求参数。"""
    user_id: str
    channel: str = "api"  # web, mobile, api, etc.
    expire_hours: int = JWT_DEFAULT_EXPIRE_HOURS
    models: Optional[List[str]] = None  # 可用模型白名单
    rate_limits: Optional[Dict[str, int]] = None  # 按 model_type 的 RPM 限制
    metadata: Optional[Dict] = None  # 额外元数据


class JWTTokenInfo(BaseModel):
    """JWT Token 信息。"""
    token: str
    user_id: str
    channel: str
    issued_at: datetime
    expires_at: datetime
    models: Optional[List[str]] = None
    rate_limits: Optional[Dict[str, int]] = None


# ---------------------------------------------------------------------------
# Token 生成
# ---------------------------------------------------------------------------

def generate_jwt_token(
    user_id: str,
    channel: str = "api",
    expire_hours: int = JWT_DEFAULT_EXPIRE_HOURS,
    models: Optional[List[str]] = None,
    rate_limits: Optional[Dict[str, int]] = None,
    metadata: Optional[Dict] = None,
) -> str:
    """
    生成 JWT Token。

    Args:
        user_id: 用户 ID
        channel: 渠道标识
        expire_hours: 过期时间（小时）
        models: 可用模型白名单
        rate_limits: 按 model_type 的 RPM 限制
        metadata: 额外元数据

    Returns:
        JWT Token 字符串
    """
    now = datetime.utcnow()
    exp = now + timedelta(hours=expire_hours)

    payload = {
        "sub": user_id,
        "channel": channel,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": f"{user_id}_{channel}_{int(now.timestamp())}",  # JWT ID，用于黑名单
    }

    if models:
        payload["models"] = models

    if rate_limits:
        payload["rate_limits"] = rate_limits

    if metadata:
        payload["metadata"] = metadata

    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token


def decode_jwt_token(token: str) -> Optional[Dict]:
    """
    解码并验证 JWT Token。

    Args:
        token: JWT Token 字符串

    Returns:
        解码后的 payload，验证失败返回 None
    """
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        logger.warning("jwt_token_expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"jwt_token_invalid: {e}")
        return None


def get_token_info(token: str) -> Optional[JWTTokenInfo]:
    """
    获取 Token 详细信息。

    Args:
        token: JWT Token 字符串

    Returns:
        JWTTokenInfo 对象，验证失败返回 None
    """
    payload = decode_jwt_token(token)
    if not payload:
        return None

    return JWTTokenInfo(
        token=token,
        user_id=payload.get("sub", ""),
        channel=payload.get("channel", "api"),
        issued_at=datetime.fromtimestamp(payload.get("iat", 0)),
        expires_at=datetime.fromtimestamp(payload.get("exp", 0)),
        models=payload.get("models"),
        rate_limits=payload.get("rate_limits"),
    )


# ---------------------------------------------------------------------------
# Token 验证（供 auth.py 调用）
# ---------------------------------------------------------------------------

async def verify_jwt_token(token: str) -> Optional[Dict]:
    """
    验证 JWT Token 并返回用户信息。

    Args:
        token: JWT Token 字符串

    Returns:
        用户信息字典，验证失败返回 None
    """
    payload = decode_jwt_token(token)
    if not payload:
        return None

    # 检查是否在黑名单中
    from src.auth import is_blacklisted
    jti = payload.get("jti", "")
    if jti and await is_blacklisted(jti):
        logger.warning(f"jwt_token_revoked: jti={jti}")
        return None

    return {
        "user_id": payload.get("sub", ""),
        "channel": payload.get("channel", "api"),
        "models": payload.get("models"),
        "rate_limits": payload.get("rate_limits"),
        "jti": jti,
    }


# ---------------------------------------------------------------------------
# Token 撤销
# ---------------------------------------------------------------------------

async def revoke_jwt_token(token: str, reason: str = "revoked") -> bool:
    """
    撤销 JWT Token（加入黑名单）。

    Args:
        token: JWT Token 字符串
        reason: 撤销原因

    Returns:
        是否成功撤销
    """
    payload = decode_jwt_token(token)
    if not payload:
        return False

    jti = payload.get("jti", "")
    if not jti:
        return False

    # 计算剩余有效期
    exp = payload.get("exp", 0)
    ttl = max(0, exp - int(time.time()))

    if ttl <= 0:
        return False  # 已过期，无需撤销

    # 加入黑名单
    from src.auth import add_to_blacklist
    await add_to_blacklist(jti, reason, ttl_seconds=ttl)

    logger.info(f"jwt_token_revoked: jti={jti}, reason={reason}, ttl={ttl}s")
    return True


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------

def extract_user_from_token(token: str) -> str:
    """从 Token 中提取用户 ID（不验证签名）。"""
    try:
        # 只解码 payload，不验证签名
        payload = jwt.decode(token, options={"verify_signature": False})
        return payload.get("sub", "unknown")
    except Exception:
        return "unknown"


def extract_channel_from_token(token: str) -> str:
    """从 Token 中提取渠道（不验证签名）。"""
    try:
        payload = jwt.decode(token, options={"verify_signature": False})
        return payload.get("channel", "api")
    except Exception:
        return "api"
