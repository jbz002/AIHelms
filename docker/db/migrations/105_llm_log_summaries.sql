-- LLM 日志保留策略：原始日志超过保留期（默认 40 天）先提炼摘要再删除。
-- 摘要口径：该会话内用户原话（含过程中每轮说的话，去重）+ 最后一次模型输出。
-- last_request_id 作为幂等键，重复执行不会产生重复摘要。

CREATE TABLE IF NOT EXISTS aihelms.llm_call_summaries (
    id BIGSERIAL PRIMARY KEY,
    last_request_id VARCHAR(500) UNIQUE NOT NULL,
    session_id VARCHAR(100),
    user_id BIGINT,
    ai_key_id BIGINT,
    model VARCHAR(128),
    model_group VARCHAR(128),
    provider VARCHAR(50),
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ NOT NULL,
    request_count INT NOT NULL DEFAULT 0,
    user_messages JSONB NOT NULL DEFAULT '[]',
    final_response TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_llm_log_summaries_started_at
    ON aihelms.llm_call_summaries(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_llm_log_summaries_session
    ON aihelms.llm_call_summaries(session_id);

-- 清理任务按会话聚合超期日志，补一个 (session_id, started_at) 索引避免全表扫描。
CREATE INDEX IF NOT EXISTS idx_llm_logs_session_started
    ON aihelms.llm_call_logs(session_id, started_at);

COMMENT ON TABLE aihelms.llm_call_summaries IS
    '超期 LLM 调用日志摘要：用户原话 + 最后一次模型输出，原始日志删除后仍可追溯';
