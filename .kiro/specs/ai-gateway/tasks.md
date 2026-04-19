# 实现计划：AI 网关（ai-gateway）

## 概述

基于 LiteLLM Proxy + FastAPI 扩展层构建 AI 网关，通过配置驱动 + 自定义 Handler 扩展满足所有业务需求。实现分为：项目骨架搭建、LiteLLM 核心配置、数据库迁移、认证扩展、回调扩展、Admin API、基础设施配置、测试。

## 任务

- [x] 1. 搭建项目结构与基础依赖
  - 创建目录结构：`config/`、`migrations/`、`src/`（含 `custom_auth.py`、`custom_callbacks.py`、`admin_api.py`）、`tests/`（含 `unit/`、`integration/`、`e2e/`）、`nginx/`、`monitoring/`
  - 创建 `pyproject.toml`（或 `requirements.txt`），声明依赖：`litellm[proxy]`、`fastapi`、`uvicorn`、`redis[asyncio]`、`asyncpg`、`sqlalchemy[asyncio]`、`hypothesis`、`pytest`、`pytest-asyncio`、`respx`、`httpx`
  - 创建 `.env.example`，列出所有必需环境变量：`LITELLM_MASTER_KEY`、`DATABASE_URL`、`REDIS_URL`、`REDIS_HOST`、`REDIS_PASSWORD`、`PG_PASSWORD`、`OPENAI_API_KEY_1`、`OPENAI_API_KEY_2`、`ANTHROPIC_API_KEY`、`GEMINI_API_KEY`、`COHERE_API_KEY`、`GRAFANA_PASSWORD`
  - 创建 `docker-compose.yml`，包含 litellm、postgres、redis、nginx、prometheus、grafana 六个服务，配置健康检查和依赖关系
  - _需求：1.1–1.9, 7.5_

- [x] 2. 编写 LiteLLM 核心配置文件
  - [x] 2.1 创建 `config/config.yaml`，配置 `model_list`
    - 配置 LLM 模型：`gpt-4o`（双 key 轮询）、`claude-3-5-sonnet`、`gemini-1.5-pro`
    - 配置多模态模型（复用 chat completions 端点）
    - 配置图片生成模型：`dall-e-3`
    - 配置 Embedding 模型：`text-embedding-3-small`、`text-embedding-3-large`、`text-embedding-gecko`
    - 配置 Rerank 模型：`rerank-english-v3.0`、`rerank-multilingual-v3.0`
    - 配置负载均衡示例 `chat-balanced`（OpenAI 70% + Anthropic 30%）
    - _需求：1.1–1.4, 1.7, 6.1, 8.1, 8.3_
  - [x] 2.2 在 `config.yaml` 中配置 `router_settings`
    - 设置 `routing_strategy: weighted-pick`、`num_retries: 3`、`retry_after: 5`、`allowed_fails: 5`、`cooldown_time: 60`、`timeout: 30`
    - _需求：6.2, 6.3, 6.5_
  - [x] 2.3 在 `config.yaml` 中配置 `litellm_settings` 和 `general_settings`
    - 配置 `success_callback` / `failure_callback`（prometheus + 自定义 handler）
    - 配置 Redis 缓存（`cache: true`、`cache_params`、`supported_call_types`）
    - 配置 `master_key`、`database_url`、`store_model_in_db: true`
    - 配置 JWT 认证（`litellm_jwtauth`）
    - 配置 `custom_auth: custom_auth.CustomAuthHandler`
    - _需求：2.1, 2.7, 4.1–4.9, 7.2_

- [x] 3. 编写数据库迁移脚本
  - 创建 `migrations/001_create_custom_tables.sql`，包含四张自定义扩展表：
    - `route_configs`（`id`、`model_name`、`system_prompt`、`timeout_seconds`、`cache_enabled`、`cache_ttl_seconds`、`updated_at`）
    - `model_type_rate_limits`（`id`、`token_hash`、`model_type`、`rpm_limit`、`tpm_limit`、`updated_at`，唯一约束 `(token_hash, model_type)`）
    - `token_blacklist`（`token_hash`、`revoked_at`、`expires_at`、`reason`，含过期索引）
    - `provider_key_status`（`id`、`provider`、`key_prefix`、`status`、`consecutive_failures`、`last_failure_at`、`updated_at`）
  - _需求：2.8, 2.9, 3.6, 8.4_

