"""
Rerank 路由 — /v1/rerank

支持文档重排序。
"""

import logging
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from src.auth import authenticate
from src.router import get_router
from src.routes.utils import get_request_id, map_exception

logger = logging.getLogger(__name__)

router = APIRouter(tags=["rerank"])


@router.post("/v1/rerank")
async def rerank(request: Request):
    """Rerank 端点。"""
    await authenticate(request)
    body = await request.json()

    if not body.get("documents"):
        raise HTTPException(status_code=400, detail="documents array cannot be empty")

    model = body.get("model", "")
    top_n = body.get("top_n")
    request_id = get_request_id(request, body)
    start_time = time.time()

    try:
        router_instance = get_router()
        if not router_instance:
            raise RuntimeError("Router not initialized")

        response = await router_instance.arerank(
            model=model,
            query=body.get("query", ""),
            documents=body.get("documents", []),
            top_n=top_n,
        )
        latency = time.time() - start_time

        logger.info(f"rerank: model={model} latency={latency:.3f}s")

        normalized = _normalize_rerank_response(response)

        return JSONResponse(
            content=normalized,
            headers={"X-Request-ID": request_id},
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"rerank_error: {exc}")
        raise map_exception(exc)


def _normalize_rerank_response(response) -> dict:
    """统一 Rerank 响应格式，按 relevance_score 降序排列。"""
    results = sorted(
        response.results,
        key=lambda r: r.relevance_score,
        reverse=True,
    )
    return {
        "results": [
            {
                "index": r.index,
                "document": r.document.text if hasattr(r.document, "text") else r.document,
                "relevance_score": r.relevance_score,
            }
            for r in results
        ]
    }
