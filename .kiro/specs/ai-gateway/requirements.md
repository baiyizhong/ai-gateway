# 需求文档

## 简介

AI 网关（AI Gateway）是一个代理/中间件层，位于客户端应用与多个 AI 模型提供商之间。它提供统一的 API 接口，屏蔽底层各提供商的差异，支持多种模型类型：语言模型（LLM/Chat Completions）、多模态模型（图片理解）、图片生成模型、Embedding 模型和 Rerank 模型。同时提供限流、成本追踪、缓存、负载均衡、认证鉴权等企业级能力，帮助团队安全、高效、可控地使用 AI 服务。

---

## 术语表

- **Gateway**：AI 网关主系统，负责接收客户端请求并路由到对应的 AI 模型提供商。
- **Provider**：AI 模型服务提供商，如 OpenAI、Anthropic、Google Gemini、Stability AI 等。
- **Client**：调用 AI 网关 API 的应用程序或用户。
- **API_Key**：用于标识和鉴权 Client 的密钥。
- **Route**：将特定请求映射到特定 Provider 或策略的配置规则。
- **Rate_Limiter**：限流组件，控制 Client 在单位时间内的请求数量。
- **Cache**：缓存组件，存储并复用相同请求的响应结果。
- **Cost_Tracker**：成本追踪组件，记录每次请求的资源消耗和费用。
- **Load_Balancer**：负载均衡组件，在多个 Provider 或模型之间分配请求。
- **Fallback**：当主 Provider 不可用时，自动切换到备用 Provider 的机制。
- **Token**：语言模型计费单位，分为输入 Token 和输出 Token。
- **Streaming**：流式响应，模型逐步返回生成内容的传输方式（Server-Sent Events）。
- **Admin_API**：供管理员配置和查询网关状态的管理接口。
- **JWT**：JSON Web Token，一种基于签名的无状态认证令牌格式。
- **Blacklist**：黑名单组件，存储已被撤销的 API_Key 或 JWT，用于快速拒绝失效凭证。
- **Model_Type**：模型的功能类型，包括 LLM（语言模型）、Multimodal（多模态）、Image_Generation（图片生成）、Embedding（嵌入）、Rerank（重排序）。
- **Multimodal**：多模态模型，支持图片与文本混合输入并输出文本，用于图片理解、视觉问答等场景。
- **Image_Generation**：图片生成模型，接受文本描述作为输入，输出生成的图片（URL 或 Base64 编码）。
- **Embedding**：嵌入模型，将文本转换为固定维度的浮点数向量，用于语义搜索、相似度计算等场景。
- **Rerank**：重排序模型，对给定查询和候选文档列表进行相关性评分并重新排序，用于提升检索质量。
- **Vector**：嵌入模型输出的浮点数数组，表示文本的语义向量表示。
- **Relevance_Score**：Rerank 模型为每个候选文档计算的相关性分数（浮点数，范围由 Provider 定义）。

---

## 需求

### 需求 1：统一 API 接口

**用户故事：** 作为开发者，我希望通过一个统一的 API 接口访问多个 AI 模型提供商的多种模型类型，从而无需为每个提供商或模型类型编写不同的集成代码。

#### 验收标准

1. THE Gateway SHALL 提供兼容 OpenAI Chat Completions 格式的 REST API 端点（`/v1/chat/completions`），用于语言模型和多模态模型请求。
2. THE Gateway SHALL 提供兼容 OpenAI Images 格式的 REST API 端点（`/v1/images/generations`），用于图片生成请求。
3. THE Gateway SHALL 提供兼容 OpenAI Embeddings 格式的 REST API 端点（`/v1/embeddings`），用于 Embedding 请求。
4. THE Gateway SHALL 提供 REST API 端点（`/v1/rerank`），用于 Rerank 请求，请求体包含 `query`（查询文本）、`documents`（候选文档列表）和 `model` 字段。
5. WHEN Client 发送请求时，THE Gateway SHALL 将请求转换为目标 Provider 的原生格式并转发。
6. WHEN Provider 返回响应时，THE Gateway SHALL 将响应统一转换为标准格式后返回给 Client。
7. THE Gateway SHALL 支持以下 Provider：OpenAI、Anthropic Claude、Google Gemini。
8. WHERE Client 请求流式响应（`stream: true`），THE Gateway SHALL 以 Server-Sent Events 格式将 Provider 的流式响应透传给 Client（仅适用于语言模型和多模态模型端点）。
9. WHEN Provider 返回错误时，THE Gateway SHALL 将错误统一映射为标准错误码和错误消息格式返回给 Client。

