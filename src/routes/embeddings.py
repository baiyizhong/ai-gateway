"""
Embeddings 路由 — /v1/embeddings

支持文本向量化。
"""

import logging
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from src.auth import authenticate
from src.router import get_router
from src.routes.utils import get_request_id, map_exception

logger = logging.getLogger(__name__)

router = APIRouter(tags=["embeddings"])


@router.post("/v1/embeddings")
async def embeddings(request: Request):
    """Embeddings 端点。"""
    await authenticate(request)
    body = await request.json()

    model = body.get("model", "")
    request_id = get_request_id(request, body)
    start_time = time.time()

    try:
        router_instance = get_router()
        if not router_instance:
            raise RuntimeError("Router not initialized")

        response = await router_instance.aembedding(**body)
        latency = time.time() - start_time

        logger.info(f"embedding: model={model} latency={latency:.3f}s")

        return JSONResponse(
            content=response.model_dump(),
            headers={"X-Request-ID": request_id},
        )

    except Exception as exc:
        logger.error(f"embedding_error: {exc}")
        raise map_exception(exc)
