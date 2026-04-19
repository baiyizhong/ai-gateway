# 技术设计文档：AI 网关（ai-gateway）

## 概述

AI 网关基于 **LiteLLM Proxy Server** 构建，以 LiteLLM 为核心引擎，通过配置和扩展层满足所有业务需求。LiteLLM 是一个成熟的开源 Python AI 网关，原生支持 140+ LLM Provider、OpenAI 兼容接口、限流、缓存、成本追踪、负载均衡、熔断重试、Prometheus 指标等企业级能力，避免重复造轮子。

### 技术选型理由

| 能力 | 自研方案成本 | LiteLLM 原生支持 |
|------|------------|----------------|
| 140+ Provider 适配 | 极高（每个 Provider 单独适配） | ✅ 开箱即用 |
| OpenAI 兼容接口 | 高（需实现格式转换） | ✅ 原生兼容 |
| 限流（RPM/TPM） | 中（需实现滑动窗口） | ✅ Virtual Keys 内置 |
| Redis 缓存 | 中 | ✅ 内置 cache_params |
| 成本追踪 | 高（需维护定价表） | ✅ 内置 PostgreSQL 成本追踪 |
| 负载均衡 + 熔断 | 高 | ✅ 内置多策略 |
| Prometheus 指标 | 中 | ✅ /metrics 端点 |
| Admin UI | 高 | ✅ /ui 内置 |
| 流式响应 | 中 | ✅ SSE 透传 |

**技术栈：** Python 3.11 + LiteLLM Proxy + FastAPI（扩展层）+ Redis + PostgreSQL + Docker

### LiteLLM 原生能力映射

| 需求 | LiteLLM 配置方式 |
|------|----------------|
| 统一 API 接口（Chat/Images/Embeddings/Rerank） | `model_list` 配置 + 原生端点 |
| 认证（API Key） | `general_settings.master_key` + Virtual Keys |
| JWT 认证 | `general_settings.litellm_jwtauth` |
| 限流（RPM/TPM per key） | Virtual Key `rpm_limit` / `tpm_limit` |
| Redis 缓存 | `cache: true` + `cache_params` |
| 成本追踪 | `general_settings.store_model_in_db: true` + PostgreSQL |
| 负载均衡（加权随机） | `routing_strategy: weighted-pick` |
| 熔断/重试 | `num_retries` + `allowed_fails` |
| Prometheus 指标 | `litellm_settings.success_callback: ["prometheus"]` |
| 健康检查 | `/health` 端点（内置） |
| Admin UI | `/ui` 端点（内置） |
| 配置热更新 | `/model/update` Admin API + `config.yaml` 热重载 |
| Provider 密钥管理 | `environment_variables` + 加密存储 |

### 需要自定义扩展的部分

| 需求 | 扩展方式 | 说明 |
|------|---------|------|
| API Key 黑名单（撤销后即时生效） | Custom Auth Handler | LiteLLM Virtual Key 撤销有延迟，需 Redis 黑名单加速 |
| 按 Model_Type 差异化限流 | Custom Auth Handler | LiteLLM 限流粒度为 key 级别，需扩展到 key+model_type |
| System Prompt 注入 | Custom Callback（`CustomLogger`） | 在 `async_pre_call_hook` 中注入 |
| 请求 ID 透传（X-Request-ID） | Custom Callback | 在请求/响应中注入和透传 |
| API Key 脱敏日志 | Custom Callback | 覆盖默认日志行为 |
| Rerank 响应格式统一 | Custom Callback（`async_post_call_success_hook`） | 统一 Cohere 等 Provider 的响应格式 |
| 月度预算超限（HTTP 402） | Custom Auth Handler | 查询 PostgreSQL 累计费用 |
| Provider 密钥轮询 | `model_list` 多条目配置 | 同一 Provider 配置多个 key，LiteLLM 自动轮询 |


---

## 系统架构