---

### 需求 11：多模态模型支持（图片理解）

**用户故事：** 作为开发者，我希望通过网关向多模态模型发送包含图片和文本的混合请求，从而实现图片理解、视觉问答等功能。

#### 验收标准

1. THE Gateway SHALL 在 `/v1/chat/completions` 端点支持消息内容为数组格式，允许 `image_url` 类型的内容块（包含图片 URL 或 Base64 编码图片）与 `text` 类型内容块混合传入。
2. WHEN Client 发送包含图片内容的请求时，THE Gateway SHALL 将图片内容转换为目标 Provider 的原生多模态格式并转发。
3. THE Gateway SHALL 支持以下多模态 Provider：OpenAI（gpt-4o 系列）、Anthropic Claude（claude-3 系列）、Google Gemini（gemini 系列）。
4. WHEN Client 请求的模型不支持多模态输入时，THE Gateway SHALL 返回 HTTP 400 状态码并说明该模型不支持图片输入。
5. THE Gateway SHALL 支持通过 URL 引用图片和通过 Base64 编码内联图片两种方式。
6. IF 图片 URL 无法访问或 Base64 数据格式无效，THEN THE Gateway SHALL 返回 HTTP 400 状态码和描述性错误信息。

---

### 需求 12：图片生成模型支持

**用户故事：** 作为开发者，我希望通过网关调用图片生成模型，从而根据文本描述生成图片。

#### 验收标准

1. THE Gateway SHALL 在 `/v1/images/generations` 端点接受包含 `prompt`（文本描述）、`model`、`n`（生成数量）、`size`（图片尺寸）字段的请求。
2. WHEN Provider 返回图片生成结果时，THE Gateway SHALL 将响应统一为包含 `data` 数组的标准格式，每个元素包含 `url` 或 `b64_json` 字段。
3. THE Gateway SHALL 支持以下图片生成 Provider：OpenAI（dall-e-3、dall-e-2）。
4. WHEN Client 请求的图片尺寸不被目标模型支持时，THE Gateway SHALL 返回 HTTP 400 状态码并列出该模型支持的尺寸列表。
5. THE Cache SHALL 对图片生成请求使用 `prompt`、`model`、`size` 和 `style` 参数的哈希值作为缓存键，并对相同请求返回缓存的图片 URL 或 Base64 数据。
6. THE Cost_Tracker SHALL 记录图片生成请求的 Provider、模型、生成数量（`n`）、图片尺寸，并根据 Provider 定价计算估算费用。

---

### 需求 13：Embedding 模型支持

**用户故事：** 作为开发者，我希望通过网关调用 Embedding 模型将文本转换为向量，从而用于语义搜索、相似度计算等下游任务。

#### 验收标准

1. THE Gateway SHALL 在 `/v1/embeddings` 端点接受包含 `input`（单个字符串或字符串数组）、`model` 字段的请求。
2. WHEN Provider 返回 Embedding 结果时，THE Gateway SHALL 将响应统一为包含 `data` 数组的标准格式，每个元素包含 `index`、`embedding`（浮点数数组）字段，以及 `usage` 字段（含 `prompt_tokens` 和 `total_tokens`）。
3. THE Gateway SHALL 支持以下 Embedding Provider：OpenAI（text-embedding-3-small、text-embedding-3-large、text-embedding-ada-002）、Google Gemini（text-embedding 系列）。
4. WHEN `input` 为字符串数组时，THE Gateway SHALL 保证响应中 `data` 数组的顺序与输入顺序一致。
5. THE Cache SHALL 对 Embedding 请求使用 `input` 内容和 `model` 的哈希值作为缓存键，并对相同请求返回缓存的向量结果。
6. THE Cost_Tracker SHALL 记录 Embedding 请求的 Provider、模型、输入 Token 数，并根据 Provider 定价计算估算费用。
7. WHEN `input` 数组中的单个文本超过目标模型的最大 Token 限制时，THE Gateway SHALL 返回 HTTP 400 状态码并说明超限的文本索引和限制值。

