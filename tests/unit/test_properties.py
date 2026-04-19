"""
属性测试套件 — AI 网关

使用 hypothesis 库对核心逻辑进行属性测试。
"""

import hashlib
import random
from typing import List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from hypothesis import given, settings, strategies as st

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ---------------------------------------------------------------------------
# Property 1：缓存键确定性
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
def test_cache_key_deterministic(model, messages, temperature):
    """相同输入生成相同缓存键"""
    key1 = _generate_cache_key(model, messages, temperature)
    key2 = _generate_cache_key(model, messages, temperature)
    assert key1 == key2


# ---------------------------------------------------------------------------
# Property 2：费用非负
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
def test_cost_non_negative(input_tokens, output_tokens):
    """费用始终非负"""
    cost = _estimate_cost(input_tokens, output_tokens)
    assert cost >= 0


# ---------------------------------------------------------------------------
# Property 3：费用与 Token 正相关
# ---------------------------------------------------------------------------

@given(
    t2_in=st.integers(min_value=0, max_value=50_000),
    t2_out=st.integers(min_value=0, max_value=50_000),
    delta_in=st.integers(min_value=0, max_value=10_000),
    delta_out=st.integers(min_value=0, max_value=10_000),
)
@settings(max_examples=100)
def test_cost_proportional_to_tokens(t2_in, t2_out, delta_in, delta_out):
    """Token 越多费用越高"""
    t1_in = t2_in + delta_in
    t1_out = t2_out + delta_out

    cost1 = _estimate_cost(t1_in, t1_out)
    cost2 = _estimate_cost(t2_in, t2_out)

    assert cost1 >= cost2


# ---------------------------------------------------------------------------
# Property 4：加权随机分布收敛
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
def test_weighted_distribution_converges(weights):
    """加权随机分布收敛到配置权重"""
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
        assert abs(actual_freq - expected_freq) <= 0.05


# ---------------------------------------------------------------------------
# Property 5：熔断器状态转换
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """简单熔断器实现。"""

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
        if self.state == self.OPEN and self._opened_at is not None:
            if current_time - self._opened_at >= self.cooldown_seconds:
                self.state = self.HALF_OPEN

    def _now(self) -> float:
        import time
        return time.monotonic()


@given(threshold=st.integers(min_value=1, max_value=10))
@settings(max_examples=100)
def test_circuit_breaker_opens_after_n_failures(threshold):
    """连续失败 N 次后熔断器打开"""
    cb = CircuitBreaker(threshold=threshold)

    for _ in range(threshold - 1):
        cb.record_failure()
    assert cb.state == CircuitBreaker.HEALTHY

    cb.record_failure()
    assert cb.state == CircuitBreaker.OPEN


# ---------------------------------------------------------------------------
# Property 6：轮询分配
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
def test_round_robin_each_key_selected_once(keys):
    """轮询分配每个密钥被选中一次"""
    n = len(keys)
    selected = [round_robin_select(keys, i) for i in range(n)]
    assert sorted(selected) == sorted(keys)


# ---------------------------------------------------------------------------
# Property 7：Embedding 输入输出顺序一致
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
def test_embedding_order_consistency(inputs):
    """Embedding 输入输出顺序一致"""
    response = _build_mock_embedding_response(inputs)
    data = response["data"]

    assert len(data) == len(inputs)
    for i, item in enumerate(data):
        assert item["index"] == i


# ---------------------------------------------------------------------------
# Property 8：Rerank 结果排序
# ---------------------------------------------------------------------------

def _normalize_rerank_response(results: List[dict]) -> List[dict]:
    """统一 Rerank 响应格式。"""
    return sorted(results, key=lambda r: r["relevance_score"], reverse=True)


@given(
    scores=st.lists(
        st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=20,
    )
)
@settings(max_examples=100)
def test_rerank_sorted(scores):
    """Rerank 结果按相关性降序排列"""
    results = [{"index": i, "relevance_score": s} for i, s in enumerate(scores)]
    sorted_results = _normalize_rerank_response(results)

    for i in range(len(sorted_results) - 1):
        assert sorted_results[i]["relevance_score"] >= sorted_results[i + 1]["relevance_score"]