```mermaid
graph TB
    Client["客户端应用"] -->|HTTP/HTTPS Bearer Token| NGINX

    subgraph GW["AI 网关（Docker Compose）"]
        direction TB
        NGINX["Nginx\n(TLS 终止 / 反向代理)"]

        subgraph LiteLLM["LiteLLM Proxy Core（Python）"]
            direction TB
            EP["原生端点\n/v1/chat/completions\n/v1/embeddings\n/v1/images/generations\n/v1/rerank"]
            VK["Virtual Keys\n(认证 + RPM/TPM 限流)"]
            LB_Core["负载均衡器\n(加权随机 / least-busy)"]
            CB_Core["熔断 + 重试\n(allowed_fails / num_retries)"]
            Cache_Core["Redis 缓存\n(cache_params)"]
            Cost_Core["成本追踪\n(PostgreSQL)"]
            Metrics_Core["Prometheus 指标\n(/metrics)"]
            Health_Core["健康检查\n(/health)"]
            AdminUI["Admin UI\n(/ui)"]
        end

        subgraph Ext["扩展层（Custom Handlers）"]
            direction TB
            AuthExt["CustomAuthHandler\n- 黑名单检查（Redis）\n- 按 Model_Type 限流\n- 月度预算检查"]
            CallbackExt["CustomCallbackHandler\n- System Prompt 注入\n- X-Request-ID 透传\n- API Key 脱敏日志\n- Rerank 响应格式统一"]
        end

        AdminAPI["Admin API 扩展\n/admin/v1/*\n(路由/密钥/限流/成本查询)"]
    end

    subgraph Providers["AI 提供商"]
        OAI["OpenAI\n(GPT-4o, DALL-E, Embeddings)"]
        ANT["Anthropic\n(Claude 3 系列)"]
        GEM["Google Gemini\n(Gemini 系列)"]
        COH["Cohere\n(Rerank 系列)"]
    end

    subgraph Storage["存储层"]
        PG["PostgreSQL\n(Virtual Keys / 成本记录 / 路由配置)"]
        RD["Redis\n(缓存 / 限流计数 / 黑名单)"]
    end

    NGINX --> LiteLLM
    LiteLLM --> Ext
    Ext --> AuthExt
    Ext --> CallbackExt
    LiteLLM --> LB_Core
    LB_Core --> OAI
    LB_Core --> ANT
    LB_Core --> GEM
    LB_Core --> COH
    VK --> PG
    Cost_Core --> PG
    Cache_Core --> RD
    AuthExt --> RD
    AdminAPI --> PG
```

### 请求处理流程

```mermaid
sequenceDiagram
    participant C as 客户端
    participant L as LiteLLM Proxy
    participant A as CustomAuthHandler
    participant CB as CustomCallbackHandler
    participant Cache as Redis 缓存
    participant LB as 负载均衡器
    participant P as Provider
    participant PG as PostgreSQL

    C->>L: POST /v1/chat/completions (Bearer token)
    L->>A: custom_auth() 认证鉴权
    A->>Cache: 查询黑名单
    A->>PG: 检查月度预算
    A-->>L: 认证通过 / 401 / 402 / 403
    L->>L: Virtual Key RPM/TPM 检查 → 429
    L->>CB: async_pre_call_hook()
    CB->>CB: 注入 System Prompt
    CB->>CB: 生成/透传 X-Request-ID
    L->>Cache: 查询缓存键
    alt 缓存命中
        Cache-->>C: 返回缓存响应 (X-Cache: HIT)
    else 缓存未命中
        L->>LB: 选择 Provider（加权随机）
        LB->>P: 转发请求（Provider 原生格式）
        P-->>LB: Provider 响应
        LB-->>L: 响应（含重试逻辑）
        L->>CB: async_post_call_success_hook()
        CB->>CB: 统一响应格式（Rerank）
        CB->>CB: 脱敏日志记录
        L->>Cache: 写入缓存 (X-Cache: MISS)
        L->>PG: 异步写入成本记录
        L-->>C: 返回标准格式响应
    end
```


---

## 组件与接口设计

### 3.1 LiteLLM 核心配置（config.yaml）

