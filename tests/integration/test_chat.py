"""
集成测试 — CustomAuthHandler 和 GatewayCallbackHandler 完整链路

测试场景：
1. 有效 API Key 通过认证
2. pre_call_hook 生成 UUID 格式的 request_id
3. pre_call_hook 保留 Client 提供的 x-request-id
4. pre_call_hook 注入 system_prompt
5. async_log_success_event 生成的日志中 api_key_prefix 不包含完整 key
"""

import re
import sys
import os
import logging
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# 1. test_auth_passes_valid_key
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_auth_passes_valid_key(auth_handler, mock_redis, mock_pg_pool):
    """有效 API Key，黑名单未命中，无限流配置，无预算限制 → 返回 {"api_key": key}"""
    api_key = "sk-valid-key-12345"

    # 黑名单未命中
    mock_redis.get.return_value = None

    # 无限流配置
    mock_pg_pool.fetchrow.return_value = None

    # pipeline 返回 [0, 0]（窗口内 0 个请求）
    pipe = mock_redis.pipeline.return_value
    pipe.execute = AsyncMock(return_value=[0, 0])

    request = MagicMock()
    request.url.path = "/v1/chat/completions"
    request.json = AsyncMock(return_value={"model": "gpt-4o"})

    result = await auth_handler(request, api_key)

    assert result == {"api_key": api_key}


# ---------------------------------------------------------------------------
# 2. test_pre_call_hook_injects_request_id
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pre_call_hook_injects_request_id(callback_handler):
    """无 x-request-id 时，pre_call_hook 生成 UUID 格式的 request_id"""
    data = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hello"}],
        "metadata": {},
    }

    callback_handler._get_route_config = AsyncMock(return_value=None)

    result = await callback_handler.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=None,
        data=data,
        call_type="acompletion",
    )

    request_id = result["metadata"].get("x-request-id")
    assert request_id is not None

    # 验证 UUID 格式
    uuid_pattern = re.compile(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        re.IGNORECASE,
    )
    assert uuid_pattern.match(request_id), f"Not a valid UUID: {request_id}"


# ---------------------------------------------------------------------------
# 3. test_pre_call_hook_preserves_client_request_id
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pre_call_hook_preserves_client_request_id(callback_handler):
    """Client 提供 x-request-id 时，pre_call_hook 保留原值"""
    client_id = "client-provided-id-abc123"
    data = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hello"}],
        "metadata": {
            "headers": {"x-request-id": client_id},
        },
    }

    callback_handler._get_route_config = AsyncMock(return_value=None)

    result = await callback_handler.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=None,
        data=data,
        call_type="acompletion",
    )

    assert result["metadata"]["x-request-id"] == client_id


# ---------------------------------------------------------------------------
# 4. test_pre_call_hook_injects_system_prompt
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pre_call_hook_injects_system_prompt(callback_handler):
    """路由配置有 system_prompt 时，注入到 messages 首位"""
    system_prompt = "You are a helpful assistant."
    data = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hello"}],
        "metadata": {},
    }

    callback_handler._get_route_config = AsyncMock(
        return_value={"system_prompt": system_prompt}
    )

    result = await callback_handler.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=None,
        data=data,
        call_type="acompletion",
    )

    messages = result["messages"]
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == system_prompt
    # 原始 user 消息保留在后面
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == "hello"


# ---------------------------------------------------------------------------
# 5. test_log_success_event_masks_api_key
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_log_success_event_masks_api_key(callback_handler, caplog):
    """async_log_success_event 生成的日志中 api_key_prefix 不包含完整 key"""
    full_api_key = "sk-supersecretkey1234567890"

    kwargs = {
        "litellm_params": {"api_key": full_api_key},
        "model": "gpt-4o",
        "custom_llm_provider": "openai",
        "metadata": {"x-request-id": "test-req-id"},
    }

    usage = MagicMock()
    usage.prompt_tokens = 10
    usage.completion_tokens = 20

    response_obj = MagicMock()
    response_obj.usage = usage

    start_time = datetime(2024, 1, 1, 0, 0, 0)
    end_time = start_time + timedelta(milliseconds=150)

    with caplog.at_level(logging.INFO, logger="src.custom_callbacks"):
        await callback_handler.async_log_success_event(
            kwargs=kwargs,
            response_obj=response_obj,
            start_time=start_time,
            end_time=end_time,
        )

    # api_key_prefix 应只包含前 8 位 + "****"
    expected_prefix = full_api_key[:8] + "****"
    # 完整 key 不应出现在日志中
    for record in caplog.records:
        log_text = str(record.__dict__)
        assert full_api_key not in log_text, "Full API key leaked in log"
        if "api_key_prefix" in log_text:
            assert expected_prefix in log_text
