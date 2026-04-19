"""
路由公共工具函数。
"""

import uuid

from fastapi import HTTPException, Request


def get_request_id(request: Request, body: dict) -> str:
    """获取或生成 Request ID。优先使用 Client 提供的 X-Request-ID。"""
    client_id = request.headers.get("X-Request-ID")
    if client_id:
        return client_id

    metadata = body.get("metadata", {})
    if isinstance(metadata, dict):
        meta_id = metadata.get("x-request-id")
        if meta_id:
            return meta_id

    return str(uuid.uuid4())


def map_exception(exc: Exception) -> HTTPException:
    """将 LiteLLM / Provider 异常映射为标准 HTTP 错误。"""
    status_code = getattr(exc, "status_code", 500)
    message = str(exc)
    exc_type = type(exc).__name__

    if "AuthenticationError" in exc_type:
        return HTTPException(status_code=502, detail={"code": "provider_auth_error", "message": message})
    if "RateLimitError" in exc_type:
        return HTTPException(status_code=429, detail={"code": "rate_limit_exceeded", "message": message})
    if "Timeout" in exc_type:
        return HTTPException(status_code=504, detail={"code": "timeout", "message": message})
    if "ServiceUnavailable" in exc_type or "AllModelsUnavailable" in exc_type:
        return HTTPException(status_code=503, detail={"code": "no_provider_available", "message": message})
    if "BadRequest" in exc_type or "InvalidRequest" in exc_type:
        return HTTPException(status_code=400, detail={"code": "invalid_request", "message": message})

    return HTTPException(
        status_code=status_code if 400 <= status_code < 600 else 500,
        detail={"code": "provider_error", "message": message},
    )
