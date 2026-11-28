import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from '@aihelms/shared'

const router = createRouter({
  history: createWebHistory('/admin/'),
  routes: [
    {
      path: '/login',
      name: 'Login',
      component: () => import('../views/Login.vue'),
      meta: { requiresAuth: false },
    },
    {
      path: '/auth/callback',
      name: 'AuthCallback',
      component: () => import('../views/Callback.vue'),
      meta: { requiresAuth: false },
    },
    {
      path: '/',
      component: () => import('../layouts/AdminLayout.vue'),
      meta: { requiresAuth: true },
      children: [
        {
          path: '',
          name: 'Dashboard',
          component: () => import('../views/dashboard/DashboardView.vue'),
        },
        {
          path: 'departments',
          name: 'DepartmentManage',
          component: () => import('../views/departments/DepartmentManage.vue'),
          meta: { permission: 'department:read' },
        },
        {
          path: 'projects',
          name: 'ProjectManage',
          component: () => import('../views/projects/ProjectManage.vue'),
          meta: { permission: 'project:read' },
        },
        {
          path: 'users',
          name: 'UserList',
          component: () => import('../views/users/UserList.vue'),
          meta: { permission: 'user:read' },
        },
        {
          path: 'users/create',
          name: 'UserCreate',
          component: () => import('../views/users/UserForm.vue'),
          meta: { permission: 'user:create' },
        },
        {
          path: 'users/:id/edit',
          name: 'UserEdit',
          component: () => import('../views/users/UserForm.vue'),
          meta: { permission: 'user:update' },
        },
        {
          path: 'roles',
          name: 'RoleList',
          component: () => import('../views/roles/RoleList.vue'),
          meta: { permission: 'role:read' },
        },
        {
          path: 'ai-keys',
          name: 'AiKeyManage',
          component: () => import('../views/ai-keys/AiKeyManage.vue'),
          meta: { permission: 'user:read' },
        },
        {
          path: 'ai-keys/:id',
          name: 'AiKeyDetail',
          component: () => import('../views/ai-keys/AiKeyDetail.vue'),
          meta: { permission: 'user:read' },
        },
        {
          path: 'providers',
          name: 'ProviderManage',
          component: () => import('../views/providers/ProviderManage.vue'),
          meta: { permission: 'user:read' },
        },
        {
          path: 'models',
          name: 'ModelManage',
          component: () => import('../views/models/ModelManage.vue'),
          meta: { permission: 'user:read' },
        },
        {
          path: 'mcp',
          name: 'McpManage',
          component: () => import('../views/mcp/McpManage.vue'),
          meta: { permission: 'mcp:read' },
        },
        {
          path: 'mcp/authz',
          name: 'McpAuthz',
          component: () => import('../views/mcp/McpAuthz.vue'),
          meta: { permission: 'mcp:read' },
        },
        {
          path: 'mcp/audit',
          name: 'McpAudit',
          component: () => import('../views/mcp/McpAudit.vue'),
          meta: { permission: 'mcp:read' },
        },
        {
          path: 'skills',
          name: 'SkillManage',
          component: () => import('../views/skills/SkillManage.vue'),
          meta: { permission: 'skill:read' },
        },
        {
          path: 'ai-policies',
          name: 'AiPolicies',
          component: () => import('../views/ai-policies/AiPoliciesView.vue'),
          meta: { permission: 'ai_policies:read' },
        },
        {
          path: 'ai-policies/audits/:auditId',
          name: 'AiPoliciesAuditReport',
          component: () => import('../views/ai-policies/AuditReportView.vue'),
          meta: { permission: 'ai_policies:read' },
        },
        {
          path: 'ai-policies/rules',
          name: 'AiPoliciesRules',
          component: () => import('../views/ai-policies/RulesView.vue'),
          meta: { permission: 'ai_policies:read' },
        },
        {
          path: 'lab/docs',
          name: 'DocsMcp',
          component: () => import('../views/docs-mcp/DocsMcpView.vue'),
          meta: { permission: 'efficiency:read' },
        },
        {
          path: 'lab/docs/:libraryName',
          name: 'DocumentList',
          component: () => import('../views/docs-mcp/DocumentList.vue'),
          meta: { permission: 'document:read' },
        },
        {
          path: 'lab/docs/:libraryName/documents/:docId',
          name: 'DocumentDetail',
          component: () => import('../views/docs-mcp/DocumentViewer.vue'),
          meta: { permission: 'document:read' },
        },
        {
          path: 'lab/docs/:libraryName/documents/:docId/interfaces',
          name: 'DocumentInterfaces',
          component: () => import('../views/docs-mcp/DocumentInterfaces.vue'),
          meta: { permission: 'document:read' },
        },
        {
          path: 'lab/docs/:libraryName/interfaces',
          name: 'LibraryInterfaces',
          component: () => import('../views/docs-mcp/LibraryInterfaces.vue'),
          meta: { permission: 'document:read' },
        },
        {
          path: 'agents',
          name: 'AgentList',
          component: () => import('../views/agents/AgentList.vue'),
          meta: { permission: 'agent:read' },
        },
        {
          path: 'agents/:id',
          name: 'AgentDetail',
          component: () => import('../views/agents/AgentDetail.vue'),
          meta: { permission: 'agent:read' },
        },
        {
          path: 'resource-approval',
          name: 'ResourceApprovalManage',
          component: () => import('../views/resource-approval/ResourceApprovalManage.vue'),
          meta: { permission: 'resource_application:read' },
        },
        {
          path: 'publish-reviews',
          name: 'PublishReviewManage',
          component: () => import('../views/publish-review/PublishReviewManage.vue'),
          meta: { permission: 'publish_review:read' },
        },
        {
          path: 'platform-settings',
          name: 'PlatformSettings',
          component: () => import('../views/settings/PlatformSettings.vue'),
          meta: { permission: 'platform_settings:read' },
        },
        {
          path: 'audit',
          name: 'AuditLogManage',
          component: () => import('../views/audit/AuditLogManage.vue'),
          meta: { permission: 'audit_log:read' },
        },
        {
          path: 'api-keys',
          name: 'ApiKeyManage',
          component: () => import('../views/api-keys/ApiKeyManage.vue'),
          meta: { permission: 'api_key:read' },
        },
        {
          path: 'cli-tokens',
          name: 'CliTokenManage',
          component: () => import('../views/cli-tokens/CliTokenManage.vue'),
          meta: { permission: 'cli_token:read' },
        },
        {
          path: 'logs',
          name: 'LogsManage',
          component: () => import('../views/logs/LogsManage.vue'),
          meta: { permission: 'usage_log:read' },
        },
        {
          path: 'export-tasks',
          name: 'ExportTasksManage',
          component: () => import('../views/audit/ExportTasksManage.vue'),
          meta: { permission: 'usage_log:read' },
        },
        {
          path: 'business-scenarios',
          name: 'BusinessScenarioManage',
          component: () => import('../views/business-scenarios/BusinessScenarioManage.vue'),
          meta: { permission: 'user:read' },
        },
        {
          path: 'ai-health',
          name: 'AIHealth',
          component: () => import('../views/efficiency/HealthView.vue'),
          meta: { permission: 'efficiency:read' },
        },
        {
          path: 'efficiency',
          component: () => import('../views/efficiency/EfficiencyLayout.vue'),
          meta: { permission: 'efficiency:read' },
          children: [
            {
              path: '',
              name: 'EfficiencyOverview',
              component: () => import('../views/efficiency/OverviewView.vue'),
            },
            {
              path: 'adoption',
              name: 'EfficiencyAdoption',
              component: () => import('../views/efficiency/AdoptionView.vue'),
            },
            {
              path: 'cost',
              name: 'EfficiencyCost',
              component: () => import('../views/efficiency/CostView.vue'),
            },
            {
              path: 'budget',
              name: 'EfficiencyBudget',
              component: () => import('../views/efficiency/BudgetView.vue'),
            },
            {
              path: 'health',
              redirect: '/ai-health',
            },
            {
              path: 'reports',
              name: 'EfficiencyReports',
              component: () => import('../views/efficiency/ReportsView.vue'),
            },
          ],
        },
      ],
    },
  ],
})

router.beforeEach(async (to, _from, next) => {
  const token = localStorage.getItem('aihelms_token')
  // 从 AI Hub 跳转带 ?ticket=（无本地 token 时）：转交 AuthCallback 换 token
  const ticket = to.query.ticket
  if (typeof ticket === 'string' && ticket && !token && to.name !== 'AuthCallback') {
    next({ name: 'AuthCallback', query: { ticket } })
    return
  }
  if (to.meta.requiresAuth !== false && !token) {
    next({ name: 'Login' })
    return
  }
  if (to.name === 'Login' && token) {
    next({ name: 'Dashboard' })
    return
  }
  if (to.meta.requiresAuth !== false && token) {
    const { currentUser, fetchCurrentUser } = useAuth()
    if (!currentUser.value) {
      await fetchCurrentUser()
    }
    if (currentUser.value && !currentUser.value.is_admin) {
      localStorage.removeItem('aihelms_token')
      next({ name: 'Login' })
      return
    }
  }
  next()
})

export default router
