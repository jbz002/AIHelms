<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  DateTimePicker,
  getLlmLogSummaryById,
  getLlmLogSummaries,
  getLlmLogSummaryFilters,
  toast,
  type LlmLogSummary,
  type LlmLogSummaryDetail,
  type LlmLogSummaryFilters,
} from '@aihelms/shared'
import Pagination from '../../../components/Pagination.vue'
import SearchableSelect from '../../../components/SearchableSelect.vue'
import LogDrawer from '../components/LogDrawer.vue'

const summaries = ref<LlmLogSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

const filters = ref<LlmLogSummaryFilters>({ users: [], ai_keys: [], models: [], user_key_pairs: [] })
const filterStartTime = ref('')
const filterEndTime = ref('')
const filterUserId = ref<number | ''>('')
const filterAiKeyId = ref<number | ''>('')
const filterModel = ref('')
const filterSessionId = ref('')

const drawerOpen = ref(false)
const detail = ref<LlmLogSummaryDetail | null>(null)

const userOptions = computed(() => filters.value.users.map((user) => ({
  value: user.id,
  label: user.display_name || user.username,
  searchText: `${user.username} ${user.department_name || ''}`,
})))

const userById = computed(() => new Map(filters.value.users.map((user) => [user.id, user])))

const keyUserIdsMap = computed(() => {
  const result = new Map<number, Set<number>>()
  for (const pair of filters.value.user_key_pairs) {
    const userIds = result.get(pair.ai_key_id) || new Set<number>()
    userIds.add(pair.user_id)
    result.set(pair.ai_key_id, userIds)
  }
  return result
})

const availableAiKeys = computed(() => {
  if (filterUserId.value === '') return filters.value.ai_keys
  return filters.value.ai_keys.filter((key) => (
    keyUserIdsMap.value.get(key.id)?.has(Number(filterUserId.value))
  ))
})

const aiKeyOptions = computed(() => availableAiKeys.value.map((key) => {
  const userIds = [...(keyUserIdsMap.value.get(key.id) || [])]
  const selectedUser = filterUserId.value === '' ? undefined : userById.value.get(Number(filterUserId.value))
  const userLabel = selectedUser
    ? (selectedUser.display_name || selectedUser.username)
    : userIds.length === 1
      ? (userById.value.get(userIds[0])?.display_name || userById.value.get(userIds[0])?.username || '未知人员')
      : `${userIds.length}人使用`
  const relatedUsers = userIds.map((userId) => {
    const user = userById.value.get(userId)
    return user ? `${user.display_name} ${user.username} ${user.department_name}` : ''
  }).join(' ')
  return {
    value: key.id,
    label: `${userLabel} / ${key.name} / ${key.key_token ?? ''}`.replace(/\/ $/, ''),
    searchText: `${relatedUsers} ${key.name} ${key.key_token ?? ''}`,
  }
}))

const modelOptions = computed(() => filters.value.models.map((model) => ({
  value: model,
  label: model,
})))

