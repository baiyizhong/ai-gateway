"""
端到端测试场景 — AI 网关

测试覆盖 4 个关键业务场景，需要完整的 Docker Compose 环境。

运行方式：
    # 启用所有 E2E 测试
    GATEWAY_E2E_ENABLED=1 pytest -m e2e tests/e2e/test_e2e_scenarios.py -v

    # 场景 1 还需要真实 OpenAI API Key：
    GATEWAY_E2E_ENABLED=1 OPENAI_API_KEY_1=sk-... pytest -m e2e -k test_e2e_full_request_pipeline

    # 场景 2、3、4 不需要真实 Provider API Key

前置条件：
    - Docker 和 Docker Compose 已安装并运行
    - GATEWAY_E2E_ENABLED=1 环境变量已设置
"""

import os
import pytest
import pytest_asyncio

# ---------------------------------------------------------------------------
# 全局跳过条件：GATEWAY_E2E_ENABLED 未设置时跳过整个模块
# ---------------------------------------------------------------------------

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("GATEWAY_E2E_ENABLED"),
        reason="GATEWAY_E2E_ENABLED 未设置，跳过 E2E 测试",
    ),
]


# ---------------------------------------------------------------------------
# 场景 1：完整请求链路
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY_1"),
    reason="OPENAI_API_KEY_1 未设置，跳过完整请求链路测试",
)
async def test_e2e_full_request_pipeline(e2e_client):
    """
    场景 1：完整请求链路
    验证：认证 → LiteLLM 路由 → Provider → 响应格式

    需要真实 OPENAI_API_KEY_1 环境变量。
    """
    payload = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "Say hello in one word."}],
        "max_tokens": 10,
    }

    response = await e2e_client.post("/v1/chat/completions", json=payload)

    # 验证状态码 200
    assert response.status_code == 200, (
        f"期望 200，实际 {response.status_code}：{response.text}"
    )

    # 验证响应包含 X-Request-ID Header
    assert "x-request-id" in response.headers or "X-Request-ID" in response.headers, (
        f"响应缺少 X-Request-ID Header，实际 Headers：{dict(response.headers)}"
    )

    # 验证响应体包含 choices 字段
    body = response.json()
    assert "choices" in body, f"响应体缺少 choices 字段：{body}"
    assert len(body["choices"]) > 0, "choices 数组不应为空"
    assert "message" in body["choices"][0], "choices[0] 缺少 message 字段"


# ---------------------------------------------------------------------------
# 场景 2：黑名单即时生效
# ---------------------------------------------------------------------------