---

### 需求 14：Rerank 模型支持

**用户故事：** 作为开发者，我希望通过网关调用 Rerank 模型对候选文档列表进行重新排序，从而提升检索增强生成（RAG）场景中的检索质量。

#### 验收标准

1. THE Gateway SHALL 在 `/v1/rerank` 端点接受包含 `query`（查询文本）、`documents`（候选文档字符串数组）、`model`、`top_n`（可选，返回前 N 个结果）字段的请求。
2. WHEN Provider 返回 Rerank 结果时，THE Gateway SHALL 将响应统一为包含 `results` 数组的标准格式，每个元素包含 `index`（原始文档索引）、`document`（文档内容）和 `relevance_score`（相关性分数）字段。
3. THE Gateway SHALL 按 `relevance_score` 降序排列 `results` 数组。
4. WHERE `top_n` 参数已指定，THE Gateway SHALL 仅返回相关性分数最高的前 `top_n` 个结果。
5. THE Gateway SHALL 支持以下 Rerank Provider：Cohere（rerank-english-v3.0、rerank-multilingual-v3.0）。
6. THE Cost_Tracker SHALL 记录 Rerank 请求的 Provider、模型、查询文本 Token 数、候选文档总数，并根据 Provider 定价计算估算费用。
7. IF `documents` 数组为空，THEN THE Gateway SHALL 返回 HTTP 400 状态码。

---

### 需求 2：认证与鉴权

**用户故事：** 作为平台管理员，我希望对所有接入网关的 Client 进行身份验证和权限控制，从而防止未授权访问和滥用。

#### 验收标准

1. THE Gateway SHALL 要求所有 Client 请求在 HTTP Header 中携带有效的 `Authorization: Bearer <token>`，其中 token 为 API_Key 或 JWT。
2. WHEN Client 请求携带无效或缺失的认证凭证时，THE Gateway SHALL 返回 HTTP 401 状态码并拒绝请求。
3. THE Admin_API SHALL 支持创建、撤销和查询 API_Key。
4. THE Gateway SHALL 支持为每个 API_Key 配置允许访问的 Provider 和模型白名单。
5. WHEN Client 请求访问其 API_Key 未授权的 Provider 或模型时，THE Gateway SHALL 返回 HTTP 403 状态码。
6. THE Gateway SHALL 将 API_Key 以加密形式存储，不以明文记录在日志中。
7. WHERE JWT 认证已启用，THE Gateway SHALL 验证 JWT 的签名、过期时间（`exp`）和签发方（`iss`）字段，WHEN 任一校验失败时返回 HTTP 401 状态码。
8. WHEN API_Key 或 JWT 被撤销时，THE Blacklist SHALL 记录该凭证标识，THE Gateway SHALL 在每次请求时查询 Blacklist 并拒绝已列入黑名单的凭证。
9. THE Blacklist SHALL 在凭证自然过期后自动清除对应的黑名单记录，以防止黑名单无限增长。

---

### 需求 3：限流（Rate Limiting）

**用户故事：** 作为平台管理员，我希望对每个 Client 设置请求频率限制，从而防止单个 Client 过度消耗资源或触发 Provider 的速率限制。

#### 验收标准

