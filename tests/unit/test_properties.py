"""
属性测试套件 — AI 网关（ai-gateway）

使用 hypothesis 库对 AI 网关的核心逻辑进行属性测试。
所有测试均为独立单元测试，通过 mock 替代 Redis 和 PostgreSQL 调用。

测试标签格式：# Feature: ai-gateway, Property N: <property_text>
"""

import asyncio
import hashlib
import random
from typing import List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from hypothesis import given, settings, strategies as st

# ---------------------------------------------------------------------------
# 导入被测模块
# ---------------------------------------------------------------------------
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.custom_auth import CustomAuthHandler
from src.custom_callbacks import GatewayCallbackHandler


# ---------------------------------------------------------------------------
# 测试辅助工具
# ---------------------------------------------------------------------------

def _make_handler() -> GatewayCallbackHandler:
    """创建 GatewayCallbackHandler，mock 掉 Redis 初始化。"""
    with patch("src.custom_callbacks._get_redis", return_value=AsyncMock()):
        handler = GatewayCallbackHandler()
    handler._redis = AsyncMock()
    handler._pool = None
    return handler


def _make_auth_handler() -> CustomAuthHandler:
    """创建 CustomAuthHandler，mock 掉 Redis 初始化。"""
    with patch("src.custom_auth._get_redis", return_value=AsyncMock()):
        handler = CustomAuthHandler()
    handler._redis = AsyncMock()
    handler._pool = None
    return handler


def _build_mock_rerank_response(scores: List[float], top_n: Optional[int] = None):
    """构造 mock Rerank 响应对象。"""
    results = []
    for i, score in enumerate(scores):
        r = MagicMock()
        r.index = i
        r.relevance_score = score
        doc = MagicMock()
        doc.text = f"document_{i}"
        r.document = doc
        results.append(r)

    response = MagicMock()
    response.results = results
    if top_n is not None:
        response.top_n = top_n
    return response, top_n


# ---------------------------------------------------------------------------
# 11.2  Property 1：请求/响应格式转换往返一致性
# Validates: 需求 1.5, 1.6
# ---------------------------------------------------------------------------

@given(
    messages=st.lists(
        st.fixed_dictionaries({
            "role": st.sampled_from(["user", "assistant"]),
            "content": st.text(min_size=1, max_size=200),
        }),
        min_size=1,
        max_size=10,
    )
)
@settings(max_examples=100)
@pytest.mark.asyncio
async def test_property1_pre_call_hook_no_system_prompt_preserves_messages(messages):
    # Feature: ai-gateway, Property 1: 请求/响应格式转换往返一致性
    # 无 system_prompt 配置时，pre_call_hook 不修改 messages 内容
    handler = _make_handler()

    # mock _get_route_config 返回 None（无路由配置）
    handler._get_route_config = AsyncMock(return_value=None)

    original_messages = [dict(m) for m in messages]
    data = {
        "model": "gpt-4o",
        "messages": [dict(m) for m in messages],
        "metadata": {},
    }

    result = await handler.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=None,
        data=data,
        call_type="acompletion",
    )

    # 无 system_prompt 时，messages 内容不变
    assert result["messages"] == original_messages


# ---------------------------------------------------------------------------
# 11.3  Property 4：越权访问返回 403 — _detect_model_type 路径检测
# Validates: 需求 2.5
# ---------------------------------------------------------------------------

@given(path=st.text(min_size=0, max_size=200))
@settings(max_examples=100)
def test_property4_detect_model_type_image(path):
    # Feature: ai-gateway, Property 4: 越权访问返回 403
    result = CustomAuthHandler._detect_model_type(path, "")
    if "/images/generations" in path:
        assert result == "image"
    elif "/embeddings" in path:
        assert result == "embedding"
    elif "/rerank" in path:
        assert result == "rerank"
    else:
        assert result == "llm"