- [x] 4. 实现 CustomAuthHandler（认证扩展）
  - [x] 4.1 创建 `src/custom_auth.py`，实现 `CustomAuthHandler` 类骨架
    - 初始化 Redis 异步客户端（`aioredis.from_url`）
    - 实现 `__call__(request, api_key) -> UserAPIKeyAuth` 入口方法
    - 实现 `_detect_model_type(path, model) -> str`（根据请求路径判断 `llm`/`image`/`embedding`/`rerank`）
    - _需求：2.1, 2.2_
  - [x] 4.2 实现黑名单检查逻辑
    - 计算 `token_hash = sha256(api_key)`
    - 查询 Redis `blacklist:{token_hash}`，命中则抛出 `HTTPException(401, "Token has been revoked")`
    - _需求：2.8_
  - [ ]* 4.3 为黑名单检查编写属性测试
    - **Property 3：黑名单凭证被拒绝**
    - **Validates: 需求 2.8**
  - [x] 4.4 实现按 Model_Type 差异化限流（Redis 滑动窗口）
    - 实现 `_get_rate_limit_config(token_hash, model_type) -> Optional[dict]`（查询 PostgreSQL，带 Redis 缓存 `rl_config:{token_hash}:{model_type}`，TTL 30s）
    - 实现 `_check_model_type_rate_limit(token_hash, model_type)`：使用 Redis ZSet 滑动窗口（`ratelimit:{token_hash}:{model_type}:rpm`），超限抛出 `HTTPException(429)`，含 `Retry-After: 60` Header
    - _需求：3.2, 3.4, 3.6_
  - [ ]* 4.5 为 Model_Type 限流编写属性测试
    - **Property 5：限流计数正确性**
    - **Validates: 需求 3.2, 3.4, 3.5**
  - [x] 4.6 实现月度预算检查逻辑
    - 实现 `_check_monthly_budget(token_hash)`：查询 `LiteLLM_SpendLogs` 当月累计费用，超预算抛出 `HTTPException(402, "Budget exceeded")`
    - _需求：5.5_
  - [ ]* 4.7 为无效凭证场景编写属性测试
    - **Property 2：无效凭证一律返回 401**
    - **Validates: 需求 2.1, 2.2, 2.7**

- [x] 5. 检查点 —— 确保认证扩展单元测试全部通过，如有疑问请告知。

- [x] 6. 实现 GatewayCallbackHandler（回调扩展）
  - [x] 6.1 创建 `src/custom_callbacks.py`，实现 `GatewayCallbackHandler(CustomLogger)` 类骨架
    - 初始化 Redis 客户端
    - 实现 `_get_route_config(model) -> Optional[dict]`（查询 Redis `route_config:{model_name}`，TTL 30s；未命中则查询 PostgreSQL `route_configs` 表）
    - _需求：9.1, 10.2_
  - [x] 6.2 实现 `async_pre_call_hook`：X-Request-ID 生成与透传
    - 若 `metadata` 中无 `x-request-id`，则生成 `uuid4()` 并写入
    - 若 Client 请求 Header 中已有 `X-Request-ID`，则优先使用 Client 提供的值
    - _需求：7.3, 7.4_
  - [ ]* 6.3 为请求 ID 唯一性编写属性测试
    - **Property 14：请求 ID 唯一性**
    - **Validates: 需求 7.3**
  - [x] 6.4 实现 `async_pre_call_hook`：System Prompt 注入
    - 从路由配置读取 `system_prompt`
    - 若消息列表首条为 `system` 角色则替换，否则在首位插入
    - _需求：9.1_
  - [ ]* 6.5 为 System Prompt 注入编写属性测试
    - **Property 16：System Prompt 注入位置不变性**
    - **Validates: 需求 9.1**
  - [x] 6.6 实现 `async_post_call_success_hook`：Rerank 响应格式统一
    - 实现 `_normalize_rerank_response(response) -> dict`：按 `relevance_score` 降序排列，支持 `top_n` 截断，统一输出 `{results: [{index, document, relevance_score}]}`
    - _需求：14.2, 14.3, 14.4_
  - [ ]* 6.7 为 Rerank 排序与截断编写属性测试
    - **Property 18：Rerank 结果排序与 top_n 截断**
    - **Validates: 需求 14.3, 14.4**
  - [x] 6.8 实现 `async_log_success_event`：API Key 脱敏结构化日志
    - API Key 仅保留前 8 位，其余替换为 `****`
    - 日志字段：`request_id`、`api_key_prefix`、`model`、`provider`、`status`、`latency_ms`、`input_tokens`、`output_tokens`
    - _需求：7.1, 2.6, 8.2_
  - [ ]* 6.9 为日志脱敏编写属性测试
    - **Property 13：日志字段完整性与 API Key 脱敏**
    - **Validates: 需求 7.1**