```yaml
# config.yaml - LiteLLM Proxy 主配置文件
model_list:
  # LLM / 多模态
  - model_name: gpt-4o
    litellm_params:
      model: openai/gpt-4o
      api_key: os.environ/OPENAI_API_KEY_1
  - model_name: gpt-4o
    litellm_params:
      model: openai/gpt-4o
      api_key: os.environ/OPENAI_API_KEY_2   # 多密钥轮询
  - model_name: claude-3-5-sonnet
    litellm_params:
      model: anthropic/claude-3-5-sonnet-20241022
      api_key: os.environ/ANTHROPIC_API_KEY
  - model_name: gemini-1.5-pro
    litellm_params:
      model: gemini/gemini-1.5-pro
      api_key: os.environ/GEMINI_API_KEY

  # 图片生成
  - model_name: dall-e-3
    litellm_params:
      model: openai/dall-e-3
      api_key: os.environ/OPENAI_API_KEY_1

  # Embedding
  - model_name: text-embedding-3-small
    litellm_params:
      model: openai/text-embedding-3-small
      api_key: os.environ/OPENAI_API_KEY_1
  - model_name: text-embedding-3-large
    litellm_params:
      model: openai/text-embedding-3-large
      api_key: os.environ/OPENAI_API_KEY_1
  - model_name: text-embedding-gecko
    litellm_params:
      model: gemini/text-embedding-004
      api_key: os.environ/GEMINI_API_KEY

  # Rerank
  - model_name: rerank-english-v3.0
    litellm_params:
      model: cohere/rerank-english-v3.0
      api_key: os.environ/COHERE_API_KEY
  - model_name: rerank-multilingual-v3.0
    litellm_params:
      model: cohere/rerank-multilingual-v3.0
      api_key: os.environ/COHERE_API_KEY

  # 负载均衡示例：多 Provider 加权随机
  - model_name: chat-balanced
    litellm_params:
      model: openai/gpt-4o
      api_key: os.environ/OPENAI_API_KEY_1
      weight: 70
  - model_name: chat-balanced
    litellm_params:
      model: anthropic/claude-3-5-sonnet-20241022
      api_key: os.environ/ANTHROPIC_API_KEY
      weight: 30

router_settings:
  routing_strategy: weighted-pick          # 加权随机
  num_retries: 3                           # 最大重试次数
  retry_after: 5                           # 重试间隔（秒）
  allowed_fails: 5                         # 熔断阈值（连续失败次数）
  cooldown_time: 60                        # 熔断冷却时间（秒）
  timeout: 30                              # 默认请求超时（秒）

litellm_settings:
  # 成功/失败回调
  success_callback:
    - prometheus
    - custom_callbacks.GatewayCallbackHandler
  failure_callback:
    - prometheus
    - custom_callbacks.GatewayCallbackHandler
  # 缓存配置
  cache: true
  cache_params:
    type: redis
    host: os.environ/REDIS_HOST
    port: 6379
    password: os.environ/REDIS_PASSWORD
    ttl: 3600                              # 默认 TTL（秒）
    supported_call_types:
      - acompletion
      - aembedding
      - aimage_generation
  # 日志
  json_logs: true
  log_raw_request_response: false          # 不记录原始请求（安全）

general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY
  database_url: os.environ/DATABASE_URL
  store_model_in_db: true                  # 将模型配置存入 DB，支持热更新
  # JWT 认证
  litellm_jwtauth:
    user_id_jwt_field: sub
    team_id_jwt_field: team_id
    user_email_jwt_field: email
    public_key_ttl: 600
  # 自定义认证处理器
  custom_auth: custom_auth.CustomAuthHandler
  # 禁用 UI（生产环境可选）
  # disable_admin_ui: true
```

### 3.2 Custom Auth Handler（认证扩展）

```python
# custom_auth.py
import hashlib
import time
from typing import Optional
from fastapi import Request
import redis.asyncio as aioredis
from litellm.proxy.proxy_server import UserAPIKeyAuth

redis_client = aioredis.from_url(os.environ["REDIS_URL"])

class CustomAuthHandler:
    """
    扩展 LiteLLM 认证逻辑：
    1. 黑名单检查（Redis）
    2. 按 Model_Type 差异化限流
    3. 月度预算超限检查（HTTP 402）
    """

    async def __call__(
        self, request: Request, api_key: str
    ) -> UserAPIKeyAuth:
        # 1. 提取 token（LiteLLM 已完成基础 Virtual Key 验证）
        token_hash = hashlib.sha256(api_key.encode()).hexdigest()

        # 2. 黑名单检查
        is_blacklisted = await redis_client.get(f"blacklist:{token_hash}")
        if is_blacklisted:
            raise HTTPException(status_code=401, detail="Token has been revoked")

        # 3. 按 Model_Type 限流检查
        request_body = await request.json()
        model = request_body.get("model", "")
        model_type = self._detect_model_type(request.url.path, model)
        await self._check_model_type_rate_limit(token_hash, model_type)

        # 4. 月度预算检查
        await self._check_monthly_budget(token_hash)

        # 返回 LiteLLM UserAPIKeyAuth 对象（继续正常流程）
        return UserAPIKeyAuth(api_key=api_key)

    def _detect_model_type(self, path: str, model: str) -> str:
        if "/images/generations" in path:
            return "image"
        if "/embeddings" in path:
            return "embedding"
        if "/rerank" in path:
            return "rerank"
        # 多模态检测由 Callback 层处理
        return "llm"

    async def _check_model_type_rate_limit(
        self, token_hash: str, model_type: str
    ) -> None:
        """使用 Redis 滑动窗口检查 model_type 级别限流"""
        key = f"ratelimit:{token_hash}:{model_type}:rpm"
        config = await self._get_rate_limit_config(token_hash, model_type)
        if config is None:
            return
        now_ms = int(time.time() * 1000)
        window_ms = 60_000
        pipe = redis_client.pipeline()
        pipe.zremrangebyscore(key, 0, now_ms - window_ms)
        pipe.zcard(key)
        pipe.zadd(key, {str(now_ms): now_ms})
        pipe.expire(key, 60)
        results = await pipe.execute()
        count = results[1]
        if count >= config["rpm_limit"]:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded for model type",
                headers={"Retry-After": "60"},
            )

    async def _check_monthly_budget(self, token_hash: str) -> None:
        """查询 PostgreSQL 当月累计费用，超预算返回 402"""
        # 实现略（查询 cost_records 表当月汇总）
        pass

    async def _get_rate_limit_config(
        self, token_hash: str, model_type: str
    ) -> Optional[dict]:
        """从 PostgreSQL 查询 model_type 级别限流配置（带 Redis 缓存）"""
        cache_key = f"rl_config:{token_hash}:{model_type}"
        cached = await redis_client.get(cache_key)
        if cached:
            return json.loads(cached)
        # 查询数据库...
        return None
```

