"""
Chat Completions 路由 — /v1/chat/completions

支持：
- LLM 对话
- 多模态（图片理解）
- 流式响应（SSE）
"""

import json
import logging
import time
from typing import AsyncGenerator

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from src.auth import authenticate
from src.config import get_route_config
from src.router import get_router
from src.routes.utils import get_request_id, map_exception
from src.usage import record_usage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])


@router.post("/v1/chat/completions")
async def chat_completions(request: Request):
    """Chat Completions 端点（LLM + 多模态）。"""
    await authenticate(request)
    body = await request.json()

    model = body.get("model", "")
    stream = body.get("stream", False)
    request_id = get_request_id(request, body)

    body.setdefault("metadata", {})["x-request-id"] = request_id

    # System Prompt 注入（需求 9.1）
    await _inject_system_prompt(model, body)

    start_time = time.time()

    try:
        router_instance = get_router()
        if not router_instance:
            raise RuntimeError("Router not initialized")

        if stream:
            return await _handle_stream(router_instance, body, request_id)

        response = await router_instance.acompletion(**body)
        latency = time.time() - start_time

        # 记录用量
        usage = getattr(response, "usage", None)
        if usage:
            # 提取用户和渠道信息
            from src.jwt_auth import extract_user_from_token, extract_channel_from_token
            token = request.headers.get("Authorization", "").replace("Bearer ", "")

            await record_usage(
                api_key=token,
                model=model,
                provider=response.model.split("/")[0] if "/" in response.model else "unknown",
                input_tokens=getattr(usage, "prompt_tokens", 0),
                output_tokens=getattr(usage, "completion_tokens", 0),
                request_id=request_id,
            )

        logger.info(f"chat_completion: model={model} latency={latency:.3f}s")

        return JSONResponse(
            content=response.model_dump(),
            headers={"X-Request-ID": request_id},
        )

    except Exception as exc:
        logger.error(f"chat_completion_error: {exc}")
        raise map_exception(exc)


async def _inject_system_prompt(model: str, body: dict) -> None:
    """从路由配置读取 System Prompt 并注入到消息列表首位（需求 9.1）。"""
    route_config = await get_route_config(model)
    if not route_config or not route_config.get("system_prompt"):
        return

    system_prompt = route_config["system_prompt"]
    messages = body.get("messages", [])
    system_msg = {"role": "system", "content": system_prompt}

    if messages and messages[0].get("role") == "system":
        messages[0] = system_msg  # 替换已有 system 消息
    else:
        body["messages"] = [system_msg] + messages


async def _handle_stream(router_instance, body: dict, request_id: str) -> StreamingResponse:
    """处理流式响应（SSE）。"""

    async def _generate() -> AsyncGenerator[str, None]:
        try:
            response = await router_instance.acompletion(**body)
            async for chunk in response:
                chunk_dict = chunk.model_dump()
                yield f"data: {json.dumps(chunk_dict)}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            error = map_exception(exc)
            yield f"data: {json.dumps({'error': {'message': str(error.detail), 'code': error.status_code}})}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"X-Request-ID": request_id},
    )