- [x] 7. 检查点 —— 确保回调扩展单元测试全部通过，如有疑问请告知。

- [x] 8. 实现自定义扩展 Admin API
  - [x] 8.1 创建 `src/admin_api.py`，初始化 FastAPI `APIRouter(prefix="/admin/v1")`，配置 Master Key 鉴权依赖
    - _需求：2.3, 10.1_
  - [x] 8.2 实现路由配置端点
    - `POST /admin/v1/route-configs`：创建或更新 `route_configs` 表记录，同时使 Redis 缓存 `route_config:{model_name}` 失效
    - `GET /admin/v1/route-configs`：查询路由配置列表
    - _需求：9.1, 10.1, 10.2_
  - [x] 8.3 实现黑名单管理端点
    - `POST /admin/v1/blacklist`：将 `token_hash` 写入 `token_blacklist` 表，同时写入 Redis `blacklist:{token_hash}`（TTL 为凭证过期时间）
    - `DELETE /admin/v1/blacklist/{token_hash}`：从表和 Redis 中移除
    - _需求：2.3, 2.8, 2.9_
  - [x] 8.4 实现 Model_Type 限流配置端点
    - `PUT /admin/v1/rate-limits/{token_hash}`：更新 `model_type_rate_limits` 表，同时使 Redis 缓存 `rl_config:{token_hash}:{model_type}` 失效
    - _需求：3.1, 3.6, 10.1_
  - [ ]* 8.5 为 Admin API 编写集成测试
    - 测试路由配置 CRUD、黑名单写入/查询、限流配置更新
    - _需求：2.3, 3.1, 9.1_

- [x] 9. 配置 Nginx（TLS 终止与反向代理）
  - 创建 `nginx/nginx.conf`：配置 HTTPS（443 端口）TLS 终止，HTTP（80 端口）重定向到 HTTPS，反向代理到 `litellm:4000`
  - 配置 `proxy_set_header`：透传 `X-Real-IP`、`X-Forwarded-For`、`X-Request-ID`
  - 创建 `nginx/certs/` 目录，添加自签名证书生成说明（`README.md`）
  - _需求：7.3, 7.4_

- [x] 10. 配置 Prometheus + Grafana 监控
  - 创建 `monitoring/prometheus.yml`：配置 scrape job，抓取 `litellm:4000/metrics` 端点，间隔 15s
  - 创建 `monitoring/grafana/dashboards/gateway.json`：预置仪表盘，包含请求总数、错误率、P95 延迟、缓存命中率、Provider 分布面板
  - _需求：7.2_

- [x] 11. 编写属性测试（hypothesis）
  - [x] 11.1 创建 `tests/unit/test_properties.py`，配置 `@settings(max_examples=100)`
  - [x] 11.2 实现 Property 1：请求/响应格式转换往返一致性
    - 生成任意 Chat Completions 请求，验证经 LiteLLM 格式转换后 model、role、content、usage 语义等价
    - **Validates: 需求 1.5, 1.6**
  - [x] 11.3 实现 Property 4：越权访问返回 403
    - 生成任意 Virtual Key + 模型组合（模型不在白名单），验证返回 403 且无 Provider 请求
    - **Validates: 需求 2.5**
  - [x] 11.4 实现 Property 6：缓存幂等性与命中标识
    - 生成任意非流式请求，发送两次，验证第二次 `X-Cache: HIT` 且响应内容相同
    - **Validates: 需求 4.1, 4.3**
  - [x] 11.5 实现 Property 7：流式请求不缓存
    - 生成任意 `stream: true` 请求，多次发送，验证 `X-Cache` 始终为 `MISS`
    - **Validates: 需求 4.5**
  - [x] 11.6 实现 Property 8：缓存键确定性
    - 生成任意两个语义相同/不同的请求对，验证缓存键相同/不同
    - **Validates: 需求 4.6**
  - [x] 11.7 实现 Property 9：成本记录完整性
    - 生成任意成功请求，验证 `LiteLLM_SpendLogs` 中存在对应记录且费用非负
    - **Validates: 需求 5.1, 5.2**
  - [x] 11.8 实现 Property 10：费用与资源消耗正相关
    - 生成任意两个相同模型、不同 Token 数的请求，验证 Token 多的费用 ≥ Token 少的费用
    - **Validates: 需求 5.2**
  - [x] 11.9 实现 Property 11：加权随机分布收敛
    - 生成任意权重配置，模拟 ≥1000 次选择，验证每个 Provider 频率在配置权重 ±5% 内
    - **Validates: 需求 6.1**
  - [x] 11.10 实现 Property 12：熔断器状态转换正确性
    - 模拟 Provider 连续失败 N 次，验证被标记为不健康；冷却后验证恢复可用
    - **Validates: 需求 6.5**
  - [x] 11.11 实现 Property 15：Provider 密钥轮询分配
    - 配置 N 个同 Provider 密钥，发送 N 个请求，验证每个密钥使用频率偏差 ≤ ±1 次
    - **Validates: 需求 8.3**
  - [x] 11.12 实现 Property 17：Embedding 输入输出顺序一致性
    - 生成任意字符串数组，验证响应 `data[i].index == i` 且 `len(data) == len(input)`
    - **Validates: 需求 13.4**

