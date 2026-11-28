-- P2-F7 审计视图：换票日志补 trace 关联，决策/换票两侧都建 trace 索引。
-- 只加列与索引，不改历史行（历史换票没有 trace 属正常，视图里显示为空）。

ALTER TABLE aihelms.credential_exchange_logs
    ADD COLUMN IF NOT EXISTS trace_id VARCHAR(64) NULL;

COMMENT ON COLUMN aihelms.credential_exchange_logs.trace_id IS
    'W3C trace id（来自 mcp_proxy 的 traceparent），用于与 authz_decision_logs 串链路';

CREATE INDEX IF NOT EXISTS idx_credential_trace
    ON aihelms.credential_exchange_logs (trace_id);
CREATE INDEX IF NOT EXISTS idx_decision_trace
    ON aihelms.authz_decision_logs (trace_id);
