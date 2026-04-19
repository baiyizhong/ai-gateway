# AI Gateway

基于 LiteLLM 的 AI 模型网关，支持多模型路由、负载均衡、缓存和监控。

---

## 快速开始

### 本地开发（推荐）

```bash
make install      # 首次安装依赖
make dev-deps     # 启动 postgres + redis 容器（暴露 5432/6379 到本机）
make dev          # 本地启动 LiteLLM，连接上面的容器
```

> `.env` 里 `REDIS_HOST=localhost`、`DATABASE_URL=...@localhost:5432` 对应本地模式。

### Docker 完整模式

```bash
make docker-build  # 构建镜像
make docker-up     # 启动所有服务（litellm + postgres + redis）
make docker-down   # 停止所有服务
make docker-logs   # 实时查看日志
```

> Docker 模式通过 `docker-compose.yml` 里的环境变量将 `REDIS_HOST` 和数据库 host 覆盖为容器内网络名。

---

## 接口验证（curl）

网关启动后监听 `http://localhost:4000`，使用 master key 认证。

### Chat Completions - GLM-5

```bash
curl -s -X POST http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "GLM-5",
    "messages": [{"role": "user", "content": "用一句话说你好"}],
    "max_tokens": 500
  }' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['choices'][0]['message']['content'])"
```

> ⚠️ GLM-5 是推理模型，内部会先生成 `reasoning_content`，建议 `max_tokens` 设置 500 以上，否则输出内容可能为空。

### 查看完整响应（含推理过程）

```bash
curl -s -X POST http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "GLM-5",
    "messages": [{"role": "user", "content": "用一句话说你好"}],
    "max_tokens": 500
  }' | python3 -m json.tool
```

### 查看可用模型列表

```bash
curl -s http://localhost:4000/v1/models \
  -H "Authorization: Bearer sk-gateway-master-key-2024" \
  | python3 -m json.tool
```

### 健康检查

```bash
curl -s http://localhost:4000/health
```

---

## 测试

```bash
make test         # 运行单元 + 集成测试
make test-unit    # 仅运行属性测试
make test-int     # 仅运行集成测试
```

---

## 配置说明

| 文件 | 用途 |
|------|------|
| `config/config.local.yaml` | 本地开发配置（`make dev` 使用） |
| `config/config.yaml` | 完整生产配置 |
| `.env` | 环境变量（API keys、数据库、Redis） |
| `.env.example` | 环境变量模板 |
