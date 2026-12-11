<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Download } from 'lucide-vue-next'
import LlmLogsTab from './tabs/LlmLogsTab.vue'
import LlmSummaryTab from './tabs/LlmSummaryTab.vue'
import McpLogsTab from './tabs/McpLogsTab.vue'
import SkillLogsTab from './tabs/SkillLogsTab.vue'
import AgentLogsTab from './tabs/AgentLogsTab.vue'

const route = useRoute()
const router = useRouter()

const TABS = [
  { value: 'llm', label: '模型调用', component: LlmLogsTab },
  { value: 'llm-summary', label: '历史摘要', component: LlmSummaryTab },
  { value: 'mcp', label: 'MCP 调用', component: McpLogsTab },
  { value: 'skill', label: 'Skill 使用', component: SkillLogsTab },
  { value: 'agent', label: '智能体使用', component: AgentLogsTab },
] as const

type TabValue = typeof TABS[number]['value']

function readTabFromUrl(): TabValue {
  const t = route.query.tab as string
  if (TABS.some((x) => x.value === t)) return t as TabValue
  return 'llm'
}

const activeTab = ref<TabValue>(readTabFromUrl())

const currentComponent = computed(() => TABS.find((t) => t.value === activeTab.value)?.component)

function switchTab(tab: TabValue): void {
  activeTab.value = tab
  router.replace({ query: { ...route.query, tab } })
}

watch(() => route.query.tab, () => {
  activeTab.value = readTabFromUrl()
})

onMounted(() => {
  if (!route.query.tab) {
    router.replace({ query: { ...route.query, tab: activeTab.value } })
  }
})
</script>

<template>
  <div>
    <div class="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold text-slate-900">日志管理</h1>
        <p class="mt-1 text-sm text-slate-500">
          查看用户的模型 / MCP / Skill / 智能体调用记录
        </p>
      </div>
      <button
        class="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-sm transition-colors hover:border-purple-300 hover:text-purple-700"
        @click="router.push('/export-tasks')"
      >
        <Download class="h-4 w-4" />
        导出任务
      </button>
    </div>

    <div class="mb-4 flex gap-1 rounded-xl bg-slate-100 p-1">
      <button
        v-for="tab in TABS"
        :key="tab.value"
        class="flex-1 rounded-lg px-4 py-2 text-sm font-medium transition-colors"
        :class="activeTab === tab.value
          ? 'bg-white text-purple-700 shadow-sm'
          : 'text-slate-600 hover:text-slate-900'"
        @click="switchTab(tab.value)"
      >
        {{ tab.label }}
      </button>
    </div>

    <component :is="currentComponent" :key="activeTab" />
  </div>
</template>