### 3.3 Custom Callback Handler（请求/响应扩展）

```python
# custom_callbacks.py
import uuid
from litellm.integrations.custom_logger import CustomLogger
from litellm.proxy._types import UserAPIKeyAuth

class GatewayCallbackHandler(CustomLogger):
    """
    扩展 LiteLLM 回调逻辑：
    1. System Prompt 注入（pre_call）
    2. X-Request-ID 生成与透传
    3. API Key 脱敏日志
    4. Rerank 响应格式统一（post_call）
    """

    async def async_pre_call_hook(
        self,
        user_api_key_dict: UserAPIKeyAuth,
        cache: Any,
        data: dict,
        call_type: str,
    ) -> dict:
        # 1. 生成或透传 X-Request-ID
        if "x-request-id" not in data.get("metadata", {}):
            data.setdefault("metadata", {})["x-request-id"] = str(uuid.uuid4())

        # 2. System Prompt 注入（从路由配置读取）
        route_config = await self._get_route_config(data.get("model"))
        if route_config and route_config.get("system_prompt"):
            messages = data.get("messages", [])
            system_msg = {"role": "system", "content": route_config["system_prompt"]}
            # 注入到消息列表首位（若已有 system 消息则替换）
            if messages and messages[0].get("role") == "system":
                messages[0] = system_msg
            else:
                data["messages"] = [system_msg] + messages

        return data

    async def async_post_call_success_hook(
        self,
        user_api_key_dict: UserAPIKeyAuth,
        response: Any,
    ) -> Any:
        # 3. Rerank 响应格式统一
        if hasattr(response, "results"):
            response = self._normalize_rerank_response(response)
        return response

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        # 4. 脱敏日志（API Key 仅保留前 8 位）
        api_key = kwargs.get("litellm_params", {}).get("api_key", "")
        masked_key = api_key[:8] + "****" if len(api_key) > 8 else "****"
        latency_ms = int((end_time - start_time).total_seconds() * 1000)
        logger.info(
            "request_completed",
            extra={
                "request_id": kwargs.get("metadata", {}).get("x-request-id"),
                "api_key_prefix": masked_key,
                "model": kwargs.get("model"),
                "provider": kwargs.get("custom_llm_provider"),
                "status": 200,
                "latency_ms": latency_ms,
                "input_tokens": getattr(response_obj, "usage", {}).get("prompt_tokens"),
                "output_tokens": getattr(response_obj, "usage", {}).get("completion_tokens"),
            },
        )

    def _normalize_rerank_response(self, response: Any) -> dict:
        """将 Cohere 等 Provider 的 Rerank 响应统一为标准格式"""
        results = sorted(
            response.results,
            key=lambda x: x.relevance_score,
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

    async def _get_route_config(self, model: str) -> Optional[dict]:
        """从 Redis 缓存读取路由配置（含 System Prompt）"""
        cache_key = f"route_config:{model}"
        cached = await redis_client.get(cache_key)
        if cached:
            return json.loads(cached)
        # 查询 PostgreSQL route_configs 表...
        return None
```


---

## 数据模型

### 4.1 LiteLLM 内置表（PostgreSQL，自动创建）

LiteLLM 通过 `DATABASE_URL` 自动创建并管理以下核心表：

| 表名 | 用途 |
|------|------|
| `LiteLLM_VerificationToken` | Virtual Keys（API Key 存储，含 RPM/TPM 限制、预算） |
| `LiteLLM_SpendLogs` | 每次请求的成本记录（Token 数、费用、模型、Provider） |
| `LiteLLM_TeamTable` | 团队/组织管理 |
| `LiteLLM_UserTable` | 用户管理 |
| `LiteLLM_ProxyModelTable` | 动态模型配置（热更新） |
| `LiteLLM_Config` | 代理配置存储 |

### 4.2 自定义扩展表（PostgreSQL）