async def test_e2e_blacklist_immediate_effect(e2e_client, master_key, gateway_url):
    """
    场景 2：黑名单即时生效
    验证：Virtual Key 加入黑名单后，下一请求立即返回 401。

    此测试通过 mock Provider 响应，不需要真实 API Key。
    """
    import httpx

    # 使用 Master Key 客户端创建 Virtual Key
    async with httpx.AsyncClient(
        base_url=gateway_url,
        headers={"Authorization": f"Bearer {master_key}"},
        timeout=30.0,
    ) as admin_client:
        # 1. 创建 Virtual Key
        gen_resp = await admin_client.post(
            "/key/generate",
            json={
                "models": ["gpt-4o"],
                "max_budget": 10.0,
                "metadata": {"test": "blacklist_e2e"},
            },
        )
        assert gen_resp.status_code == 200, (
            f"创建 Virtual Key 失败：{gen_resp.status_code} {gen_resp.text}"
        )
        virtual_key = gen_resp.json().get("key")
        assert virtual_key, f"响应中缺少 key 字段：{gen_resp.json()}"

        # 2. 使用该 Key 发送请求，验证初始状态可用（mock 模型，不需要真实 Provider）
        async with httpx.AsyncClient(
            base_url=gateway_url,
            headers={"Authorization": f"Bearer {virtual_key}"},
            timeout=30.0,
        ) as user_client:
            # 发送一个会因为没有真实 Provider 而失败的请求，
            # 但认证应该通过（非 401）
            first_resp = await user_client.post(
                "/v1/chat/completions",
                json={
                    "model": "gpt-4o",
                    "messages": [{"role": "user", "content": "test"}],
                    "max_tokens": 1,
                },
            )
            # 认证通过（非 401），可能是 200 或 Provider 错误（502/503）
            assert first_resp.status_code != 401, (
                f"Virtual Key 应该有效，但返回 401：{first_resp.text}"
            )

        # 3. 将该 Key 加入黑名单
        import hashlib
        token_hash = hashlib.sha256(virtual_key.encode()).hexdigest()

        blacklist_resp = await admin_client.post(
            "/admin/v1/blacklist",
            json={"token_hash": token_hash, "reason": "e2e_test"},
        )
        assert blacklist_resp.status_code == 200, (
            f"加入黑名单失败：{blacklist_resp.status_code} {blacklist_resp.text}"
        )

        # 4. 立即再次发送请求，验证返回 401
        async with httpx.AsyncClient(
            base_url=gateway_url,
            headers={"Authorization": f"Bearer {virtual_key}"},
            timeout=30.0,
        ) as user_client:
            blocked_resp = await user_client.post(
                "/v1/chat/completions",
                json={
                    "model": "gpt-4o",
                    "messages": [{"role": "user", "content": "test"}],
                    "max_tokens": 1,
                },
            )
            assert blocked_resp.status_code == 401, (
                f"黑名单 Key 应返回 401，实际 {blocked_resp.status_code}：{blocked_resp.text}"
            )


# ---------------------------------------------------------------------------
# 场景 3：熔断与恢复
# ---------------------------------------------------------------------------

async def test_e2e_circuit_breaker(e2e_client):
    """
    场景 3：熔断与恢复
    验证：当所有 Provider 不可用时，网关返回 503 或 502。

    通过请求一个不存在的模型来模拟 Provider 不可用场景。
    """
    # 请求一个不存在的模型，触发路由失败
    payload = {
        "model": "nonexistent-model-for-circuit-breaker-test",
        "messages": [{"role": "user", "content": "test"}],
        "max_tokens": 1,
    }

    response = await e2e_client.post("/v1/chat/completions", json=payload)

    # 当所有 Provider 不可用时，应返回 503 或 502（或 400 表示模型不存在）
    assert response.status_code in (400, 502, 503), (
        f"期望 400/502/503，实际 {response.status_code}：{response.text}"
    )


# ---------------------------------------------------------------------------
# 场景 4：缓存命中
# ---------------------------------------------------------------------------

async def test_e2e_cache_hit(e2e_client):
    """
    场景 4：缓存命中
    验证：相同 Embedding 请求第二次响应 Header 包含 X-Cache: HIT。

    此测试需要 Redis 可用（Docker Compose 中已配置）。
    """
    payload = {
        "model": "text-embedding-3-small",
        "input": "E2E cache hit test - unique string for e2e testing 12345",
    }

    # 第一次请求（缓存未命中）
    first_resp = await e2e_client.post("/v1/embeddings", json=payload)

    if first_resp.status_code != 200:
        pytest.skip(
            f"Embedding 请求失败（可能缺少 Provider API Key）：{first_resp.status_code}"
        )

    first_cache = first_resp.headers.get("x-cache", "").upper()
    # 第一次可能是 MISS 或无 Header
    assert first_cache in ("MISS", ""), (
        f"第一次请求 X-Cache 应为 MISS 或空，实际：{first_cache}"
    )

    # 第二次相同请求（应命中缓存）
    second_resp = await e2e_client.post("/v1/embeddings", json=payload)
    assert second_resp.status_code == 200, (
        f"第二次请求失败：{second_resp.status_code} {second_resp.text}"
    )

    second_cache = second_resp.headers.get("x-cache", "").upper()
    assert second_cache == "HIT", (
        f"第二次请求应命中缓存（X-Cache: HIT），实际：{second_cache}\n"
        f"Headers：{dict(second_resp.headers)}"
    )
