<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import AppIcon from './AppIcon.vue'
import { useAuthStore } from '@/stores/auth'
import { liveApi } from '@/services/liveApi'
import { sessionTabId } from '@/services/sessionEvents'
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const menu = ref(false)
const loggingOut = ref(false)
const error = ref('')
const items = [
  { path: '/workspace', title: '工作台', icon: 'LayoutDashboard' },
  { path: '/materials', title: '面经资料', icon: 'FolderOpen' },
  { path: '/extractions', title: '整理与审核', icon: 'FileText' },
  { path: '/explore', title: '个人题库', icon: 'BookOpen' },
  { path: '/references', title: '参考资料', icon: 'FileText' },
  { path: '/settings', title: '模型设置', icon: 'Settings' },
  { path: '/interviews', title: '模拟面试', icon: 'UsersRound', planned: true },
  { path: '/learning', title: '学习复盘', icon: 'ChartNoAxesCombined', planned: true },
]
let channel: BroadcastChannel | null = null
function expired() {
  auth.clear()
  if (route.path !== '/login') void router.replace('/login')
}
function otherSessionChanged(event: MessageEvent) {
  if (event.data?.type !== 'session-changed' || event.data.sender === sessionTabId) return
  // Clear rendered private data before revalidating; don't keep another user's list.
  expired()
  auth.checked = false
}
async function logout() {
  loggingOut.value = true
  error.value = ''
  try {
    await liveApi.logout()
    channel?.postMessage({ type: 'session-changed', sender: sessionTabId })
    expired()
  } catch {
    error.value = '退出未完成，请重试；服务端会话尚未确认撤销。'
  } finally { loggingOut.value = false }
}
onMounted(() => {
  window.addEventListener('interviewflow:unauthorized', expired)
  if ('BroadcastChannel' in window) {
    channel = new BroadcastChannel('interviewflow-session')
    channel.onmessage = otherSessionChanged
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('interviewflow:unauthorized', expired)
  channel?.close()
})
</script>

<template>
  <RouterView v-if="route.path === '/login'" />
  <div v-else-if="!auth.user" class="empty-state" role="status">正在确认登录状态…</div>
  <div v-else class="app-shell">
    <button v-if="menu" class="nav-backdrop" aria-label="关闭导航" @click="menu = false" />
    <aside :class="['sidebar', { 'is-open': menu }]">
      <RouterLink to="/workspace" class="brand"><span class="brand-mark"><AppIcon name="SquareTerminal" /></span><span>InterviewFlow<small>面经与面试工作台</small></span></RouterLink>
      <div class="nav-caption">个人工作空间</div>
      <nav class="main-nav" aria-label="主导航">
        <RouterLink v-for="item in items" :key="item.path" :to="item.path" :class="{ active: route.path.startsWith(item.path) }" @click="menu = false">
          <AppIcon :name="item.icon" /><span>{{ item.title }}</span><small v-if="item.planned" class="muted">待接入</small>
        </RouterLink>
      </nav>
      <div class="sidebar-bottom">
        <div class="profile"><span class="avatar">{{ auth.user.display_name.slice(0, 1) }}</span><span><strong>{{ auth.user.display_name }}</strong><small>个人空间 · 仅自己可见</small></span></div>
        <button class="button secondary live-logout" :disabled="loggingOut" @click="logout">{{ loggingOut ? '正在退出…' : '退出登录' }}</button>
        <p v-if="error" class="error-text" role="alert">{{ error }}</p>
      </div>
    </aside>
    <div class="app-body">
      <header class="topbar">
        <div class="breadcrumbs"><button class="icon-button mobile-menu" aria-label="打开导航" @click="menu = true"><AppIcon name="Menu" /></button><span>个人空间</span><AppIcon name="ChevronRight" :size="14" /><strong>{{ route.meta.title }}</strong><span class="tag green">已连接后端</span></div>
        <RouterLink to="/materials?import=1" class="button primary compact"><AppIcon name="Plus" :size="16" />录入面经</RouterLink>
      </header>
      <main id="main-content"><RouterView :key="auth.user.id + ':' + route.path" /></main>
    </div>
  </div>
</template>
<style scoped>
.live-logout { width: 100%; margin-top: 14px; }
.main-nav small { margin-left: auto; font-size: 10px; }
.profile strong { max-width: 130px; overflow: hidden; text-overflow: ellipsis; display: block; }
</style>