1. THE Admin_API SHALL 支持为每个 API_Key 配置每分钟最大请求数（RPM）和每分钟最大 Token 数（TPM），上述限制适用于所有 Model_Type 的请求。
2. WHEN Client 的请求频率超过配置的 RPM 限制时，THE Rate_Limiter SHALL 返回 HTTP 429 状态码，并在响应 Header 中包含 `Retry-After` 字段。
3. WHEN Client 的 Token 消耗超过配置的 TPM 限制时，THE Rate_Limiter SHALL 返回 HTTP 429 状态码。
4. THE Rate_Limiter SHALL 使用滑动窗口算法计算请求频率。
5. THE Gateway SHALL 在响应 Header 中返回 `X-RateLimit-Limit`、`X-RateLimit-Remaining` 和 `X-RateLimit-Reset` 字段。
6. THE Admin_API SHALL 支持为每个 API_Key 按 Model_Type 分别配置 RPM 限制，以便对不同类型的模型请求实施差异化限流策略。

---

### 需求 4：请求缓存

**用户故事：** 作为开发者，我希望相同的请求能够命中缓存直接返回，从而降低延迟和 API 调用成本。

#### 验收标准

1. THE Cache SHALL 对语义完全相同的请求（相同模型、相同输入内容、相同参数）返回缓存的响应结果，适用于所有 Model_Type。
2. THE Admin_API SHALL 支持为每个 Route 配置缓存的 TTL（生存时间，单位：秒）。
3. WHEN 缓存命中时，THE Gateway SHALL 在响应 Header 中包含 `X-Cache: HIT` 标识。
4. WHEN 缓存未命中时，THE Gateway SHALL 在响应 Header 中包含 `X-Cache: MISS` 标识，并将 Provider 响应写入缓存。
5. WHERE 请求包含 `stream: true` 参数，THE Cache SHALL 不对该请求进行缓存。
6. THE Cache SHALL 以请求的模型名称、消息内容和温度参数的哈希值作为语言模型请求的缓存键。
7. THE Cache SHALL 以 `input` 内容和 `model` 的哈希值作为 Embedding 请求的缓存键（详见需求 13）。
8. THE Cache SHALL 以 `prompt`、`model`、`size` 和 `style` 参数的哈希值作为图片生成请求的缓存键（详见需求 12）。
9. THE Admin_API SHALL 支持按 Model_Type 为每个 Route 独立配置是否启用缓存。

---

### 需求 5：成本追踪

**用户故事：** 作为平台管理员，我希望追踪每个 Client 的资源消耗和费用，从而进行成本分析和费用分摊。

#### 验收标准

1. THE Cost_Tracker SHALL 记录每次请求的 API_Key、Provider、模型名称、Model_Type、请求时间戳，以及与 Model_Type 对应的资源消耗指标（语言模型和 Embedding 记录输入/输出 Token 数；图片生成记录生成数量和图片尺寸；Rerank 记录候选文档数量）。
2. THE Cost_Tracker SHALL 根据各 Provider 的公开定价计算每次请求的估算费用（美元），覆盖所有 Model_Type。
3. THE Admin_API SHALL 提供按 API_Key、Provider、模型、Model_Type 和时间范围查询资源消耗和费用汇总的接口。
4. WHEN Provider 响应中包含 Token 使用量信息时，THE Cost_Tracker SHALL 优先使用 Provider 返回的实际 Token 数。
5. THE Admin_API SHALL 支持为每个 API_Key 配置每月最大费用预算（美元），WHEN 累计费用超过预算时，THE Gateway SHALL 拒绝该 API_Key 的后续请求并返回 HTTP 402 状态码。

---

### 需求 6：负载均衡与故障转移

**用户故事：** 作为平台管理员，我希望在多个 Provider 或同一 Provider 的多个 API Key 之间分配请求，从而提高可用性并规避单点限流。

#### 验收标准