```sql
-- 路由扩展配置表（System Prompt、超时、缓存策略等）
CREATE TABLE route_configs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    model_name      VARCHAR(255) NOT NULL UNIQUE,  -- 对应 LiteLLM model_name
    system_prompt   TEXT,
    timeout_seconds INT NOT NULL DEFAULT 30,
    cache_enabled   BOOLEAN NOT NULL DEFAULT true,
    cache_ttl_seconds INT NOT NULL DEFAULT 3600,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_route_configs_model ON route_configs(model_name);

-- 按 Model_Type 差异化限流配置表
CREATE TABLE model_type_rate_limits (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- 关联 LiteLLM_VerificationToken.token（SHA-256 哈希）
    token_hash      VARCHAR(64) NOT NULL,
    model_type      VARCHAR(32) NOT NULL,  -- llm | multimodal | image | embedding | rerank
    rpm_limit       INT,
    tpm_limit       INT,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (token_hash, model_type)
);

-- 黑名单表（已撤销凭证，Redis 为主，PostgreSQL 为持久化备份）
CREATE TABLE token_blacklist (
    token_hash      VARCHAR(64) PRIMARY KEY,
    revoked_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ,           -- 凭证自然过期时间，到期后自动清除
    reason          VARCHAR(255)
);
CREATE INDEX idx_blacklist_expires ON token_blacklist(expires_at);

-- Provider 密钥扩展表（LiteLLM 通过环境变量管理密钥，此表用于多密钥轮询状态追踪）
CREATE TABLE provider_key_status (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider        VARCHAR(32) NOT NULL,
    key_prefix      VARCHAR(8) NOT NULL,   -- 密钥前缀（脱敏标识）
    status          VARCHAR(16) NOT NULL DEFAULT 'active',  -- active | invalid
    consecutive_failures INT NOT NULL DEFAULT 0,
    last_failure_at TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 4.3 Redis 键空间设计

| 键模式 | 类型 | 用途 | TTL |
|--------|------|------|-----|
| `blacklist:{token_hash}` | String | 黑名单标记 | 凭证过期时间 |
| `ratelimit:{token_hash}:{model_type}:rpm` | ZSet | 滑动窗口 RPM 计数 | 60s |
| `ratelimit:{token_hash}:{model_type}:tpm` | ZSet | 滑动窗口 TPM 计数 | 60s |
| `route_config:{model_name}` | String (JSON) | 路由配置缓存 | 30s |
| `rl_config:{token_hash}:{model_type}` | String (JSON) | 限流配置缓存 | 30s |
| `litellm_cache:*` | String | LiteLLM 内置响应缓存 | 配置 TTL |


---

## 部署架构（Docker Compose）

```yaml
# docker-compose.yml
version: "3.9"

services:
  litellm:
    image: ghcr.io/berriai/litellm:main-stable
    ports:
      - "4000:4000"
    volumes:
      - ./config.yaml:/app/config.yaml:ro
      - ./custom_auth.py:/app/custom_auth.py:ro
      - ./custom_callbacks.py:/app/custom_callbacks.py:ro
    environment:
      - DATABASE_URL=postgresql://gateway:${PG_PASSWORD}@postgres:5432/gateway
      - REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379
      - REDIS_HOST=redis
      - REDIS_PASSWORD=${REDIS_PASSWORD}
      - LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY}
      - OPENAI_API_KEY_1=${OPENAI_API_KEY_1}
      - OPENAI_API_KEY_2=${OPENAI_API_KEY_2}
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - GEMINI_API_KEY=${GEMINI_API_KEY}
      - COHERE_API_KEY=${COHERE_API_KEY}
    command: >
      --config /app/config.yaml
      --port 4000
      --num_workers 4
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:4000/health"]
      interval: 30s
      timeout: 10s
      retries: 3

  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: gateway
      POSTGRES_USER: gateway
      POSTGRES_PASSWORD: ${PG_PASSWORD}
    volumes:
      - pg_data:/var/lib/postgresql/data
      - ./migrations:/docker-entrypoint-initdb.d:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U gateway"]
      interval: 10s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    command: redis-server --requirepass ${REDIS_PASSWORD} --maxmemory 512mb --maxmemory-policy allkeys-lru
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "-a", "${REDIS_PASSWORD}", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

  nginx:
    image: nginx:alpine
    ports:
      - "443:443"
      - "80:80"
    volumes:
      - ./nginx.conf:/etc/nginx/nginx.conf:ro
      - ./certs:/etc/nginx/certs:ro
    depends_on:
      - litellm

  prometheus:
    image: prom/prometheus:latest
    ports:
      - "9090:9090"
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - prometheus_data:/prometheus

  grafana:
    image: grafana/grafana:latest
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=${GRAFANA_PASSWORD}
    volumes:
      - grafana_data:/var/lib/grafana
    depends_on:
      - prometheus

volumes:
  pg_data:
  redis_data:
  prometheus_data:
  grafana_data:
