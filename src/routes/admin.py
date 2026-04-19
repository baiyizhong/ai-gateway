"""
Admin 路由 — 模型配置、黑名单、限流管理、JWT Token 管理。

所有端点需要 Master Key 认证。
"""

import hashlib
import json
import logging
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from src.auth import add_to_blacklist, remove_from_blacklist, set_rate_limit_config
from src.config import get_all_models, set_model_config, delete_model_config, set_route_config, get_all_route_configs, delete_route_config
from src.router import reload_router
from src.jwt_auth import (
    generate_jwt_token,
    get_token_info,
    revoke_jwt_token,
    JWTTokenRequest,
    JWTTokenInfo,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/v1", tags=["admin"])


# ---------------------------------------------------------------------------
# Master Key 鉴权
# ---------------------------------------------------------------------------

async def verify_master_key(authorization: str = Header(...)) -> None:
    """验证 Master Key。"""
    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid master key")
    token = authorization[len("Bearer "):]
    if token != master_key:
        raise HTTPException(status_code=401, detail="Invalid master key")


# ---------------------------------------------------------------------------
# 模型配置管理
# ---------------------------------------------------------------------------

class ModelConfigRequest(BaseModel):
    model_name: str
    provider: str
    model_id: str
    api_key_env: str
    api_base: Optional[str] = None
    weight: int = 1
    enabled: bool = True


@router.post("/models", dependencies=[Depends(verify_master_key)])
async def upsert_model(body: ModelConfigRequest) -> dict:
    """创建或更新模型配置。"""
    config = body.model_dump()
    await set_model_config(config)

    # 重新加载 Router
    await reload_router()

    return {"status": "ok", "model_name": body.model_name}


@router.get("/models", dependencies=[Depends(verify_master_key)])
async def list_models_admin() -> List[dict]:
    """列出所有模型配置。"""
    return await get_all_models()


@router.delete("/models/{model_name}", dependencies=[Depends(verify_master_key)])
async def delete_model(model_name: str, api_key_env: Optional[str] = None) -> dict:
    """删除模型配置。"""
    deleted = await delete_model_config(model_name, api_key_env)

    if deleted:
        await reload_router()

    return {"status": "ok", "deleted": deleted}


# ---------------------------------------------------------------------------
# 黑名单管理
# ---------------------------------------------------------------------------

class BlacklistRequest(BaseModel):
    token: str  # 原始 token，会自动计算 hash
    reason: Optional[str] = None


@router.post("/blacklist", dependencies=[Depends(verify_master_key)])
async def add_blacklist(body: BlacklistRequest) -> dict:
    """将 token 加入黑名单。"""
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    await add_to_blacklist(token_hash, body.reason)
    return {"status": "ok", "token_hash": token_hash}


@router.delete("/blacklist/{token_hash}", dependencies=[Depends(verify_master_key)])
async def remove_blacklist(token_hash: str) -> dict:
    """从黑名单移除 token。"""
    await remove_from_blacklist(token_hash)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# 限流配置管理
# ---------------------------------------------------------------------------

class RateLimitRequest(BaseModel):
    token: str  # 原始 token，会自动计算 hash
    model_type: str
    rpm_limit: int


@router.post("/rate-limits", dependencies=[Depends(verify_master_key)])
async def set_rate_limit(body: RateLimitRequest) -> dict:
    """设置限流配置。"""
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    await set_rate_limit_config(token_hash, body.model_type, body.rpm_limit)
    return {"status": "ok", "token_hash": token_hash, "model_type": body.model_type, "rpm_limit": body.rpm_limit}


# ---------------------------------------------------------------------------
# 路由配置管理（System Prompt、超时、缓存策略）
# ---------------------------------------------------------------------------

class RouteConfigRequest(BaseModel):
    model_name: str
    system_prompt: Optional[str] = None
    timeout_seconds: int = 30
    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600


@router.post("/route-configs", dependencies=[Depends(verify_master_key)])
async def upsert_route_config(body: RouteConfigRequest) -> dict:
    """创建或更新路由配置（System Prompt、超时、缓存策略）。"""
    config = body.model_dump()
    await set_route_config(body.model_name, config)
    return {"status": "ok", "model_name": body.model_name}


@router.get("/route-configs", dependencies=[Depends(verify_master_key)])
async def list_route_configs() -> List[dict]:
    """查询所有路由配置。"""
    return await get_all_route_configs()


@router.delete("/route-configs/{model_name}", dependencies=[Depends(verify_master_key)])
async def remove_route_config(model_name: str) -> dict:
    """删除路由配置。"""
    await delete_route_config(model_name)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# JWT Token 管理
# ---------------------------------------------------------------------------

@router.post("/tokens", dependencies=[Depends(verify_master_key)])
async def create_jwt_token(body: JWTTokenRequest) -> dict:
    """
    生成 JWT Token（动态 API Key）。

    Args:
        user_id: 用户 ID
        channel: 渠道标识（web, mobile, api 等）
        expire_hours: 过期时间（小时），默认 24
        models: 可用模型白名单（可选）
        rate_limits: 按 model_type 的 RPM 限制（可选）

    Returns:
        token: JWT Token 字符串
        user_id: 用户 ID
        channel: 渠道
        expires_at: 过期时间
    """
    token = generate_jwt_token(
        user_id=body.user_id,
        channel=body.channel,
        expire_hours=body.expire_hours,
        models=body.models,
        rate_limits=body.rate_limits,
        metadata=body.metadata,
    )

    info = get_token_info(token)

    return {
        "status": "ok",
        "token": token,
        "user_id": body.user_id,
        "channel": body.channel,
        "expires_at": info.expires_at.isoformat() if info else None,
    }


@router.post("/tokens/verify", dependencies=[Depends(verify_master_key)])
async def verify_token(body: dict) -> dict:
    """
    验证 JWT Token。

    Args:
        token: JWT Token 字符串

    Returns:
        valid: 是否有效
        info: Token 信息（如果有效）
    """
    token = body.get("token", "")
    info = get_token_info(token)

    if not info:
        return {"valid": False, "error": "Invalid or expired token"}

    return {
        "valid": True,
        "info": {
            "user_id": info.user_id,
            "channel": info.channel,
            "issued_at": info.issued_at.isoformat(),
            "expires_at": info.expires_at.isoformat(),
            "models": info.models,
            "rate_limits": info.rate_limits,
        },
    }


@router.post("/tokens/revoke", dependencies=[Depends(verify_master_key)])
async def revoke_token(body: dict) -> dict:
    """
    撤销 JWT Token（加入黑名单）。

    Args:
        token: JWT Token 字符串

    Returns:
        status: 操作结果
    """
    token = body.get("token", "")
    success = await revoke_jwt_token(token, reason="admin_revoked")

    if not success:
        raise HTTPException(status_code=400, detail="Failed to revoke token (may be expired or invalid)")

    return {"status": "ok", "revoked": True}
