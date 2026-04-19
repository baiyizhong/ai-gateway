-- =============================================================================
-- 迁移脚本：001_create_custom_tables.sql
-- 用途：创建 AI 网关自定义扩展表（LiteLLM 内置表由 LiteLLM 自动管理）
--
-- 包含四张扩展表：
--   1. route_configs          - 路由扩展配置（System Prompt、超时、缓存策略）
--   2. model_type_rate_limits - 按 Model_Type 差异化限流配置
--   3. token_blacklist        - 已撤销凭证黑名单（Redis 为主，此表为持久化备份）
--   4. provider_key_status    - Provider 密钥多密钥轮询状态追踪
--
-- 所有 CREATE 语句使用 IF NOT EXISTS 保证幂等性，可重复执行。
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. route_configs
--    存储每个模型的路由扩展配置，包括 System Prompt 注入、超时和缓存策略。
--    model_name 对应 LiteLLM config.yaml 中的 model_name 字段。
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS route_configs (
    id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    model_name        VARCHAR(255) NOT NULL UNIQUE,  -- 对应 LiteLLM model_name
    system_prompt     TEXT,
    timeout_seconds   INT         NOT NULL DEFAULT 30,
    cache_enabled     BOOLEAN     NOT NULL DEFAULT true,
    cache_ttl_seconds INT         NOT NULL DEFAULT 3600,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_route_configs_model ON route_configs(model_name);

-- -----------------------------------------------------------------------------
-- 2. model_type_rate_limits
--    按 (token_hash, model_type) 存储差异化限流配置。
--    token_hash 为 LiteLLM_VerificationToken.token 的 SHA-256 哈希值（64 位十六进制）。
--    model_type 取值：llm | multimodal | image | embedding | rerank
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS model_type_rate_limits (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash  VARCHAR(64) NOT NULL,  -- 关联 LiteLLM_VerificationToken.token 的 SHA-256 哈希
    model_type  VARCHAR(32) NOT NULL,  -- llm | multimodal | image | embedding | rerank
    rpm_limit   INT,
    tpm_limit   INT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (token_hash, model_type)
);

-- -----------------------------------------------------------------------------
-- 3. token_blacklist
--    已撤销凭证的持久化存储。Redis 为实时检查主存储，此表用于持久化备份和恢复。
--    expires_at 为凭证自然过期时间，到期后可由定时任务自动清除过期记录。
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS token_blacklist (
    token_hash  VARCHAR(64) PRIMARY KEY,
    revoked_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ,           -- 凭证自然过期时间，到期后自动清除
    reason      VARCHAR(255)
);

CREATE INDEX IF NOT EXISTS idx_blacklist_expires ON token_blacklist(expires_at);

-- -----------------------------------------------------------------------------
-- 4. provider_key_status
--    追踪多密钥轮询场景下各 Provider 密钥的健康状态。
--    key_prefix 为密钥前缀（脱敏标识，不存储完整密钥）。
--    status 取值：active | invalid
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS provider_key_status (
    id                   UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    provider             VARCHAR(32) NOT NULL,
    key_prefix           VARCHAR(8)  NOT NULL,   -- 密钥前缀（脱敏标识）
    status               VARCHAR(16) NOT NULL DEFAULT 'active',  -- active | invalid
    consecutive_failures INT         NOT NULL DEFAULT 0,
    last_failure_at      TIMESTAMPTZ,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
