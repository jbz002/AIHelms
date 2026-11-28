<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  getMcpAuditOverview,
  getMcpAuditTrace,
  listMcpAuditCredentials,
  listMcpAuditDecisions,
  listMcpAuditPeople,
  listMcpAuditServers,
  toast,
  type McpAuditCredentialRow,
  type McpAuditDecisionRow,
  type McpAuditOverview,
  type McpAuditPerson,
  type McpAuditServer,
  type McpAuditTraceResult,
} from '@aihelms/shared'
import { Activity, KeyRound, ListChecks, RefreshCw, Search, Server, Users, X } from 'lucide-vue-next'

const WINDOWS = [
  { hours: 1, label: '最近 1 小时' },
  { hours: 24, label: '最近 24 小时' },
  { hours: 168, label: '最近 7 天' },
  { hours: 720, label: '最近 30 天' },
]

const hours = ref(24)
const tab = ref<'people' | 'servers' | 'details'>('people')
const loading = ref(false)
const detailLoading = ref(false)

const overview = ref<McpAuditOverview | null>(null)
const people = ref<McpAuditPerson[]>([])
const servers = ref<McpAuditServer[]>([])
const keyword = ref('')

const detailKind = ref<'decisions' | 'credentials'>('decisions')
const filterDecision = ref<'' | 'allow' | 'deny'>('')
const filterServer = ref('')
const filterTool = ref('')
const filterReason = ref('')
const filterTrace = ref('')
const filterUserId = ref<number | null>(null)
const filterUserLabel = ref('')

const page = ref(1)
const pageSize = 20
const total = ref(0)
const decisionRows = ref<McpAuditDecisionRow[]>([])
const credentialRows = ref<McpAuditCredentialRow[]>([])

const trace = ref<McpAuditTraceResult | null>(null)
const traceQuery = ref('')
const traceLoading = ref(false)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const serverOptions = computed(() => servers.value.map((s) => s.server_name))
const reasonOptions = computed(() => {
  const set = new Set<string>()
  for (const item of overview.value?.reasons ?? []) set.add(item.code)
  for (const item of overview.value?.credentials.reason_codes ?? []) set.add(item.code)
  return Array.from(set).sort()
})

function percent(part: number, whole: number): string {
  if (!whole) return '0%'
  return `${Math.round((part / whole) * 100)}%`
}

function subjectLabel(person: McpAuditPerson): string {
  if (person.subject_type === 'anonymous') return person.name || '未识别主体'
  if (person.subject_type === 'aihub_user') {
    return `未登记（AI Hub ${person.aihub_user_id || person.subject_id}）`
  }
  return person.name || `#${person.subject_id}`
}

function actorLabel(row: McpAuditDecisionRow): string {
  if (row.actor_kind === 'service') {
    return row.actor_service_account_id
      ? `服务账号 #${row.actor_service_account_id}`
      : '服务账号'
  }
  return '人类会话'
}

function reasonText(codes: Array<{ code: string; count: number }>): string {
  if (!codes.length) return '—'
  return codes.map((item) => `${item.code}×${item.count}`).join('，')
}

async function loadSummary(): Promise<void> {
  loading.value = true
  try {
    const [overviewRes, peopleRes, serversRes] = await Promise.all([
      getMcpAuditOverview(hours.value),
      listMcpAuditPeople({ hours: hours.value, keyword: keyword.value, limit: 200 }),
      listMcpAuditServers(hours.value),
    ])
    overview.value = overviewRes
    people.value = peopleRes.items
    servers.value = serversRes.items
  } catch (e) {
    toast.error((e as { message?: string }).message || '加载审计概览失败')
  } finally {
    loading.value = false
  }
}

