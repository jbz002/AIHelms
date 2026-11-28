import { request } from './request'
import type {
  McpAuditCredentialFilters,
  McpAuditCredentialListResult,
  McpAuditDecisionFilters,
  McpAuditDecisionListResult,
  McpAuditOverview,
  McpAuditPeopleResult,
  McpAuditServersResult,
  McpAuditTraceResult,
} from '../types/mcpAudit'

function toParams(
  filters: Record<string, string | number | boolean | undefined>,
): Record<string, string | number | boolean> {
  const params: Record<string, string | number | boolean> = {}
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined || value === '') continue
    params[key] = value
  }
  return params
}

export function getMcpAuditOverview(hours?: number): Promise<McpAuditOverview> {
  return request<McpAuditOverview>('/api/v1/mcp/audit/overview', {
    params: toParams({ hours }),
  })
}

export function listMcpAuditPeople(
  filters: { hours?: number; keyword?: string; limit?: number } = {},
): Promise<McpAuditPeopleResult> {
  return request<McpAuditPeopleResult>('/api/v1/mcp/audit/people', {
    params: toParams({ ...filters }),
  })
}

export function listMcpAuditServers(hours?: number): Promise<McpAuditServersResult> {
  return request<McpAuditServersResult>('/api/v1/mcp/audit/servers', {
    params: toParams({ hours }),
  })
}

export function listMcpAuditDecisions(
  filters: McpAuditDecisionFilters = {},
): Promise<McpAuditDecisionListResult> {
  return request<McpAuditDecisionListResult>('/api/v1/mcp/audit/decisions', {
    params: toParams({ ...filters }),
  })
}

export function listMcpAuditCredentials(
  filters: McpAuditCredentialFilters = {},
): Promise<McpAuditCredentialListResult> {
  return request<McpAuditCredentialListResult>('/api/v1/mcp/audit/credentials', {
    params: toParams({ ...filters }),
  })
}

export function getMcpAuditTrace(traceId: string): Promise<McpAuditTraceResult> {
  return request<McpAuditTraceResult>(
    `/api/v1/mcp/audit/trace/${encodeURIComponent(traceId)}`,
  )
}
