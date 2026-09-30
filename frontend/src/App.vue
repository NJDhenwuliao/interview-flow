<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import AppIcon from './components/AppIcon.vue'
import { useAppStore } from './stores/app'
import { isMock } from './services/api'
import LiveShell from './components/LiveShell.vue'
import AccountMenu from './components/AccountMenu.vue'
import ModelSettingsDialog from './components/ModelSettingsDialog.vue'
import { useModelSettingsStore } from './stores/modelSettings'
import { provideModelSettings } from './composables/useModelSettings'
const store = useAppStore()
const modelSettings = useModelSettingsStore()
provideModelSettings(modelSettings)
const route = useRoute()
const menuOpen = ref(false)
const nav = [
  { path: '/workspace', name: '工作台', icon: 'LayoutDashboard' },
  { path: '/explore', name: '面经探索', icon: 'BookOpen' },
  { path: '/interviews', name: '模拟面试', icon: 'UsersRound' },
  { path: '/learning', name: '学习复盘', icon: 'ChartNoAxesCombined' },
  { path: '/materials', name: '面经资料', icon: 'FolderOpen' },
]
const section = computed(
  () => nav.find((n) => route.path.startsWith(n.path))?.name || '模型与隐私设置',
)
watch(
  () => route.fullPath,
  () => (menuOpen.value = false),
)
onMounted(() => { if (isMock) void store.load() })
</script>

<template>
  <LiveShell v-if="!isMock" />
  <div v-else class="app-shell">
    <button v-if="menuOpen" class="nav-backdrop" aria-label="关闭导航" @click="menuOpen = false" />
    <aside :class="['sidebar', { 'is-open': menuOpen }]">
      <RouterLink class="brand" to="/explore"
        ><span class="brand-mark"><AppIcon name="SquareTerminal" :size="23" /></span
        ><span>InterviewFlow<small>面经与面试工作台</small></span></RouterLink
      >
      <div class="nav-caption">个人工作空间</div>
      <nav class="main-nav" aria-label="主导航">
        <RouterLink
          v-for="item in nav"
          :key="item.path"
          :to="item.path"
          :class="{ active: route.path.startsWith(item.path) }"
          ><AppIcon :name="item.icon" /><span>{{ item.name }}</span
          ><span v-if="item.path === '/learning' && store.reviewCount" class="nav-count">{{
            store.reviewCount
          }}</span></RouterLink
        >
      </nav>
      <div class="sidebar-bottom">
        <div class="workspace-privacy"><AppIcon name="ShieldCheck" /><span>本机演示空间<small>示例用户与资料 · 未连接后端</small></span></div>
      </div>
    </aside>
    <div class="app-body">
      <header class="topbar">
        <div class="breadcrumbs">
          <button class="icon-button mobile-menu" aria-label="打开导航" @click="menuOpen = true">
            <AppIcon name="Menu" /></button
          ><span>{{ section }}</span
          ><AppIcon name="ChevronRight" :size="14" /><strong>{{
            route.meta.title || '题库学习'
          }}</strong
          ><span v-if="isMock" class="demo-badge">演示环境</span>
        </div>
        <div class="header-actions">
          <RouterLink to="/interviews/new" class="button secondary compact"
            ><AppIcon name="Play" :size="14" /><span>发起模拟面试</span></RouterLink
          ><RouterLink to="/materials?import=1" class="button primary compact"
            ><AppIcon name="Plus" :size="16" /><span>导入面经</span></RouterLink
          ><AccountMenu display-name="林同学" detail="演示用户 · 本机示例空间" @settings="modelSettings.show" />
        </div>
      </header>
      <main id="main-content">
        <div v-if="store.loading" class="page-loading" role="status">
          <AppIcon name="LoaderCircle" class="spin" :size="25" />正在载入工作空间
        </div>
        <div v-else-if="store.error" class="empty-state">
          <AppIcon name="CircleHelp" :size="32" />
          <h2>暂时无法加载</h2>
          <p>{{ store.error }}</p>
          <button class="button primary" @click="store.load">重新加载</button>
        </div>
        <RouterView v-else />
      </main>
      <nav class="mobile-bottom" aria-label="移动端导航">
        <RouterLink
          v-for="item in nav.slice(0, 4)"
          :key="item.path"
          :to="item.path"
          :class="{ active: route.path.startsWith(item.path) }"
          ><AppIcon :name="item.icon" :size="20" /><span>{{ item.name }}</span></RouterLink
        ><button @click="modelSettings.show"
          ><AppIcon name="Settings2" :size="20" /><span>设置</span></button
        >
      </nav>
    </div>
    <ModelSettingsDialog v-if="modelSettings.visible" />
    <div v-if="store.toast" class="toast" role="status">
      <AppIcon name="Check" />{{ store.toast }}
    </div>
  </div>
</template>
