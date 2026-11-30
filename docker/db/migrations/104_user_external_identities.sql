-- 多身份源登录：外部身份绑定表。
-- 一个本地用户可绑定多个外部身份（AI Hub / OIDC ...），(provider, external_id) 唯一。
-- users.aihub_user_id 保留兼容历史 AI Hub 绑定，新供应商写本表。

CREATE TABLE IF NOT EXISTS aihelms.user_external_identities (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES aihelms.users(id) ON DELETE CASCADE,
    provider VARCHAR(32) NOT NULL,
    external_id VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_external_identities_provider_external
    ON aihelms.user_external_identities (provider, external_id);
CREATE INDEX IF NOT EXISTS idx_user_external_identities_user_id
    ON aihelms.user_external_identities (user_id);

COMMENT ON TABLE aihelms.user_external_identities IS
    '外部身份源绑定（provider + external_id → 本地用户），多 SSO 并存时按此表定位用户';
