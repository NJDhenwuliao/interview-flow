<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import AppIcon from './AppIcon.vue'

defineProps<{ displayName: string; detail: string; canLogout?: boolean; loggingOut?: boolean; canProfile?: boolean; canMemory?: boolean }>()
const emit = defineEmits<{ settings: []; logout: []; profile: []; memory: [] }>()
const expanded = ref(false)
const root = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const menu = ref<HTMLElement>()
const menuId = useId()
const initial = (name: string) => Array.from(name.trim())[0] || '用'
const items = computed(() => Array.from(menu.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? []))

async function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) { await nextTick(); items.value[0]?.focus() }
}
function close(restore = false) {
  expanded.value = false
  if (restore) trigger.value?.focus()
}
function choose(kind: 'settings' | 'logout' | 'profile' | 'memory') {
  close(true)
  if (kind === 'settings') emit('settings')
  else if (kind === 'profile') emit('profile')
  else if (kind === 'memory') emit('memory')
  else emit('logout')
}
function outside(event: PointerEvent) {
  if (!root.value?.contains(event.target as Node)) close()
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); close(true) }
  else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault()
    const index = items.value.indexOf(document.activeElement as HTMLButtonElement)
    const target = event.key === 'Home' ? 0 : event.key === 'End' ? items.value.length - 1
      : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.value.length) % items.value.length
    items.value[target]?.focus()
  }
}
function focusout(event: FocusEvent) {
  // During a native focus transition activeElement can briefly be <body>.
  // Use the destination so moving between menu buttons cannot remove the click target.
  if (event.relatedTarget && !root.value?.contains(event.relatedTarget as Node)) close()
}
onMounted(() => document.addEventListener('pointerdown', outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
</script>

<template>
  <div ref="root" class="account-menu" @focusout="focusout">
    <button ref="trigger" class="account-trigger" :aria-label="`${displayName}，账号菜单`"
      aria-haspopup="menu" :aria-expanded="expanded" :aria-controls="menuId"
      @click="toggle" @keydown.down.prevent="expanded || toggle()" @keydown.esc.prevent="close(true)">
      <span class="account-avatar" aria-hidden="true">{{ initial(displayName) }}</span>
      <span class="account-name">{{ displayName }}</span>
      <AppIcon name="ChevronDown" :size="14" :class="{ rotated: expanded }" />
    </button>
    <div v-if="expanded" :id="menuId" ref="menu" class="account-dropdown" role="menu"
      aria-label="账号设置" @keydown="keydown">
      <div class="account-summary" role="presentation">
        <span class="account-avatar" aria-hidden="true">{{ initial(displayName) }}</span>
        <div><strong>{{ displayName }}</strong><small>{{ detail }}</small></div>
      </div>
      <button role="menuitem" @click="choose('settings')"><AppIcon name="Settings2" /><span>模型设置<small>聊天模型与 Embedding 配置</small></span><AppIcon name="ChevronRight" :size="14" /></button>
      <button v-if="canProfile" role="menuitem" @click="choose('profile')"><AppIcon name="UserRound" /><span>个人信息<small>经验、技术栈、项目、开源与简历</small></span><AppIcon name="ChevronRight" :size="14" /></button>
      <button v-if="canMemory" role="menuitem" @click="choose('memory')"><AppIcon name="Brain" /><span>长期记忆<small>查看、编辑和管理AI记住的内容</small></span><AppIcon name="ChevronRight" :size="14" /></button>
      <button v-if="canLogout" role="menuitem" class="account-logout" :disabled="loggingOut" @click="choose('logout')">
        <AppIcon name="LogOut" /><span>{{ loggingOut ? '正在退出…' : '退出登录' }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.account-menu { position:relative; flex-shrink:0; }
.account-trigger { display:flex; align-items:center; gap:9px; border:1px solid transparent; background:transparent; border-radius:10px; padding:5px 8px; min-height:42px; }
.account-trigger:hover,.account-trigger[aria-expanded=true] { background:var(--soft); border-color:var(--line); }
.account-trigger:focus-visible { outline:2px solid var(--primary); outline-offset:3px; }
.account-avatar { width:32px; height:32px; display:grid; place-items:center; flex-shrink:0; border-radius:50%; background:#e2f1ec; color:var(--primary); font-weight:600; }
.account-name { max-width:112px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:12px; font-weight:600; }
.rotated { transform:rotate(180deg); }
.account-dropdown { position:absolute; top:calc(100% + 9px); right:0; width:min(290px,calc(100vw - 28px)); padding:7px; border:1px solid var(--line); border-radius:14px; background:white; box-shadow:0 12px 40px #182c4224; }
.account-summary { display:flex; gap:12px; align-items:center; padding:12px 9px 16px; margin-bottom:5px; border-bottom:1px solid var(--line); min-width:0; }
.account-summary > div { min-width:0; }.account-summary strong { display:block; overflow-wrap:anywhere; font-size:14px; }
small { display:block; color:var(--muted); font-size:11px; margin-top:4px; font-weight:400; }
.account-dropdown button { display:flex; align-items:center; gap:11px; width:100%; padding:11px 10px; border:0; border-radius:8px; background:transparent; text-align:left; font-size:13px; }
.account-dropdown button:hover,.account-dropdown button:focus-visible { background:var(--soft); outline:none; }
.account-dropdown button > span { flex:1; }.account-dropdown .account-logout { color:#b44242; margin-top:5px; }
@media(max-width:760px) { .account-name { display:none; }.account-trigger { gap:4px; padding:3px; min-height:36px; }.account-avatar { width:30px; height:30px; } }
</style>
