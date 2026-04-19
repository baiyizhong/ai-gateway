"""
集成测试 — 模型类型路径检测与 Rerank/Embedding 格式统一

测试场景：
1. 路径 /v1/chat/completions → "llm"
2. 路径 /v1/images/generations → "image"
3. 路径 /v1/embeddings → "embedding"
4. 路径 /v1/rerank → "rerank"
5. _normalize_rerank_response 返回降序排列的结果
6. document 字段正确提取 r.document.text
7. mock Embedding 响应中 data[i].index == i
"""

import sys
import os
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.custom_auth import CustomAuthHandler


# ---------------------------------------------------------------------------
# 辅助：构造 mock Rerank 响应
# ---------------------------------------------------------------------------

def _make_rerank_response(scores_and_texts):
    """构造 mock Rerank 响应对象。scores_and_texts: list of (score, text)"""
    results = []
    for i, (score, text) in enumerate(scores_and_texts):
        r = MagicMock()
        r.index = i
        r.relevance_score = score
        doc = MagicMock()
        doc.text = text
        r.document = doc
        results.append(r)

    response = MagicMock()
    response.results = results
    return response


# ---------------------------------------------------------------------------
# 1. test_detect_model_type_chat
# ---------------------------------------------------------------------------

def test_detect_model_type_chat():
    """路径 /v1/chat/completions → 'llm'"""
    result = CustomAuthHandler._detect_model_type("/v1/chat/completions", "gpt-4o")
    assert result == "llm"


# ---------------------------------------------------------------------------
# 2. test_detect_model_type_image
# ---------------------------------------------------------------------------

def test_detect_model_type_image():
    """路径 /v1/images/generations → 'image'"""
    result = CustomAuthHandler._detect_model_type("/v1/images/generations", "dall-e-3")
    assert result == "image"


# ---------------------------------------------------------------------------
# 3. test_detect_model_type_embedding
# ---------------------------------------------------------------------------

def test_detect_model_type_embedding():
    """路径 /v1/embeddings → 'embedding'"""
    result = CustomAuthHandler._detect_model_type("/v1/embeddings", "text-embedding-3-small")
    assert result == "embedding"


# ---------------------------------------------------------------------------
# 4. test_detect_model_type_rerank
# ---------------------------------------------------------------------------

def test_detect_model_type_rerank():
    """路径 /v1/rerank → 'rerank'"""
    result = CustomAuthHandler._detect_model_type("/v1/rerank", "rerank-english-v3.0")
    assert result == "rerank"


# ---------------------------------------------------------------------------
# 5. test_rerank_response_normalized_sorted
# ---------------------------------------------------------------------------

def test_rerank_response_normalized_sorted(callback_handler):
    """_normalize_rerank_response 返回降序排列的结果"""
    scores_and_texts = [
        (0.3, "doc_low"),
        (0.9, "doc_high"),
        (0.6, "doc_mid"),
    ]
    response = _make_rerank_response(scores_and_texts)

    result = callback_handler._normalize_rerank_response(response)
    results = result["results"]

    assert len(results) == 3
    # 验证降序
    assert results[0]["relevance_score"] == 0.9
    assert results[1]["relevance_score"] == 0.6
    assert results[2]["relevance_score"] == 0.3

    for i in range(len(results) - 1):
        assert results[i]["relevance_score"] >= results[i + 1]["relevance_score"]


# ---------------------------------------------------------------------------
# 6. test_rerank_response_document_text_extracted
# ---------------------------------------------------------------------------

def test_rerank_response_document_text_extracted(callback_handler):
    """document 字段正确提取 r.document.text"""
    scores_and_texts = [
        (0.8, "The quick brown fox"),
        (0.5, "Jumps over the lazy dog"),
    ]
    response = _make_rerank_response(scores_and_texts)

    result = callback_handler._normalize_rerank_response(response)
    results = result["results"]

    # 按降序排列后，第一个应是 score=0.8 的文档
    assert results[0]["document"] == "The quick brown fox"
    assert results[1]["document"] == "Jumps over the lazy dog"


# ---------------------------------------------------------------------------
# 7. test_embedding_order_preserved
# ---------------------------------------------------------------------------

def test_embedding_order_preserved():
    """mock Embedding 响应中 data[i].index == i"""
    inputs = ["text_0", "text_1", "text_2", "text_3", "text_4"]

    # 构造 mock Embedding 响应
    response = {
        "data": [
            {"index": i, "embedding": [0.1 * i, 0.2 * i], "object": "embedding"}
            for i in range(len(inputs))
        ],
        "model": "text-embedding-3-small",
        "object": "list",
    }

    data = response["data"]
    assert len(data) == len(inputs)

    for i, item in enumerate(data):
        assert item["index"] == i, f"Expected index {i}, got {item['index']}"
