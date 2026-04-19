"""
Models 路由 — /v1/models

列出所有可用模型。
"""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from src.auth import authenticate
from src.config import get_all_models

logger = logging.getLogger(__name__)

router = APIRouter(tags=["models"])


@router.get("/v1/models")
async def list_models(request: Request):
    """列出所有可用模型。"""
    await authenticate(request)

    models = await get_all_models()

    data = [
        {"id": m["model_name"], "object": "model", "created": 0, "owned_by": "gateway"}
        for m in models
    ]

    return JSONResponse(content={"object": "list", "data": data})