```

### 5.1 API 端点总览

**LiteLLM 原生端点（直接可用）：**

| 方法 | 路径 | 描述 |
|------|------|------|
| POST | `/v1/chat/completions` | LLM 和多模态请求 |
| POST | `/v1/images/generations` | 图片生成请求 |
| POST | `/v1/embeddings` | Embedding 请求 |
| POST | `/v1/rerank` | Rerank 请求 |
| GET  | `/health` | 健康检查 |
| GET  | `/metrics` | Prometheus 指标 |
| GET  | `/ui` | Admin UI |

**LiteLLM Admin API（需 Master Key）：**

| 方法 | 路径 | 描述 |
|------|------|------|
| POST | `/key/generate` | 创建 Virtual Key（含 RPM/TPM/预算配置） |
| POST | `/key/delete` | 撤销 Virtual Key |
| GET  | `/key/info` | 查询 Virtual Key 信息 |
| POST | `/model/new` | 动态添加模型配置（热更新） |
| POST | `/model/update` | 更新模型配置（热更新） |
| GET  | `/spend/logs` | 查询成本记录 |
| GET  | `/spend/keys` | 按 Key 查询费用汇总 |

**自定义扩展 Admin API：**

| 方法 | 路径 | 描述 |
|------|------|------|
| POST | `/admin/v1/route-configs` | 创建/更新路由扩展配置（System Prompt 等） |
| GET  | `/admin/v1/route-configs` | 查询路由配置列表 |
| POST | `/admin/v1/blacklist` | 将凭证加入黑名单 |
| DELETE | `/admin/v1/blacklist/{token_hash}` | 从黑名单移除 |
| PUT  | `/admin/v1/rate-limits/{token_hash}` | 配置 Model_Type 级别限流 |


---

## 错误处理

### 6.1 错误码映射

| 场景 | HTTP 状态码 | 错误码 |
|------|------------|--------|
| 缺失/无效认证凭证 | 401 | `authentication_error` |
| 黑名单凭证 | 401 | `token_revoked` |
| JWT 签名/过期/iss 校验失败 | 401 | `invalid_token` |
| 无权访问 Provider/模型 | 403 | `permission_denied` |
| 月度预算超限 | 402 | `budget_exceeded` |
| RPM/TPM 超限 | 429 | `rate_limit_exceeded` |
| 请求参数无效 | 400 | `invalid_request` |
| 模型不支持多模态 | 400 | `model_not_supported` |
| 图片尺寸不支持 | 400 | `invalid_image_size` |
| documents 数组为空 | 400 | `invalid_request` |
| Provider 认证失败 | 502 | `provider_auth_error` |
| Provider 5xx 错误（重试后） | 502 | `provider_error` |
| 所有 Provider 不可用 | 503 | `no_provider_available` |
| 请求超时 | 504 | `timeout` |

**统一错误响应格式（兼容 OpenAI）：**
```json
{
  "error": {
    "code": "rate_limit_exceeded",
    "message": "请求频率超过限制，请在 60 秒后重试",
    "type": "rate_limit_error",
    "param": null,
    "request_id": "req_abc123"
  }
}
```

### 6.2 错误处理原则

1. **Provider 错误不直接透传**：LiteLLM 统一映射为标准错误格式，避免泄露 Provider 内部信息
2. **可重试错误自动重试**：LiteLLM 内置对 429 和 5xx 的重试逻辑（`num_retries: 3`）
3. **熔断保护**：连续失败超过阈值的 Provider 自动熔断，冷却后自动恢复
4. **超时取消**：LiteLLM 使用 `asyncio.timeout` 确保超时时取消 Provider 请求

---

## 正确性属性

*属性（Property）是在系统所有有效执行中都应成立的特征或行为——本质上是对系统应做什么的形式化陈述。属性是人类可读规范与机器可验证正确性保证之间的桥梁。*

### Property 1：请求/响应格式转换往返一致性

*对于任意* 统一格式的 Chat Completions 请求，经 LiteLLM 转换为 Provider 原生格式并转换回统一格式后，响应中的模型名称、消息角色、内容和 usage 字段应与原始请求语义等价。

**Validates: Requirements 1.5, 1.6**

### Property 2：无效凭证一律返回 401

*对于任意* 缺失、格式错误、签名无效、已过期或 iss 不匹配的认证凭证（包括 API Key 和 JWT），网关应返回 HTTP 401 状态码，且不执行任何 Provider 请求。

**Validates: Requirements 2.1, 2.2, 2.7**

### Property 3：黑名单凭证被拒绝

*对于任意* 有效的 Virtual Key，将其加入 Redis 黑名单后，使用该凭证的后续请求应立即被拒绝并返回 HTTP 401，无需等待 LiteLLM 内部缓存过期。

**Validates: Requirements 2.8**

### Property 4：越权访问返回 403

*对于任意* Virtual Key 和模型组合，当该模型不在 Virtual Key 的 `allowed_models` 白名单中时，请求应返回 HTTP 403，且不执行任何 Provider 请求。

**Validates: Requirements 2.5**

### Property 5：限流计数正确性

*对于任意* RPM 限制值 N 和 Virtual Key，在同一 60 秒滑动窗口内发送 N+1 个请求时，第 N+1 个请求应返回 HTTP 429，且响应 Header 中 `X-RateLimit-Remaining` 值为 0，`X-RateLimit-Limit` 值等于 N。

**Validates: Requirements 3.2, 3.4, 3.5**

### Property 6：缓存幂等性与命中标识

*对于任意* 非流式请求，发送两次语义相同的请求时，第二次请求应命中 LiteLLM Redis 缓存（响应 Header 包含 `X-Cache: HIT`），且响应内容与第一次相同。

**Validates: Requirements 4.1, 4.3**

### Property 7：流式请求不缓存

*对于任意* 包含 `stream: true` 的请求，无论发送多少次，LiteLLM 均不对其进行缓存，响应 Header 中 `X-Cache` 字段始终为 `MISS`。

**Validates: Requirements 4.5**

### Property 8：缓存键确定性

*对于任意* 两个语义相同的 LLM 请求（相同 model、messages、temperature），其 LiteLLM 缓存键应相同；对于任意两个语义不同的请求（任一字段不同），其缓存键应不同。

**Validates: Requirements 4.6**

### Property 9：成本记录完整性

*对于任意* 成功完成的请求，LiteLLM `LiteLLM_SpendLogs` 表中应存在对应记录，包含 Virtual Key ID、Provider、模型名称、Model_Type、时间戳和非负估算费用。

**Validates: Requirements 5.1, 5.2**

### Property 10：费用与资源消耗正相关

*对于任意* 两个相同模型的 LLM 请求，Token 数更多的请求在 `LiteLLM_SpendLogs` 中记录的估算费用应大于或等于 Token 数更少的请求。

**Validates: Requirements 5.2**

### Property 11：加权随机分布收敛

*对于任意* Provider 权重配置（权重之和为 100），在足够多次（≥1000）的负载均衡选择中，每个 Provider 被选中的频率应收敛到其配置权重的 ±5% 范围内。

**Validates: Requirements 6.1**

### Property 12：熔断器状态转换正确性

*对于任意* 熔断阈值 N（`allowed_fails`），当某 Provider 连续失败 N 次后，该 Provider 应被 LiteLLM 路由器标记为不健康，后续请求不再路由到该 Provider；当冷却时间（`cooldown_time`）到期后，该 Provider 应恢复为可用状态。

**Validates: Requirements 6.5**

### Property 13：日志字段完整性与 API Key 脱敏

*对于任意* 请求，`GatewayCallbackHandler` 生成的结构化日志应包含请求 ID、时间戳、Provider、模型、HTTP 状态码和延迟字段，且日志中不应包含 API Key 的完整明文（仅保留前 8 位前缀）。

**Validates: Requirements 7.1**

### Property 14：请求 ID 唯一性

*对于任意* 一批并发请求，`GatewayCallbackHandler` 为每个请求生成的 `x-request-id` 应全局唯一，且在响应 Header `X-Request-ID` 中返回。

**Validates: Requirements 7.3**

### Property 15：Provider 密钥轮询分配

*对于任意* N 个同一 Provider 的 API 密钥（在 `model_list` 中配置为同一 `model_name` 的多条目），连续发送 N 个请求时，LiteLLM 路由器应对这些密钥进行均匀分配，每个密钥的使用频率偏差不超过 ±1 次。

**Validates: Requirements 8.3**

### Property 16：System Prompt 注入位置不变性

*对于任意* 消息列表和路由配置中的 System Prompt，`GatewayCallbackHandler.async_pre_call_hook` 注入后，消息列表的第一条消息应为配置的 System Prompt（role: system），原始消息列表的顺序和内容保持不变。

**Validates: Requirements 9.1**

### Property 17：Embedding 输入输出顺序一致性

*对于任意* 字符串数组输入，LiteLLM Embedding 响应中 `data` 数组的 `index` 字段应与输入数组的位置一一对应，顺序不变，且 `data` 数组长度等于输入数组长度。

**Validates: Requirements 13.4**

### Property 18：Rerank 结果排序与 top_n 截断

*对于任意* Rerank 请求，`GatewayCallbackHandler` 统一格式化后的响应中 `results` 数组应按 `relevance_score` 降序排列；若指定了 `top_n`，则返回结果数量应等于 `min(top_n, 候选文档数)`，且均为分数最高的结果。

**Validates: Requirements 14.3, 14.4**


---

## 测试策略

### 8.1 测试分层

- **单元测试**：Custom Auth Handler 的黑名单/限流/预算逻辑、Custom Callback 的 System Prompt 注入和 Rerank 格式统一、缓存键生成函数、成本计算逻辑
- **属性测试**：见上方正确性属性章节，使用 `hypothesis` 库
- **集成测试**：使用 `pytest` + `httpx` + `respx`（mock Provider），验证完整请求链路（含 LiteLLM 中间件）
- **端到端测试**：使用 Docker Compose 启动完整环境（含 Redis、PostgreSQL、LiteLLM），验证关键场景

### 8.2 属性测试工具

使用 [`hypothesis`](https://hypothesis.readthedocs.io/) 作为 Python 属性测试库，每个属性测试运行最少 100 次迭代（通过 `@settings(max_examples=100)` 配置）。

测试标签格式：`# Feature: ai-gateway, Property N: <property_text>`