async function loadSummaries(): Promise<void> {
  loading.value = true
  try {
    const res = await getLlmLogSummaries({
      page: page.value,
      page_size: pageSize.value,
      start_time: filterStartTime.value || undefined,
      end_time: filterEndTime.value || undefined,
      user_id: filterUserId.value === '' ? undefined : Number(filterUserId.value),
      ai_key_id: filterAiKeyId.value === '' ? undefined : Number(filterAiKeyId.value),
      model: filterModel.value || undefined,
      session_id: filterSessionId.value.trim() || undefined,
    })
    summaries.value = res.items
    total.value = res.total
  } catch (e) {
    toast.error((e as { message?: string }).message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function loadFilters(): Promise<void> {
  try {
    filters.value = await getLlmLogSummaryFilters()
  } catch {
    /* ignore */
  }
}

function resetKeyIfMismatched(): void {
  if (filterAiKeyId.value !== '' && !availableAiKeys.value.some((key) => key.id === filterAiKeyId.value)) {
    filterAiKeyId.value = ''
  }
}

function handleSearch(): void {
  page.value = 1
  loadSummaries()
}

function handleReset(): void {
  filterStartTime.value = ''
  filterEndTime.value = ''
  filterUserId.value = ''
  filterAiKeyId.value = ''
  filterModel.value = ''
  filterSessionId.value = ''
  page.value = 1
  loadSummaries()
}

function handlePageChange(p: number): void {
  page.value = p
  loadSummaries()
}

async function openDetail(summary: LlmLogSummary): Promise<void> {
  try {
    detail.value = await getLlmLogSummaryById(summary.id)
    drawerOpen.value = true
  } catch (e) {
    toast.error((e as { message?: string }).message || '加载详情失败')
  }
}

function closeDetail(): void {
  drawerOpen.value = false
  setTimeout(() => {
    detail.value = null
  }, 100)
}

function formatTime(val: string | null): string {
  if (!val) return '—'
  return val.slice(0, 19)
}

function userLabel(summary: LlmLogSummary): string {
  if (!summary.user) return '—'
  const dept = summary.user.department_name ? ` (${summary.user.department_name})` : ''
  return `${summary.user.display_name || summary.user.username}${dept}`
}

onMounted(() => {
  loadFilters()
  loadSummaries()
})
</script>

<template>
  <div>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <DateTimePicker
        :model-value="filterStartTime"
        :max="filterEndTime || undefined"
        placeholder="开始时间"
        class="w-52"
        @update:model-value="filterStartTime = $event"
      />
      <span class="text-sm text-slate-400">至</span>
      <DateTimePicker
        :model-value="filterEndTime"
        :min="filterStartTime || undefined"
        placeholder="结束时间"
        class="w-52"
        @update:model-value="filterEndTime = $event"
      />
      <SearchableSelect
        v-model="filterUserId"
        :options="userOptions"
        placeholder="全部人员"
        search-placeholder="搜索姓名、账号或部门"
        class="w-44"
        @change="resetKeyIfMismatched"
      />
      <SearchableSelect
        v-model="filterAiKeyId"
        :options="aiKeyOptions"
        placeholder="全部 Key"
        search-placeholder="搜索人员、Key 或 Token"
        class="w-[20.8rem]"
      />
      <SearchableSelect
        v-model="filterModel"
        :options="modelOptions"
        placeholder="全部模型"
        search-placeholder="搜索模型"
        class="w-52"
      />
      <input
        v-model="filterSessionId"
        placeholder="Session ID"
        class="w-64 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm focus:border-purple-500 focus:outline-none"
      />
      <button
        class="rounded-lg bg-purple-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-purple-700"
        @click="handleSearch"
      >
        查询
      </button>
      <button
        class="rounded-lg bg-slate-100 px-4 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-200"
        @click="handleReset"
      >
        重置
      </button>
    </div>

    <div class="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
      这里保存超过 40 天的历史对话摘要：用户原话 + 最后一次模型输出。原始请求/返回已按保留策略清理。
    </div>

    <div v-if="loading" class="py-12 text-center text-sm text-slate-500">加载中...</div>
    <div v-else-if="summaries.length === 0" class="py-12 text-center text-sm text-slate-500">
      暂无历史摘要
    </div>
    <div v-else class="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <table class="w-full text-sm">
        <thead class="bg-slate-50">
          <tr>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">时间</th>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">用户</th>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">Key</th>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">模型</th>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">轮次</th>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">用户原话</th>
            <th class="px-4 py-2.5 text-left font-medium text-slate-700">Session ID</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="summary in summaries"
            :key="summary.id"
            class="cursor-pointer border-t border-slate-100 hover:bg-slate-50"
            @click="openDetail(summary)"
          >
            <td class="px-4 py-2.5 text-xs text-slate-500">{{ formatTime(summary.ended_at) }}</td>
            <td class="px-4 py-2.5 text-slate-900">{{ userLabel(summary) }}</td>
            <td class="px-4 py-2.5 font-mono text-xs text-slate-700">{{ summary.ai_key?.key_token || '—' }}</td>
            <td class="px-4 py-2.5 text-slate-700">{{ summary.model_group || summary.model || '—' }}</td>
            <td class="px-4 py-2.5 text-xs text-slate-600">{{ summary.request_count }}</td>
            <td class="max-w-xs truncate px-4 py-2.5 text-xs text-slate-600">
              {{ summary.user_messages_preview || '—' }}
            </td>
            <td class="px-4 py-2.5 font-mono text-xs text-slate-500">{{ summary.session_id || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <Pagination
      v-if="total > 0"
      :page="page"
      v-model:page-size="pageSize"
      :total="total"
      @change="handlePageChange"
    />

    <LogDrawer
      v-if="detail"
      :open="drawerOpen"
      :title="detail.model_group || detail.model || '历史摘要'"
      :subtitle="detail.session_id || detail.last_request_id"
      :header-tag="{ text: '历史摘要', color: 'bg-slate-100 text-slate-600' }"
      :info="[
        { label: '时间范围', value: `${formatTime(detail.started_at)} ~ ${formatTime(detail.ended_at)}` },
        { label: '操作人', value: userLabel(detail) },
        { label: 'Key', value: detail.ai_key?.key_token || '—' },
        { label: '模型', value: detail.model_group || detail.model || '—' },
        { label: '供应商', value: detail.provider || '—' },
        { label: 'Session ID', value: detail.session_id, mono: true },
        { label: '请求次数', value: detail.request_count },
        { label: '最后请求 ID', value: detail.last_request_id, mono: true },
      ]"
      :content-hidden="detail.content_hidden"
      :json-blocks="[
        { label: '用户原话', value: detail.user_messages, collapsed: false },
        { label: '最终输出', value: detail.final_response, collapsed: false },
      ]"
      @close="closeDetail"
    />
  </div>
</template>