- [x] 12. 检查点 —— 确保所有属性测试通过（`pytest tests/unit/test_properties.py`），如有疑问请告知。

- [x] 13. 编写集成测试（pytest + respx）
  - [x] 13.1 创建 `tests/integration/conftest.py`，配置 LiteLLM 测试客户端、Redis mock、PostgreSQL 测试数据库 fixture
  - [x] 13.2 编写 Chat Completions 端点集成测试
    - 测试正常请求链路（含 System Prompt 注入、X-Request-ID 透传）
    - 测试流式响应（SSE 格式验证）
    - 测试 Provider 错误映射（4xx/5xx → 标准错误格式）
    - _需求：1.1, 1.5, 1.6, 1.8, 1.9_
  - [x] 13.3 编写多模态、图片生成、Embedding、Rerank 端点集成测试
    - 测试各端点正常请求链路
    - 测试 Rerank 响应格式统一（降序排列、top_n 截断）
    - 测试 Embedding 输入输出顺序一致性
    - _需求：11.1–11.6, 12.1–12.6, 13.1–13.7, 14.1–14.7_
  - [x] 13.4 编写认证与鉴权集成测试
    - 测试缺失/无效 token → 401
    - 测试黑名单 token → 401（即时生效）
    - 测试越权访问 → 403
    - 测试月度预算超限 → 402
    - _需求：2.1, 2.2, 2.5, 2.8, 5.5_
  - [x] 13.5 编写限流集成测试
    - 测试 RPM 超限 → 429 + `Retry-After` Header
    - 测试 Model_Type 差异化限流
    - 测试响应 Header 中 `X-RateLimit-*` 字段
    - _需求：3.1–3.6_
  - [ ]* 13.6 编写缓存集成测试
    - 测试缓存命中（`X-Cache: HIT`）与未命中（`X-Cache: MISS`）
    - 测试流式请求不缓存
    - _需求：4.1–4.9_

- [x] 14. 编写端到端测试（Docker Compose 环境）
  - [x] 14.1 创建 `tests/e2e/conftest.py`，配置 Docker Compose 启动/停止 fixture（`pytest-docker` 或 subprocess）
  - [x] 14.2 编写关键场景端到端测试
    - 场景 1：完整请求链路（认证 → 限流 → 缓存 → Provider → 响应）
    - 场景 2：黑名单即时生效（加入黑名单后下一请求立即被拒绝）
    - 场景 3：熔断与恢复（Provider 连续失败后熔断，冷却后恢复）
    - 场景 4：缓存命中（相同请求第二次返回 `X-Cache: HIT`）
    - _需求：2.8, 4.1, 4.3, 6.5_

- [x] 15. 最终检查点 —— 确保所有测试通过，检查 `docker-compose.yml` 各服务健康状态，如有疑问请告知。

## 说明

- 标有 `*` 的子任务为可选项，可跳过以加快 MVP 交付
- 每个任务均引用了对应的需求条款，确保可追溯性
- 属性测试（Property N）对应设计文档中的正确性属性章节
- 检查点任务确保每个阶段的增量验证
- 端到端测试需要 Docker 环境，建议在 CI 中单独运行