```python
# 示例：Property 18 - Rerank 结果排序与 top_n 截断
from hypothesis import given, settings, strategies as st
from custom_callbacks import GatewayCallbackHandler

handler = GatewayCallbackHandler()

@given(
    scores=st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=1, max_size=20),
    top_n=st.one_of(st.none(), st.integers(min_value=1, max_value=20)),
)
@settings(max_examples=100)
def test_rerank_sorted_and_truncated(scores, top_n):
    # Feature: ai-gateway, Property 18: Rerank 结果排序与 top_n 截断
    mock_response = build_mock_rerank_response(scores)
    result = handler._normalize_rerank_response(mock_response)
    results = result["results"]

    # 验证降序排列
    for i in range(len(results) - 1):
        assert results[i]["relevance_score"] >= results[i + 1]["relevance_score"]

    # 验证 top_n 截断
    if top_n is not None:
        expected_count = min(top_n, len(scores))
        assert len(results) == expected_count


# 示例：Property 16 - System Prompt 注入位置不变性
@given(
    messages=st.lists(
        st.fixed_dictionaries({
            "role": st.sampled_from(["user", "assistant"]),
            "content": st.text(min_size=1),
        }),
        min_size=0,
        max_size=10,
    ),
    system_prompt=st.text(min_size=1, max_size=500),
)
@settings(max_examples=100)
async def test_system_prompt_injection(messages, system_prompt):
    # Feature: ai-gateway, Property 16: System Prompt 注入位置不变性
    data = {"model": "gpt-4o", "messages": messages.copy()}
    route_config = {"system_prompt": system_prompt}

    with patch.object(handler, "_get_route_config", return_value=route_config):
        result = await handler.async_pre_call_hook(
            user_api_key_dict=mock_auth, cache=None, data=data, call_type="acompletion"
        )

    result_messages = result["messages"]
    # 第一条消息应为 System Prompt
    assert result_messages[0]["role"] == "system"
    assert result_messages[0]["content"] == system_prompt
    # 原始消息顺序不变
    original_non_system = [m for m in messages if m["role"] != "system"]
    result_non_system = result_messages[1:]
    assert result_non_system == original_non_system
```

