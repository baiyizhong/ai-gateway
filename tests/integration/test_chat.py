"""
集成测试 — Chat 路由
"""

import re
import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# test_pre_call_hook_injects_request_id
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pre_call_hook_injects_request_id():
    """无 x-request-id 时，生成 UUID 格式的 request_id"""
    from src.routes.utils import get_request_id

    request = MagicMock()
    request.headers.get = MagicMock(return_value=None)

    data = {"model": "gpt-4o", "messages": [], "metadata": {}}
    request_id = get_request_id(request, data)

    assert request_id is not None
    uuid_pattern = re.compile(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        re.IGNORECASE,
    )
    assert uuid_pattern.match(request_id)


# ---------------------------------------------------------------------------
# test_pre_call_hook_preserves_client_request_id
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pre_call_hook_preserves_client_request_id():
    """Client 提供 x-request-id 时，保留原值"""
    from src.routes.utils import get_request_id

    client_id = "client-provided-id-abc123"
    request = MagicMock()
    request.headers.get = MagicMock(return_value=client_id)

    data = {"model": "gpt-4o", "messages": [], "metadata": {}}
    request_id = get_request_id(request, data)

    assert request_id == client_id


# ---------------------------------------------------------------------------
# test_system_prompt_injected_at_front
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_system_prompt_injected_at_front():
    """路由配置有 system_prompt 时，注入到消息列表首位"""
    from src.routes.chat import _inject_system_prompt

    body = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hello"}],
    }
    route_config = {"system_prompt": "You are a helpful assistant."}

    with patch("src.routes.chat.get_route_config", return_value=route_config):
        await _inject_system_prompt("gpt-4o", body)

    assert body["messages"][0]["role"] == "system"
    assert body["messages"][0]["content"] == "You are a helpful assistant."
    assert body["messages"][1] == {"role": "user", "content": "hello"}


@pytest.mark.asyncio
async def test_system_prompt_replaces_existing_system_message():
    """消息列表首条已是 system 时，替换而非插入"""
    from src.routes.chat import _inject_system_prompt

    body = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": "old prompt"},
            {"role": "user", "content": "hello"},
        ],
    }
    route_config = {"system_prompt": "new prompt"}

    with patch("src.routes.chat.get_route_config", return_value=route_config):
        await _inject_system_prompt("gpt-4o", body)

    assert len(body["messages"]) == 2
    assert body["messages"][0]["content"] == "new prompt"


@pytest.mark.asyncio
async def test_no_system_prompt_when_route_config_empty():
    """路由配置无 system_prompt 时，消息列表不变"""
    from src.routes.chat import _inject_system_prompt

    original_messages = [{"role": "user", "content": "hello"}]
    body = {"model": "gpt-4o", "messages": list(original_messages)}

    with patch("src.routes.chat.get_route_config", return_value=None):
        await _inject_system_prompt("gpt-4o", body)

    assert body["messages"] == original_messages
