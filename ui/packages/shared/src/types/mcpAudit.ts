/** P2-F7 审计视图：按人 / 按 server / 按决策 / 按 trace。 */

export type McpAuditVerdict = 'allow' | 'deny'
export type McpAuditSubjectType = 'user' | 'aihub_user' | 'anonymous'

export interface McpAuditReasonCount {
  code: string
  count: number
}

export interface McpAuditOverview {
  hours: number
  decisions: {
    total: number
    allow: number
    deny: number
    subjects: number
    p50_latency_ms: number | null
    p95_latency_ms: number | null
    sampled: number
  }
  credentials: {
    total: number
    allow: number
    deny: number
    cached_hits: number
    reason_codes: McpAuditReasonCount[]
  }
  servers: number
  reasons: Array<{ decision: McpAuditVerdict; code: string; count: number }>
}

export interface McpAuditPerson {
  subject_type: McpAuditSubjectType
  subject_id: number | string | null
  user_id: number | null
  aihub_user_id: string | null
  name: string
  decisions: number
  denies: number
  exchanges: number
  exchange_failures: number
  cached_hits: number
  last_at: string | null
  reason_codes: McpAuditReasonCount[]
}

export interface McpAuditServer {
  server_name: string
  decisions: number
  denies: number
  exchanges: number
  exchange_failures: number
  last_at: string | null
  reason_codes: McpAuditReasonCount[]
}

export interface McpAuditDecisionRow {
  id: number
  created_at: string | null
  subject_type: string
  subject_id: number | null
  subject_name: string
  actor_kind: string
  actor_service_account_id: number | null
  server_name: string
  tool_name: string | null
  tool_key: string | null
  tool_risk_level: string
  decision: McpAuditVerdict
  reason_code: string
  policy_version: number | null
  trace_id: string | null
  latency_ms: number | null
}

export interface McpAuditCredentialRow {
  id: number
  created_at: string | null
  subject_type: string
  subject_id: string
  user_id: number | null
  subject_name: string
  actor_kind: string
  target: string
  provider: string
  result: McpAuditVerdict
  reason_code: string
  cached: boolean
  expires_in: number | null
  latency_ms: number | null
  trace_id: string | null
}

export interface McpAuditPeopleResult {
  hours: number
  items: McpAuditPerson[]
}

export interface McpAuditServersResult {
  hours: number
  items: McpAuditServer[]
}

export interface McpAuditDecisionListResult {
  hours: number
  page: number
  page_size: number
  total: number
  items: McpAuditDecisionRow[]
}

export interface McpAuditCredentialListResult {
  hours: number
  page: number
  page_size: number
  total: number
  items: McpAuditCredentialRow[]
}

export interface McpAuditTraceResult {
  trace_id: string
  decisions: McpAuditDecisionRow[]
  credentials: McpAuditCredentialRow[]
}

export interface McpAuditDecisionFilters {
  page?: number
  page_size?: number
  hours?: number
  user_id?: number
  server_name?: string
  tool_name?: string
  decision?: McpAuditVerdict | ''
  reason_code?: string
  trace_id?: string
}

export interface McpAuditCredentialFilters {
  page?: number
  page_size?: number
  hours?: number
  user_id?: number
  server_name?: string
  result?: McpAuditVerdict | ''
  reason_code?: string
  trace_id?: string
}