1. THE Admin_API SHALL 支持为每个 Route 配置多个 Provider 及其权重，THE Load_Balancer SHALL 按权重进行加权随机分配。
2. WHEN Provider 返回 HTTP 429 或 HTTP 5xx 错误时，THE Load_Balancer SHALL 自动将请求重试到下一个可用 Provider。
3. THE Load_Balancer SHALL 支持为每个 Provider 配置最大重试次数（默认值：3 次）。
4. WHEN 所有配置的 Provider 均不可用时，THE Gateway SHALL 返回 HTTP 503 状态码。
5. THE Load_Balancer SHALL 记录每个 Provider 的连续失败次数，WHEN 连续失败次数超过配置阈值时，THE Load_Balancer SHALL 将该 Provider 标记为不健康并在配置的熔断时间内跳过该 Provider。

---

### 需求 7：可观测性（日志与指标）

**用户故事：** 作为运维工程师，我希望能够查看网关的请求日志和性能指标，从而监控系统健康状态并排查问题。

#### 验收标准

1. THE Gateway SHALL 为每个请求生成结构化日志，包含：请求 ID、时间戳、API_Key（脱敏）、Provider、模型、Model_Type、HTTP 状态码、延迟（毫秒）、资源消耗（Token 数或图片数量，视 Model_Type 而定）。
2. THE Gateway SHALL 暴露 `/metrics` 端点，以 Prometheus 格式输出以下指标：请求总数、错误率、P50/P95/P99 延迟、缓存命中率、各 Provider 的请求分布。
3. THE Gateway SHALL 为每个请求生成唯一的请求 ID，并在响应 Header 中以 `X-Request-ID` 返回。
4. WHERE 请求包含 `X-Request-ID` Header，THE Gateway SHALL 使用 Client 提供的请求 ID 而非自动生成。
5. THE Gateway SHALL 提供 `/health` 端点，WHEN 系统正常时返回 HTTP 200，WHEN 依赖服务（缓存、数据库）不可用时返回 HTTP 503。

---

### 需求 8：Provider 密钥管理

**用户故事：** 作为平台管理员，我希望集中管理各 LLM Provider 的 API 密钥，从而避免在多个应用中分散存储密钥带来的安全风险。

#### 验收标准

1. THE Admin_API SHALL 支持为每个 Provider 配置一个或多个 API 密钥（支持密钥轮换）。
2. THE Gateway SHALL 将 Provider API 密钥加密存储，不以明文形式出现在日志、响应或配置文件中。
3. WHEN 配置了多个同一 Provider 的 API 密钥时，THE Gateway SHALL 在这些密钥之间进行轮询分配，以规避单个密钥的速率限制。
4. WHEN Provider API 密钥因认证失败（HTTP 401）而无效时，THE Gateway SHALL 自动标记该密钥为失效并切换到下一个可用密钥，同时触发告警日志。

---

### 需求 9：请求与响应转换

**用户故事：** 作为开发者，我希望网关能够在转发前对请求进行预处理，从而实现统一的提示词注入、内容过滤等能力。

#### 验收标准

1. THE Admin_API SHALL 支持为每个 Route 配置系统提示词（System Prompt），THE Gateway SHALL 在转发请求前将其注入到消息列表的首位。
2. THE Gateway SHALL 支持请求头透传，WHEN Client 请求包含自定义 Header（`X-` 前缀）时，THE Gateway SHALL 将其转发给 Provider（Provider 支持的情况下）。
3. THE Admin_API SHALL 支持为每个 Route 配置请求超时时间（单位：秒），WHEN 请求超过配置的超时时间时，THE Gateway SHALL 取消请求并返回 HTTP 504 状态码。

---

### 需求 10：配置热更新

**用户故事：** 作为平台管理员，我希望在不重启网关服务的情况下更新路由、限流等配置，从而实现零停机的配置变更。

#### 验收标准

1. THE Admin_API SHALL 支持通过 REST 接口动态更新 Route、Rate_Limiter 和 Cache 配置。
2. WHEN 配置通过 Admin_API 更新后，THE Gateway SHALL 在 5 秒内使新配置生效，无需重启服务。
3. IF 新配置包含无效参数，THEN THE Admin_API SHALL 返回 HTTP 400 状态码和详细的错误描述，并保持原有配置不变。
