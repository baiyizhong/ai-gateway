"""
Images 路由 — /v1/images/generations

支持图片生成。
"""

import logging
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from src.auth import authenticate
from src.router import get_router
from src.routes.utils import get_request_id, map_exception

logger = logging.getLogger(__name__)

router = APIRouter(tags=["images"])


@router.post("/v1/images/generations")
async def image_generations(request: Request):
    """图片生成端点。"""
    await authenticate(request)
    body = await request.json()

    model = body.get("model", "dall-e-3")
    request_id = get_request_id(request, body)
    start_time = time.time()

    try:
        router_instance = get_router()
        if not router_instance:
            raise RuntimeError("Router not initialized")

        response = await router_instance.aimage_generation(**body)
        latency = time.time() - start_time

        logger.info(f"image_generation: model={model} latency={latency:.3f}s")

        return JSONResponse(
            content=response.model_dump(),
            headers={"X-Request-ID": request_id},
        )

    except Exception as exc:
        logger.error(f"image_generation_error: {exc}")
        raise map_exception(exc)
