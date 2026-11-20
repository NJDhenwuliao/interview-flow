<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import AppIcon from './AppIcon.vue'
import { useAuthStore } from '@/stores/auth'
import { liveApi } from '@/services/liveApi'
import { sessionTabId } from '@/services/sessionEvents'
import AccountMenu from './AccountMenu.vue'
import ModelSettingsDialog from './ModelSettingsDialog.vue'
import PersonalProfileDialog from './PersonalProfileDialog.vue'
import LongTermMemoryDialog from './LongTermMemoryDialog.vue'
import { useModelSettingsStore } from '@/stores/modelSettings'
import { provideModelSettings } from '@/composables/useModelSettings'
const auth = useAuthStore()
const modelSettings = useModelSettingsStore()
provideModelSettings(modelSettings, () => showAccount('settings'))
const route = useRoute()
const router = useRouter()
const menu = ref(false)
const profileVisible = ref(false)
const memoryVisible = ref(false)
const profileDialog = ref<InstanceType<typeof PersonalProfileDialog>>()
const memoryDialog = ref<InstanceType<typeof LongTermMemoryDialog>>()
const settingsDialog = ref<InstanceType<typeof ModelSettingsDialog>>()
function showAccount(kind: 'settings'|'profile'|'memory') {
  if(profileVisible.value&&kind!=='profile'&&!profileDialog.value?.requestClose())return
  if(memoryVisible.value&&kind!=='memory'&&!memoryDialog.value?.requestClose())return
  if(modelSettings.visible&&kind!=='settings'&&!settingsDialog.value?.requestClose())return
  if(kind==='settings')modelSettings.show()
  else if(kind==='profile')profileVisible.value=true
  else memoryVisible.value=true
}
const loggingOut = ref(false)
const error = ref('')
watch(() => auth.user?.id, () => {
  modelSettings.hide()
  profileVisible.value = false
  memoryVisible.value = false
  menu.value = false
  error.value = ''
}, { flush: 'sync' })
const items: { path: string; title: string; icon: string; planned?: boolean }[] = [
  { path: '/workspace', title: '工作台', icon: 'LayoutDashboard' },
  { path: '/materials', title: '面经资料', icon: 'FolderOpen' },
  { path: '/extractions', title: '整理与审核', icon: 'FileText' },
  { path: '/explore', title: '个人题库', icon: 'BookOpen' },
  { path: '/references', title: '参考资料', icon: 'FileText' },
  { path: '/training', title: '题库训练', icon: 'UsersRound' },
  { path: '/mock-interviews', title: '模拟面试', icon: 'MessagesSquare' },
  { path: '/learning', title: '学习中心', icon: 'ChartNoAxesCombined' },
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
  modelSettings.hide()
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
      <RouterLink to="/workspace" class="brand"><span class="brand-mark"><AppIcon name="SquareTerminal" /></span><span>InterviewFlow<small>面经与学习工作台</small></span></RouterLink>
      <div class="nav-caption">个人工作空间</div>
      <nav class="main-nav" aria-label="主导航">
        <RouterLink v-for="item in items" :key="item.path" :to="item.path" :class="{ active: route.path.startsWith(item.path) }" @click="menu = false">
          <AppIcon :name="item.icon" /><span>{{ item.title }}</span><small v-if="item.planned" class="muted">待接入</small>
        </RouterLink>
      </nav>
      <div class="sidebar-bottom">
        <div class="workspace-privacy"><AppIcon name="ShieldCheck" /><span>个人工作空间<small>资料与密钥仅自己可见</small></span></div>
      </div>
    </aside>
    <div class="app-body">
      <header class="topbar">
        <div class="breadcrumbs"><button class="icon-button mobile-menu" aria-label="打开导航" @click="menu = true"><AppIcon name="Menu" /></button><span>个人空间</span><AppIcon name="ChevronRight" :size="14" /><strong>{{ route.meta.title }}</strong><span class="tag green">已连接后端</span></div>
        <div class="header-actions">
          <RouterLink to="/materials?import=1" class="button primary compact"><AppIcon name="Plus" :size="16" />录入面经</RouterLink>
          <AccountMenu :key="auth.user.id" :display-name="auth.user.display_name" detail="个人空间 · 仅自己可见" can-logout can-profile can-memory :logging-out="loggingOut" @settings="showAccount('settings')" @profile="showAccount('profile')" @memory="showAccount('memory')" @logout="logout" />
        </div>
      </header>
      <main id="main-content"><p v-if="error" class="logout-error error-text" role="alert">{{ error }}</p><RouterView :key="auth.user.id + ':' + route.path" /></main>
    </div>
    <ModelSettingsDialog v-if="modelSettings.visible" ref="settingsDialog" :key="auth.user.id" />
    <PersonalProfileDialog v-if="profileVisible" ref="profileDialog" :key="auth.user.id" @close="profileVisible=false" />
    <LongTermMemoryDialog v-if="memoryVisible" ref="memoryDialog" :key="auth.user.id" @close="memoryVisible=false" />
  </div>
</template>
<style scoped>
.main-nav small { margin-left: auto; font-size: 10px; }
.logout-error { padding:12px 24px; background:#fff0ef; }
@media(max-width:600px) { .breadcrumbs > .tag { display:none; } }
</style>