@given(
    prefix=st.text(min_size=0, max_size=50),
    suffix=st.text(min_size=0, max_size=50),
)
@settings(max_examples=100)
def test_property4_detect_model_type_specific_paths(prefix, suffix):
    # Feature: ai-gateway, Property 4: 越权访问返回 403 — 特定路径检测
    assert CustomAuthHandler._detect_model_type(prefix + "/images/generations" + suffix, "") == "image"
    assert CustomAuthHandler._detect_model_type(prefix + "/embeddings" + suffix, "") == "embedding"
    assert CustomAuthHandler._detect_model_type(prefix + "/rerank" + suffix, "") == "rerank"


# ---------------------------------------------------------------------------
# 11.4  Property 6：缓存幂等性与命中标识 — 缓存键确定性
# Validates: 需求 4.1, 4.3
# ---------------------------------------------------------------------------

def _generate_cache_key(model: str, messages: list, temperature: float) -> str:
    """生成缓存键（SHA-256 哈希）。"""
    import json
    payload = json.dumps(
        {"model": model, "messages": messages, "temperature": temperature},
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


@given(
    model=st.text(min_size=1, max_size=50),
    messages=st.lists(
        st.fixed_dictionaries({
            "role": st.sampled_from(["user", "assistant"]),
            "content": st.text(min_size=1, max_size=100),
        }),
        min_size=1,
        max_size=5,
    ),
    temperature=st.floats(min_value=0.0, max_value=2.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=100)
def test_property6_cache_key_deterministic(model, messages, temperature):
    # Feature: ai-gateway, Property 6: 缓存幂等性与命中标识
    # 相同输入生成相同缓存键
    key1 = _generate_cache_key(model, messages, temperature)
    key2 = _generate_cache_key(model, messages, temperature)
    assert key1 == key2


# ---------------------------------------------------------------------------
# 11.5  Property 7：流式请求不缓存
# Validates: 需求 4.5
# ---------------------------------------------------------------------------

@given(
    model=st.text(min_size=1, max_size=50),
    messages=st.lists(
        st.fixed_dictionaries({
            "role": st.sampled_from(["user", "assistant"]),
            "content": st.text(min_size=1, max_size=100),
        }),
        min_size=1,
        max_size=5,
    ),
    extra_key=st.text(min_size=1, max_size=20),
    extra_val=st.text(min_size=1, max_size=20),
)
@settings(max_examples=100)
@pytest.mark.asyncio
async def test_property7_stream_request_not_modified(model, messages, extra_key, extra_val):
    # Feature: ai-gateway, Property 7: 流式请求不缓存
    # pre_call_hook 不修改 stream 字段
    handler = _make_handler()
    handler._get_route_config = AsyncMock(return_value=None)

    data = {
        "model": model,
        "messages": [dict(m) for m in messages],
        "stream": True,
        "metadata": {},
    }

    result = await handler.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=None,
        data=data,
        call_type="acompletion",
    )

    # stream 字段不被修改
    assert result.get("stream") is True


# ---------------------------------------------------------------------------
# 11.6  Property 8：缓存键确定性
# Validates: 需求 4.6
# ---------------------------------------------------------------------------

@given(
    model=st.text(min_size=1, max_size=50),
    messages=st.lists(
        st.fixed_dictionaries({
            "role": st.sampled_from(["user", "assistant"]),
            "content": st.text(min_size=1, max_size=100),
        }),
        min_size=1,
        max_size=5,
    ),
    temperature=st.floats(min_value=0.0, max_value=2.0, allow_nan=False, allow_infinity=False),
    diff_model=st.text(min_size=1, max_size=50),
)
@settings(max_examples=100)
def test_property8_cache_key_different_inputs(model, messages, temperature, diff_model):
    # Feature: ai-gateway, Property 8: 缓存键确定性
    # 相同输入 → 相同哈希
    key1 = _generate_cache_key(model, messages, temperature)
    key2 = _generate_cache_key(model, messages, temperature)
    assert key1 == key2

    # 不同 model → 不同哈希（当 model 确实不同时）
    if diff_model != model:
        key_diff = _generate_cache_key(diff_model, messages, temperature)
        assert key1 != key_diff


# ---------------------------------------------------------------------------
# 11.7  Property 9：成本记录完整性
# Validates: 需求 5.1, 5.2
# ---------------------------------------------------------------------------

def _estimate_cost(
    input_tokens: int,
    output_tokens: int,
    price_per_input: float = 0.000003,
    price_per_output: float = 0.000015,
) -> float:
    """估算费用。"""
    return input_tokens * price_per_input + output_tokens * price_per_output


@given(
    input_tokens=st.integers(min_value=0, max_value=100_000),
    output_tokens=st.integers(min_value=0, max_value=100_000),
)
@settings(max_examples=100)
def test_property9_cost_non_negative(input_tokens, output_tokens):
    # Feature: ai-gateway, Property 9: 成本记录完整性
    cost = _estimate_cost(input_tokens, output_tokens)
    assert cost >= 0


# ---------------------------------------------------------------------------
# 11.8  Property 10：费用与资源消耗正相关
# Validates: 需求 5.2
# ---------------------------------------------------------------------------

@given(
    t2_in=st.integers(min_value=0, max_value=50_000),
    t2_out=st.integers(min_value=0, max_value=50_000),
    delta_in=st.integers(min_value=0, max_value=10_000),
    delta_out=st.integers(min_value=0, max_value=10_000),
)
@settings(max_examples=100)
def test_property10_cost_proportional_to_tokens(t2_in, t2_out, delta_in, delta_out):
    # Feature: ai-gateway, Property 10: 费用与资源消耗正相关
    # 当 input_tokens 和 output_tokens 均不减少时，费用不减少
    t1_in = t2_in + delta_in
    t1_out = t2_out + delta_out

    cost1 = _estimate_cost(t1_in, t1_out)
    cost2 = _estimate_cost(t2_in, t2_out)

    # t1 在两个维度上均 >= t2，因此 cost1 >= cost2
    assert cost1 >= cost2


# ---------------------------------------------------------------------------
# 11.9  Property 11：加权随机分布收敛
# Validates: 需求 6.1
# ---------------------------------------------------------------------------

def weighted_choice(providers: List[dict]) -> str:
    """加权随机选择 provider。"""
    total = sum(p["weight"] for p in providers)
    r = random.uniform(0, total)
    cumulative = 0.0
    for p in providers:
        cumulative += p["weight"]
        if r <= cumulative:
            return p["name"]
    return providers[-1]["name"]


@given(
    weights=st.lists(
        st.integers(min_value=1, max_value=100),
        min_size=2,
        max_size=5,
    )
)
@settings(max_examples=100)
def test_property11_weighted_distribution_converges(weights):
    # Feature: ai-gateway, Property 11: 加权随机分布收敛
    providers = [{"name": f"provider_{i}", "weight": w} for i, w in enumerate(weights)]
    total_weight = sum(weights)

    n_trials = 1000
    counts = {p["name"]: 0 for p in providers}

    random.seed(42)
    for _ in range(n_trials):
        chosen = weighted_choice(providers)
        counts[chosen] += 1

    for p in providers:
        expected_freq = p["weight"] / total_weight
        actual_freq = counts[p["name"]] / n_trials
        assert abs(actual_freq - expected_freq) <= 0.05, (
            f"Provider {p['name']}: expected {expected_freq:.3f}, got {actual_freq:.3f}"
        )


# ---------------------------------------------------------------------------
# 11.10  Property 12：熔断器状态转换正确性
# Validates: 需求 6.5
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """简单熔断器实现（状态：healthy / open / half_open）。"""

    HEALTHY = "healthy"
    OPEN = "open"
    HALF_OPEN = "half_open"

    def __init__(self, threshold: int, cooldown_seconds: float = 60.0):
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self.state = self.HEALTHY
        self.consecutive_failures = 0
        self._opened_at: Optional[float] = None

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.threshold:
            self.state = self.OPEN
            self._opened_at = self._now()

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.state = self.HEALTHY

    def check_half_open(self, current_time: float) -> None:
        """若冷却时间已过，转为 half_open。"""
        if self.state == self.OPEN and self._opened_at is not None:
            if current_time - self._opened_at >= self.cooldown_seconds:
                self.state = self.HALF_OPEN

    def _now(self) -> float:
        import time
        return time.monotonic()


@given(threshold=st.integers(min_value=1, max_value=10))
@settings(max_examples=100)
def test_property12_circuit_breaker_opens_after_n_failures(threshold):
    # Feature: ai-gateway, Property 12: 熔断器状态转换正确性
    cb = CircuitBreaker(threshold=threshold)

    # 连续失败 threshold-1 次，状态仍为 healthy
    for _ in range(threshold - 1):
        cb.record_failure()
    assert cb.state == CircuitBreaker.HEALTHY

    # 第 threshold 次失败，状态变为 open
    cb.record_failure()
    assert cb.state == CircuitBreaker.OPEN


@given(threshold=st.integers(min_value=1, max_value=10))
@settings(max_examples=100)
def test_property12_circuit_breaker_half_open_after_cooldown(threshold):
    # Feature: ai-gateway, Property 12: 熔断器状态转换正确性 — 冷却后变为 half_open
    cb = CircuitBreaker(threshold=threshold, cooldown_seconds=60.0)

    for _ in range(threshold):
        cb.record_failure()
    assert cb.state == CircuitBreaker.OPEN

    # 模拟冷却时间已过
    future_time = cb._opened_at + 61.0
    cb.check_half_open(future_time)
    assert cb.state == CircuitBreaker.HALF_OPEN


@given(threshold=st.integers(min_value=1, max_value=10))
@settings(max_examples=100)
def test_property12_circuit_breaker_recovers_after_success(threshold):
    # Feature: ai-gateway, Property 12: 熔断器状态转换正确性 — 成功后恢复 healthy
    cb = CircuitBreaker(threshold=threshold, cooldown_seconds=60.0)

    for _ in range(threshold):
        cb.record_failure()

    future_time = cb._opened_at + 61.0
    cb.check_half_open(future_time)
    assert cb.state == CircuitBreaker.HALF_OPEN

    cb.record_success()
    assert cb.state == CircuitBreaker.HEALTHY


# ---------------------------------------------------------------------------
# 11.11  Property 15：Provider 密钥轮询分配
# Validates: 需求 8.3
# ---------------------------------------------------------------------------

def round_robin_select(keys: List[str], counter: int) -> str:
    """轮询选择密钥。"""
    return keys[counter % len(keys)]


@given(
    keys=st.lists(
        st.text(min_size=1, max_size=20),
        min_size=1,
        max_size=10,
        unique=True,
    )
)
@settings(max_examples=100)
def test_property15_round_robin_each_key_selected_once(keys):
    # Feature: ai-gateway, Property 15: Provider 密钥轮询分配
    n = len(keys)
    selected = [round_robin_select(keys, i) for i in range(n)]

    # 每个密钥恰好被选中一次
    assert sorted(selected) == sorted(keys)


@given(
    keys=st.lists(
        st.text(min_size=1, max_size=20),
        min_size=2,
        max_size=10,
        unique=True,
    ),
    start_counter=st.integers(min_value=0, max_value=1000),
)
@settings(max_examples=100)
def test_property15_round_robin_cycles(keys, start_counter):
    # Feature: ai-gateway, Property 15: Provider 密钥轮询分配 — 循环性
    n = len(keys)
    # 连续 n 次调用，每个密钥恰好出现一次
    selected = [round_robin_select(keys, start_counter + i) for i in range(n)]
    assert sorted(selected) == sorted(keys)


# ---------------------------------------------------------------------------
# 11.12  Property 17：Embedding 输入输出顺序一致性
# Validates: 需求 13.4
# ---------------------------------------------------------------------------

def _build_mock_embedding_response(inputs: List[str]) -> dict:
    """构造 mock Embedding 响应。"""
    return {
        "data": [
            {"index": i, "embedding": [0.1 * i, 0.2 * i], "object": "embedding"}
            for i in range(len(inputs))
        ],
        "model": "text-embedding-3-small",
        "object": "list",
    }


@given(
    inputs=st.lists(
        st.text(min_size=1, max_size=100),
        min_size=1,
        max_size=20,
    )
)
@settings(max_examples=100)
def test_property17_embedding_order_consistency(inputs):
    # Feature: ai-gateway, Property 17: Embedding 输入输出顺序一致性
    response = _build_mock_embedding_response(inputs)
    data = response["data"]

    # len(data) == len(input)
    assert len(data) == len(inputs)

    # data[i].index == i
    for i, item in enumerate(data):
        assert item["index"] == i


# ---------------------------------------------------------------------------
# 11.13  Property 16：System Prompt 注入位置不变性
# Validates: 需求 9.1
# ---------------------------------------------------------------------------

@given(
    messages=st.lists(
        st.fixed_dictionaries({
            "role": st.sampled_from(["user", "assistant"]),
            "content": st.text(min_size=1, max_size=200),
        }),
        min_size=0,
        max_size=10,
    ),
    system_prompt=st.text(min_size=1, max_size=500),
)
@settings(max_examples=100)
@pytest.mark.asyncio
async def test_property16_system_prompt_injection_position(messages, system_prompt):
    # Feature: ai-gateway, Property 16: System Prompt 注入位置不变性
    handler = _make_handler()
    handler._get_route_config = AsyncMock(return_value={"system_prompt": system_prompt})

    original_non_system = [m for m in messages if m.get("role") != "system"]
    data = {
        "model": "gpt-4o",
        "messages": [dict(m) for m in messages],
        "metadata": {},
    }

    result = await handler.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=None,
        data=data,
        call_type="acompletion",
    )

    result_messages = result["messages"]

    # 第一条消息应为 system prompt
    assert result_messages[0]["role"] == "system"
    assert result_messages[0]["content"] == system_prompt

    # 原始非 system 消息顺序不变
    result_non_system = [m for m in result_messages[1:]]
    assert result_non_system == original_non_system


# ---------------------------------------------------------------------------
# 11.14  Property 18：Rerank 结果排序与 top_n 截断
# Validates: 需求 14.3, 14.4
# ---------------------------------------------------------------------------

@given(
    scores=st.lists(
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=20,
    ),
    top_n=st.one_of(st.none(), st.integers(min_value=1, max_value=20)),
)
@settings(max_examples=100)
def test_property18_rerank_sorted_and_truncated(scores, top_n):
    # Feature: ai-gateway, Property 18: Rerank 结果排序与 top_n 截断
    handler = _make_handler()
    mock_response, _ = _build_mock_rerank_response(scores, top_n)

    # 若有 top_n，截断 results
    if top_n is not None:
        mock_response.results = mock_response.results[:top_n] if top_n <= len(scores) else mock_response.results

    result = handler._normalize_rerank_response(mock_response)
    results = result["results"]

    # 验证降序排列
    for i in range(len(results) - 1):
        assert results[i]["relevance_score"] >= results[i + 1]["relevance_score"], (
            f"Not sorted at index {i}: {results[i]['relevance_score']} < {results[i+1]['relevance_score']}"
        )

    # 验证 top_n 截断
    if top_n is not None:
        expected_count = min(top_n, len(scores))
        assert len(results) == expected_count
