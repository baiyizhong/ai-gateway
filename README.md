# AI Gateway

基于 **LiteLLM SDK + FastAPI** 的 AI 模型网关，支持多模型路由、负载均衡、缓存和监控。

> 无数据库依赖，仅使用 Redis。模型配置支持动态更新。

---

## 快速开始

### 本地开发

```bash
make install      # 安装依赖
make dev-deps     # 启动 Redis 容器
make dev          # 启动 AI Gateway
```

### Docker 模式

```bash
make docker-up    # 启动所有服务
make docker-down  # 停止
```

---

## 接口验证

### Chat Completions

```bash
curl -s -X POST http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{"model":"GLM-5","messages":[{"role":"user","content":"用一句话说你好"}],"max_tokens":500}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['choices'][0]['message']['content'])"
```

### Embeddings

```bash
curl -s -X POST http://localhost:4000/v1/embeddings \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{"model":"text-embedding-3-small","input":"Hello world"}' \
  | python3 -m json.tool
```

### Images

```bash
curl -s -X POST http://localhost:4000/v1/images/generations \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{"model":"dall-e-3","prompt":"A white cat","n":1,"size":"1024x1024"}' \
  | python3 -m json.tool
```

### Rerank

```bash
curl -s -X POST http://localhost:4000/v1/rerank \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{"model":"rerank-english-v3.0","query":"What is AI?","documents":["AI is artificial intelligence.","I like pizza."]}' \
  | python3 -m json.tool
```

### 模型列表

```bash
curl -s http://localhost:4000/v1/models \
  -H "Authorization: Bearer sk-gateway-master-key-2024" | python3 -m json.tool
```

### 健康检查

```bash
curl -s http://localhost:4000/health | python3 -m json.tool
```

---

## Admin API（动态配置）

### 添加模型

```bash
curl -s -X POST http://localhost:4000/admin/v1/models \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{
    "model_name": "gpt-4o-mini",
    "provider": "openai",
    "model_id": "gpt-4o-mini",
    "api_key_env": "OPENAI_API_KEY_1",
    "enabled": true
  }'
```

### 删除模型

```bash
curl -s -X DELETE http://localhost:4000/admin/v1/models/gpt-4o-mini \
  -H "Authorization: Bearer sk-gateway-master-key-2024"
```

### 黑名单管理

```bash
# 加入黑名单
curl -s -X POST http://localhost:4000/admin/v1/blacklist \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{"token": "sk-user-key-to-block", "reason": "revoked"}'

# 移除黑名单
curl -s -X DELETE http://localhost:4000/admin/v1/blacklist/<token_hash> \
  -H "Authorization: Bearer sk-gateway-master-key-2024"
```

### 限流配置

```bash
curl -s -X POST http://localhost:4000/admin/v1/rate-limits \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{"token": "sk-user-key", "model_type": "llm", "rpm_limit": 60}'
```

---

## 项目结构

```
src/
├── gateway.py          # FastAPI 主应用
├── config.py           # 配置管理（Redis 存储）
├── router.py           # LiteLLM Router 管理
├── auth.py             # 认证中间件
└── routes/
    ├── chat.py         # /v1/chat/completions
    ├── embeddings.py   # /v1/embeddings
    ├── images.py       # /v1/images/generations
    ├── rerank.py       # /v1/rerank
    ├── models.py       # /v1/models
    └── admin.py        # /admin/v1/*
```

---

## 测试

```bash
make test
```
