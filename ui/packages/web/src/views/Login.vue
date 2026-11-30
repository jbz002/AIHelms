<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getLoginProviders, useAuth } from '@aihelms/shared'
import type { LoginProviders } from '@aihelms/shared'

const { redirectToAiHub, redirectToOidc } = useAuth()
const providers = ref<LoginProviders | null>(null)
const oidcLoading = ref(false)
const oidcError = ref('')

// 生产同源（nginx），dev 两 app 分端口（web 4002 / admin 4001），需跨端口跳转
const adminLoginUrl = import.meta.env.DEV
  ? `${location.protocol}//${location.hostname}:4001/admin/login`
  : '/admin/login'

onMounted(async () => {
  try {
    providers.value = await getLoginProviders()
  } catch {
    // 拉不到身份源列表时退回 AI Hub 单入口，不阻塞登录
    providers.value = {
      aihub: { enabled: true, display_name: 'AI Hub' },
      oidc: { enabled: false, display_name: '' },
    }
  }
})

function handleSso(): void {
  redirectToAiHub(
    import.meta.env.VITE_AI_HUB_URL,
    import.meta.env.VITE_AI_HUB_APP_CODE,
    '/auth/callback',
  )
}

async function handleOidc(): Promise<void> {
  oidcLoading.value = true
  oidcError.value = ''
  try {
    await redirectToOidc('/auth/callback')
  } catch (e) {
    oidcError.value = e instanceof Error ? e.message : '跳转登录失败'
    oidcLoading.value = false
  }
}
</script>

<template>
  <div class="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-50">
    <!-- 毛玻璃卡片 -->
    <div class="relative z-10 w-full max-w-[420px] rounded-2xl border border-slate-200/60 bg-white p-8 shadow-xl">
      <!-- Logo -->
      <div class="mb-8 space-y-3 text-center">
        <img src="/static/img/logo.png" alt="AI 资源中心" class="mx-auto h-10 w-auto object-contain" />
        <h1 class="text-2xl font-semibold tracking-tight text-slate-900">欢迎回来</h1>
        <p class="text-sm text-slate-500">登录你的 AI 身份</p>
      </div>

      <!-- AI Hub SSO 登录 -->
      <button
        v-if="!providers || providers.aihub.enabled"
        type="button"
        @click="handleSso"
        class="flex h-11 w-full items-center justify-center rounded-lg border border-slate-200 bg-white text-sm font-medium text-slate-700 transition-all hover:bg-slate-50 active:scale-[0.98]"
      >
        AI Hub 登录
      </button>

      <!-- OpenID Connect 统一登录（后端未配置时不显示） -->
      <button
        v-if="providers?.oidc.enabled"
        type="button"
        :disabled="oidcLoading"
        @click="handleOidc"
        class="mt-3 flex h-11 w-full items-center justify-center rounded-lg bg-purple-600 text-sm font-medium text-white transition-all hover:bg-purple-700 active:scale-[0.98] disabled:opacity-60"
      >
        {{ oidcLoading ? '跳转中...' : providers.oidc.display_name }}
      </button>
      <p v-if="oidcError" class="mt-2 text-center text-xs text-red-500">{{ oidcError }}</p>

      <!-- 底部切换 -->
      <p class="mt-6 text-center text-xs text-slate-400">
        管理员？
        <a :href="adminLoginUrl" class="text-purple-600 hover:underline">切换到管理后台</a>
      </p>
    </div>

    <!-- 版权信息 -->
    <p class="absolute bottom-6 left-1/2 -translate-x-1/2 text-xs text-slate-400">
      &copy; {{ new Date().getFullYear() }} AIHelms. All rights reserved.
    </p>
  </div>
</template>