### 8.3 集成测试策略

```python
# 使用 respx mock Provider，测试完整 LiteLLM 请求链路
import respx
import httpx
import pytest

@pytest.mark.asyncio
async def test_cache_hit_on_second_request(litellm_client, redis_client):
    """Property 6: 缓存幂等性与命中标识"""
    # Feature: ai-gateway, Property 6: 缓存幂等性与命中标识
    payload = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "Hello"}],
        "temperature": 0,
    }
    with respx.mock:
        respx.post("https://api.openai.com/v1/chat/completions").mock(
            return_value=httpx.Response(200, json=mock_openai_response())
        )
        # 第一次请求
        r1 = await litellm_client.post("/v1/chat/completions", json=payload)
        assert r1.headers.get("x-cache") == "MISS"

        # 第二次相同请求
        r2 = await litellm_client.post("/v1/chat/completions", json=payload)
        assert r2.headers.get("x-cache") == "HIT"
        assert r1.json()["choices"] == r2.json()["choices"]
```

### 8.4 测试覆盖目标

| 测试类型 | 覆盖目标 | 工具 |
|---------|---------|------|
| 单元测试 | Custom Handler 逻辑 ≥ 90% | `pytest` |
| 属性测试 | 18 个正确性属性，每个 ≥ 100 次迭代 | `hypothesis` |
| 集成测试 | 所有 API 端点 + 中间件链路 | `pytest` + `respx` |
| 端到端测试 | 关键业务场景（缓存、限流、熔断） | `pytest` + Docker Compose |