async function loadDetails(): Promise<void> {
  detailLoading.value = true
  try {
    if (detailKind.value === 'decisions') {
      const res = await listMcpAuditDecisions({
        page: page.value,
        page_size: pageSize,
        hours: hours.value,
        user_id: filterUserId.value ?? undefined,
        server_name: filterServer.value,
        tool_name: filterTool.value.trim(),
        decision: filterDecision.value,
        reason_code: filterReason.value,
        trace_id: filterTrace.value.trim(),
      })
      decisionRows.value = res.items
      total.value = res.total
    } else {
      const res = await listMcpAuditCredentials({
        page: page.value,
        page_size: pageSize,
        hours: hours.value,
        user_id: filterUserId.value ?? undefined,
        server_name: filterServer.value,
        result: filterDecision.value,
        reason_code: filterReason.value,
        trace_id: filterTrace.value.trim(),
      })
      credentialRows.value = res.items
      total.value = res.total
    }
  } catch (e) {
    toast.error((e as { message?: string }).message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function switchTab(next: 'people' | 'servers' | 'details'): Promise<void> {
  tab.value = next
  if (next === 'details') {
    page.value = 1
    await loadDetails()
  }
}

async function switchWindow(value: number): Promise<void> {
  hours.value = value
  page.value = 1
  trace.value = null
  await loadSummary()
  if (tab.value === 'details') await loadDetails()
}

async function applyFilters(): Promise<void> {
  page.value = 1
  await loadDetails()
}

async function resetFilters(): Promise<void> {
  filterDecision.value = ''
  filterServer.value = ''
  filterTool.value = ''
  filterReason.value = ''
  filterTrace.value = ''
  filterUserId.value = null
  filterUserLabel.value = ''
  page.value = 1
  await loadDetails()
}

async function switchKind(kind: 'decisions' | 'credentials'): Promise<void> {
  detailKind.value = kind
  page.value = 1
  await loadDetails()
}

async function turnPage(delta: number): Promise<void> {
  const next = page.value + delta
  if (next < 1 || next > totalPages.value) return
  page.value = next
  await loadDetails()
}

async function drillPerson(person: McpAuditPerson): Promise<void> {
  if (!person.user_id) {
    toast.error('该主体未在平台登记，无法按人下钻；可用 trace 或 server 过滤')
    return
  }
  filterUserId.value = person.user_id
  filterUserLabel.value = subjectLabel(person)
  detailKind.value = 'decisions'
  tab.value = 'details'
  page.value = 1
  await loadDetails()
}

async function drillServer(serverName: string): Promise<void> {
  filterServer.value = serverName
  filterUserId.value = null
  filterUserLabel.value = ''
  detailKind.value = 'decisions'
  tab.value = 'details'
  page.value = 1
  await loadDetails()
}

async function openTrace(traceId: string | null): Promise<void> {
  const value = (traceId || '').trim()
  if (!value) return
  traceQuery.value = value
  traceLoading.value = true
  try {
    trace.value = await getMcpAuditTrace(value)
    if (!trace.value.decisions.length && !trace.value.credentials.length) {
      toast.error('该 trace 没有记录（可能已超过保留期，或不是本平台的调用）')
    }
  } catch (e) {
    toast.error((e as { message?: string }).message || '查询 trace 失败')
  } finally {
    traceLoading.value = false
  }
}

function closeTrace(): void {
  trace.value = null
  traceQuery.value = ''
}

onMounted(loadSummary)
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-5 p-6">
    <header class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-slate-900">MCP 审计</h1>
        <p class="mt-1 text-sm text-slate-500">
          网关调用的授权决策与换票记录：按人、按 server、按决策下钻，一个 trace id 串起同一次调用。
          只记录判定与结果码，不含票与工具入参。
        </p>
      </div>
      <div class="flex items-center gap-2">
        <select
          :value="hours"
          class="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-purple-400 focus:outline-none"
          @change="switchWindow(Number(($event.target as HTMLSelectElement).value))"
        >
          <option v-for="item in WINDOWS" :key="item.hours" :value="item.hours">
            {{ item.label }}
          </option>
        </select>
        <button
          class="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 transition-colors hover:bg-slate-50"
          @click="loadSummary()"
        >
          <RefreshCw class="h-4 w-4" /> 刷新
        </button>
      </div>
    </header>

    <div class="flex flex-wrap items-center gap-2">
      <div class="flex flex-1 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">
        <Search class="h-4 w-4 text-slate-400" />
        <input
          v-model="traceQuery"
          class="w-full text-sm text-slate-700 focus:outline-none"
          placeholder="输入 trace id（32 位 hex）串起一次调用的全部记录"
          @keyup.enter="openTrace(traceQuery)"
        />
      </div>
      <button
        class="rounded-lg bg-purple-600 px-3 py-2 text-sm font-medium text-white transition-colors hover:bg-purple-500"
        :disabled="traceLoading"
        @click="openTrace(traceQuery)"
      >
        {{ traceLoading ? '查询中...' : '按 trace 查询' }}
      </button>
    </div>

    <div v-if="loading" class="py-12 text-center text-sm text-slate-500">加载中...</div>

    <template v-else>
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="rounded-xl border border-slate-200 bg-white p-4">
          <div class="flex items-center gap-1.5 text-xs text-slate-500">
            <ListChecks class="h-3.5 w-3.5" /> 授权决策
          </div>
          <div class="mt-1 text-2xl font-semibold text-slate-900">
            {{ overview?.decisions.total ?? 0 }}
          </div>
          <div class="mt-1 text-xs text-slate-500">
            拒绝 {{ overview?.decisions.deny ?? 0 }}（{{ percent(overview?.decisions.deny ?? 0, overview?.decisions.total ?? 0) }}）
            · 涉及 {{ overview?.decisions.subjects ?? 0 }} 人
          </div>
        </div>
        <div class="rounded-xl border border-slate-200 bg-white p-4">
          <div class="flex items-center gap-1.5 text-xs text-slate-500">
            <KeyRound class="h-3.5 w-3.5" /> 换票
          </div>
          <div class="mt-1 text-2xl font-semibold text-slate-900">
            {{ overview?.credentials.total ?? 0 }}
          </div>
          <div class="mt-1 text-xs text-slate-500">
            失败 {{ overview?.credentials.deny ?? 0 }} · 缓存命中 {{ overview?.credentials.cached_hits ?? 0 }}
          </div>
        </div>
        <div class="rounded-xl border border-slate-200 bg-white p-4">
          <div class="flex items-center gap-1.5 text-xs text-slate-500">
            <Activity class="h-3.5 w-3.5" /> PDP 时延
          </div>
          <div class="mt-1 text-2xl font-semibold text-slate-900">
            {{ overview?.decisions.p95_latency_ms ?? '—' }}
            <span class="text-sm font-normal text-slate-500">ms P95</span>
          </div>
          <div class="mt-1 text-xs text-slate-500">
            P50 {{ overview?.decisions.p50_latency_ms ?? '—' }} ms · 样本 {{ overview?.decisions.sampled ?? 0 }}
          </div>
        </div>
        <div class="rounded-xl border border-slate-200 bg-white p-4">
          <div class="flex items-center gap-1.5 text-xs text-slate-500">
            <Server class="h-3.5 w-3.5" /> 覆盖
          </div>
          <div class="mt-1 text-2xl font-semibold text-slate-900">{{ overview?.servers ?? 0 }}</div>
          <div class="mt-1 text-xs text-slate-500">个 Server 有调用记录</div>
        </div>
      </div>

      <div v-if="trace" class="rounded-xl border border-purple-200 bg-purple-50/50 p-4">
        <div class="flex items-start justify-between gap-3">
          <div>
            <div class="text-sm font-medium text-purple-800">
              Trace <span class="font-mono text-xs">{{ trace.trace_id }}</span>
            </div>
            <div class="mt-1 text-xs text-slate-600">
              决策 {{ trace.decisions.length }} 条 · 换票 {{ trace.credentials.length }} 条
            </div>
          </div>
          <button class="text-slate-500 hover:text-slate-700" @click="closeTrace">
            <X class="h-4 w-4" />
          </button>
        </div>
        <div v-if="!trace.decisions.length && !trace.credentials.length" class="mt-3 text-sm text-slate-500">
          没有记录。
        </div>
        <div v-else class="mt-3 space-y-2">
          <div
            v-for="row in trace.decisions"
            :key="`d-${row.id}`"
            class="flex flex-wrap items-center gap-2 rounded-lg bg-white px-3 py-2 text-xs text-slate-700"
          >
            <span class="font-mono text-slate-400">{{ row.created_at }}</span>
            <span class="rounded bg-slate-100 px-1.5 py-0.5">决策</span>
            <span>{{ row.subject_name || row.subject_type }}</span>
            <span class="text-slate-400">→</span>
            <span class="font-mono">{{ row.server_name }}/{{ row.tool_name || '-' }}</span>
            <span
              class="rounded px-1.5 py-0.5"
              :class="row.decision === 'allow' ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'"
            >
              {{ row.decision }}
            </span>
            <span class="text-slate-500">{{ row.reason_code }}</span>
            <span class="ml-auto text-slate-400">{{ row.latency_ms ?? '—' }} ms</span>
          </div>
          <div
            v-for="row in trace.credentials"
            :key="`c-${row.id}`"
            class="flex flex-wrap items-center gap-2 rounded-lg bg-white px-3 py-2 text-xs text-slate-700"
          >
            <span class="font-mono text-slate-400">{{ row.created_at }}</span>
            <span class="rounded bg-slate-100 px-1.5 py-0.5">换票</span>
            <span>{{ row.subject_name || row.subject_id }}</span>
            <span class="text-slate-400">→</span>
            <span class="font-mono">{{ row.target }}</span>
            <span
              class="rounded px-1.5 py-0.5"
              :class="row.result === 'allow' ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'"
            >
              {{ row.result }}
            </span>
            <span class="text-slate-500">{{ row.reason_code }}</span>
            <span v-if="row.cached" class="text-slate-400">缓存</span>
            <span class="ml-auto text-slate-400">{{ row.latency_ms ?? '—' }} ms</span>
          </div>
        </div>
      </div>

      <div class="flex items-center gap-1 border-b border-slate-200">
        <button
          class="flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm"
          :class="tab === 'people' ? 'border-purple-600 font-medium text-purple-700' : 'border-transparent text-slate-500 hover:text-slate-700'"
          @click="switchTab('people')"
        >
          <Users class="h-4 w-4" /> 按人（{{ people.length }}）
        </button>
        <button
          class="flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm"
          :class="tab === 'servers' ? 'border-purple-600 font-medium text-purple-700' : 'border-transparent text-slate-500 hover:text-slate-700'"
          @click="switchTab('servers')"
        >
          <Server class="h-4 w-4" /> 按 server（{{ servers.length }}）
        </button>
        <button
          class="flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm"
          :class="tab === 'details' ? 'border-purple-600 font-medium text-purple-700' : 'border-transparent text-slate-500 hover:text-slate-700'"
          @click="switchTab('details')"
        >
          <ListChecks class="h-4 w-4" /> 按决策
        </button>
      </div>

      <template v-if="tab === 'people'">
        <div class="flex items-center gap-2">
          <div class="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5">
            <Search class="h-3.5 w-3.5 text-slate-400" />
            <input
              v-model="keyword"
              class="w-56 text-sm text-slate-700 focus:outline-none"
              placeholder="姓名 / AI Hub id / 本地 id"
              @keyup.enter="loadSummary()"
            />
          </div>
          <button
            class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
            @click="loadSummary()"
          >
            查询
          </button>
        </div>

        <div v-if="!people.length" class="rounded-xl border border-dashed border-slate-200 py-12 text-center text-sm text-slate-500">
          该时间窗内没有决策或换票记录。
        </div>
        <div v-else class="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <table class="w-full text-sm">
            <thead class="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th class="px-4 py-2.5 font-medium">主体</th>
                <th class="px-4 py-2.5 font-medium">决策 / 拒绝</th>
                <th class="px-4 py-2.5 font-medium">换票 / 失败</th>
                <th class="px-4 py-2.5 font-medium">主要原因码</th>
                <th class="px-4 py-2.5 font-medium">最近活动</th>
                <th class="px-4 py-2.5 font-medium"></th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="person in people" :key="`${person.subject_type}-${person.subject_id}`" class="hover:bg-slate-50">
                <td class="px-4 py-2.5">
                  <div class="text-slate-900">{{ subjectLabel(person) }}</div>
                  <div v-if="person.aihub_user_id && person.subject_type === 'user'" class="text-xs text-slate-400">
                    AI Hub {{ person.aihub_user_id }}
                  </div>
                </td>
                <td class="px-4 py-2.5 text-slate-700">
                  {{ person.decisions }}
                  <span v-if="person.denies" class="ml-1 text-xs text-rose-600">拒 {{ person.denies }}</span>
                </td>
                <td class="px-4 py-2.5 text-slate-700">
                  {{ person.exchanges }}
                  <span v-if="person.exchange_failures" class="ml-1 text-xs text-rose-600">失败 {{ person.exchange_failures }}</span>
                </td>
                <td class="px-4 py-2.5 text-xs text-slate-500">{{ reasonText(person.reason_codes) }}</td>
                <td class="px-4 py-2.5 text-xs text-slate-500">{{ person.last_at || '—' }}</td>
                <td class="px-4 py-2.5 text-right">
                  <button class="text-xs text-purple-600 hover:text-purple-800" @click="drillPerson(person)">
                    查看明细
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <template v-else-if="tab === 'servers'">
        <div v-if="!servers.length" class="rounded-xl border border-dashed border-slate-200 py-12 text-center text-sm text-slate-500">
          该时间窗内没有 server 调用记录。
        </div>
        <div v-else class="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <table class="w-full text-sm">
            <thead class="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th class="px-4 py-2.5 font-medium">Server</th>
                <th class="px-4 py-2.5 font-medium">决策 / 拒绝</th>
                <th class="px-4 py-2.5 font-medium">换票 / 失败</th>
                <th class="px-4 py-2.5 font-medium">原因码</th>
                <th class="px-4 py-2.5 font-medium">最近活动</th>
                <th class="px-4 py-2.5 font-medium"></th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="item in servers" :key="item.server_name" class="hover:bg-slate-50">
                <td class="px-4 py-2.5 font-mono text-xs text-slate-900">{{ item.server_name }}</td>
                <td class="px-4 py-2.5 text-slate-700">
                  {{ item.decisions }}
                  <span v-if="item.denies" class="ml-1 text-xs text-rose-600">拒 {{ item.denies }}</span>
                </td>
                <td class="px-4 py-2.5 text-slate-700">
                  {{ item.exchanges }}
                  <span v-if="item.exchange_failures" class="ml-1 text-xs text-rose-600">失败 {{ item.exchange_failures }}</span>
                </td>
                <td class="px-4 py-2.5 text-xs text-slate-500">{{ reasonText(item.reason_codes) }}</td>
                <td class="px-4 py-2.5 text-xs text-slate-500">{{ item.last_at || '—' }}</td>
                <td class="px-4 py-2.5 text-right">
                  <button class="text-xs text-purple-600 hover:text-purple-800" @click="drillServer(item.server_name)">
                    查看明细
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>

      <template v-else>
        <div class="flex flex-wrap items-center gap-2">
          <div class="flex overflow-hidden rounded-lg border border-slate-200">
            <button
              class="px-3 py-1.5 text-sm"
              :class="detailKind === 'decisions' ? 'bg-purple-600 text-white' : 'bg-white text-slate-600 hover:bg-slate-50'"
              @click="switchKind('decisions')"
            >
              决策明细
            </button>
            <button
              class="px-3 py-1.5 text-sm"
              :class="detailKind === 'credentials' ? 'bg-purple-600 text-white' : 'bg-white text-slate-600 hover:bg-slate-50'"
              @click="switchKind('credentials')"
            >
              换票明细
            </button>
          </div>

          <select
            v-model="filterDecision"
            class="rounded-md border border-slate-200 px-2 py-1.5 text-sm"
          >
            <option value="">全部结果</option>
            <option value="allow">allow</option>
            <option value="deny">deny</option>
          </select>
          <select v-model="filterServer" class="rounded-md border border-slate-200 px-2 py-1.5 text-sm">
            <option value="">全部 Server</option>
            <option v-for="name in serverOptions" :key="name" :value="name">{{ name }}</option>
          </select>
          <select v-model="filterReason" class="rounded-md border border-slate-200 px-2 py-1.5 text-sm">
            <option value="">全部原因码</option>
            <option v-for="code in reasonOptions" :key="code" :value="code">{{ code }}</option>
          </select>
          <input
            v-if="detailKind === 'decisions'"
            v-model="filterTool"
            class="rounded-md border border-slate-200 px-2 py-1.5 text-sm"
            placeholder="工具名（精确）"
          />
          <input
            v-model="filterTrace"
            class="rounded-md border border-slate-200 px-2 py-1.5 font-mono text-xs"
            placeholder="trace id"
          />
          <button
            class="rounded-lg bg-purple-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-purple-500"
            @click="applyFilters"
          >
            查询
          </button>
          <button
            class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
            @click="resetFilters"
          >
            重置
          </button>
          <span
            v-if="filterUserId"
            class="flex items-center gap-1 rounded-full bg-purple-100 px-2 py-1 text-xs text-purple-700"
          >
            主体：{{ filterUserLabel || `#${filterUserId}` }}
            <button class="text-purple-500 hover:text-purple-700" @click="filterUserId = null; filterUserLabel = ''; applyFilters()">
              <X class="h-3 w-3" />
            </button>
          </span>
        </div>

        <div v-if="detailLoading" class="py-10 text-center text-sm text-slate-500">加载中...</div>
        <div
          v-else-if="detailKind === 'decisions' && !decisionRows.length"
          class="rounded-xl border border-dashed border-slate-200 py-10 text-center text-sm text-slate-500"
        >
          没有符合条件的决策记录。
        </div>
        <div
          v-else-if="detailKind === 'credentials' && !credentialRows.length"
          class="rounded-xl border border-dashed border-slate-200 py-10 text-center text-sm text-slate-500"
        >
          没有符合条件的换票记录。
        </div>

        <div v-else class="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <table v-if="detailKind === 'decisions'" class="w-full text-sm">
            <thead class="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th class="px-3 py-2.5 font-medium">时间</th>
                <th class="px-3 py-2.5 font-medium">主体</th>
                <th class="px-3 py-2.5 font-medium">执行者</th>
                <th class="px-3 py-2.5 font-medium">Server / 工具</th>
                <th class="px-3 py-2.5 font-medium">决定</th>
                <th class="px-3 py-2.5 font-medium">原因码</th>
                <th class="px-3 py-2.5 font-medium">时延</th>
                <th class="px-3 py-2.5 font-medium">trace</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="row in decisionRows" :key="row.id" class="hover:bg-slate-50">
                <td class="px-3 py-2.5 font-mono text-xs text-slate-500">{{ row.created_at }}</td>
                <td class="px-3 py-2.5 text-slate-800">
                  {{ row.subject_name || (row.subject_id ? `#${row.subject_id}` : row.subject_type) }}
                </td>
                <td class="px-3 py-2.5 text-xs text-slate-500">{{ actorLabel(row) }}</td>
                <td class="px-3 py-2.5">
                  <div class="font-mono text-xs text-slate-700">{{ row.server_name }}</div>
                  <div class="text-xs text-slate-500">
                    {{ row.tool_name || '—' }}
                    <span v-if="row.tool_risk_level && row.tool_risk_level !== 'read'" class="ml-1 rounded bg-amber-100 px-1 text-amber-700">
                      {{ row.tool_risk_level }}
                    </span>
                  </div>
                </td>
                <td class="px-3 py-2.5">
                  <span
                    class="rounded px-1.5 py-0.5 text-xs"
                    :class="row.decision === 'allow' ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'"
                  >
                    {{ row.decision }}
                  </span>
                </td>
                <td class="px-3 py-2.5 text-xs text-slate-500">{{ row.reason_code }}</td>
                <td class="px-3 py-2.5 text-xs text-slate-500">{{ row.latency_ms ?? '—' }} ms</td>
                <td class="px-3 py-2.5">
                  <button
                    v-if="row.trace_id"
                    class="font-mono text-xs text-purple-600 hover:text-purple-800"
                    @click="openTrace(row.trace_id)"
                  >
                    {{ row.trace_id.slice(0, 8) }}…
                  </button>
                  <span v-else class="text-xs text-slate-400">—</span>
                </td>
              </tr>
            </tbody>
          </table>

          <table v-else class="w-full text-sm">
            <thead class="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th class="px-3 py-2.5 font-medium">时间</th>
                <th class="px-3 py-2.5 font-medium">主体</th>
                <th class="px-3 py-2.5 font-medium">目标</th>
                <th class="px-3 py-2.5 font-medium">结果</th>
                <th class="px-3 py-2.5 font-medium">原因码</th>
                <th class="px-3 py-2.5 font-medium">缓存 / 有效期</th>
                <th class="px-3 py-2.5 font-medium">时延</th>
                <th class="px-3 py-2.5 font-medium">trace</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="row in credentialRows" :key="row.id" class="hover:bg-slate-50">
                <td class="px-3 py-2.5 font-mono text-xs text-slate-500">{{ row.created_at }}</td>
                <td class="px-3 py-2.5 text-slate-800">
                  {{ row.subject_name || `AI Hub ${row.subject_id}` }}
                </td>
                <td class="px-3 py-2.5 font-mono text-xs text-slate-700">{{ row.target }}</td>
                <td class="px-3 py-2.5">
                  <span
                    class="rounded px-1.5 py-0.5 text-xs"
                    :class="row.result === 'allow' ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'"
                  >
                    {{ row.result }}
                  </span>
                </td>
                <td class="px-3 py-2.5 text-xs text-slate-500">{{ row.reason_code }}</td>
                <td class="px-3 py-2.5 text-xs text-slate-500">
                  {{ row.cached ? '缓存命中' : '现换' }}
                  <span v-if="row.expires_in" class="text-slate-400">/ {{ row.expires_in }}s</span>
                </td>
                <td class="px-3 py-2.5 text-xs text-slate-500">{{ row.latency_ms ?? '—' }} ms</td>
                <td class="px-3 py-2.5">
                  <button
                    v-if="row.trace_id"
                    class="font-mono text-xs text-purple-600 hover:text-purple-800"
                    @click="openTrace(row.trace_id)"
                  >
                    {{ row.trace_id.slice(0, 8) }}…
                  </button>
                  <span v-else class="text-xs text-slate-400">—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="flex items-center justify-between text-xs text-slate-500">
          <span>共 {{ total }} 条</span>
          <div class="flex items-center gap-2">
            <button
              class="rounded-md border border-slate-200 px-2 py-1 hover:bg-slate-50 disabled:opacity-40"
              :disabled="page <= 1"
              @click="turnPage(-1)"
            >
              上一页
            </button>
            <span>{{ page }} / {{ totalPages }}</span>
            <button
              class="rounded-md border border-slate-200 px-2 py-1 hover:bg-slate-50 disabled:opacity-40"
              :disabled="page >= totalPages"
              @click="turnPage(1)"
            >
              下一页
            </button>
          </div>
        </div>
      </template>
    </template>
  </div>
</template>
