<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave, RouterLink } from 'vue-router'
import PracticeDrawer from '@/components/PracticeDrawer.vue'
import { practiceApi as api, type PracticeListItem } from '@/services/practiceApi'

const items = ref<PracticeListItem[]>([]), cursor = ref<string | null>(null)
const loading = ref(false), error = ref(''), notice = ref(''), target = ref('')
const drawer = ref<InstanceType<typeof PracticeDrawer>>()
let alive = true
const pending = computed(() => items.value.filter(x => x.available && x.disposition !== 'archived' &&
  (x.disposition === 'saved' && !x.attempt_id || x.attempt_status === 'draft')))
const history = computed(() => items.value.filter(x => !pending.value.includes(x)))
const sections = computed(() => [
  { title: '待练与草稿', items: pending.value, empty: '暂无待练题目。面试复盘里点「稍后练」，它就会出现在这里。' },
  { title: '练习记录', items: history.value, empty: '提交后的结果和以往的作答会保留在这里。' },
])
function status(x: PracticeListItem) {
  if (!x.available) return '原问答不可用'
  if (x.attempt_status === 'draft') return '有草稿'
  if (x.job_status === 'succeeded') return '已完成'
  if (['queued', 'running', 'saved'].includes(x.job_status || '')) return '分析中'
  if (x.job_status) return '回答已保留'
  return '待练'
}
async function load(more = false) {
  if (loading.value) return
  loading.value = true; error.value = ''
  try {
    const page = await api.list(more ? cursor.value || '' : '')
    if (!alive) return
    if (more) {
      const known = new Set(items.value.map(x => x.id))
      items.value.push(...page.items.filter(x => !known.has(x.id)))
    } else items.value = page.items
    cursor.value = page.next_cursor
  } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '暂时无法读取补练记录' }
  finally { loading.value = false }
}
async function archive(x: PracticeListItem) {
  try {
    await api.disposition(x.id, 'archive')
    notice.value = '已移出待练。已保存的作答仍可在练习记录中查看。'
    await load()
  } catch (e) { error.value = e instanceof Error ? e.message : '暂时无法移除' }
}
async function open(id: string) {
  if (drawer.value?.busy || await drawer.value?.flush() === false) return
  target.value = id
}
onBeforeRouteLeave(async to => to.path === '/login' || (!drawer.value?.busy &&
  (await drawer.value?.flush() !== false || confirm('尚有未保存的修改，确定离开？'))))
onMounted(() => void load())
onBeforeUnmount(() => { alive = false })
</script>

<template>
  <div class="page practice-page">
    <RouterLink class="muted" to="/learning">← 学习中心</RouterLink>
    <div class="page-title"><div><h1>专项补练</h1><p>用几分钟把面试里没讲清的一点练扎实。</p></div>
      <RouterLink class="button secondary" to="/mock-interviews">查看面试</RouterLink></div>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }} <button class="button secondary" @click="load()">重新读取</button></p>
    <p v-if="loading && !items.length" role="status">正在读取练习记录…</p>
    <section v-for="section in sections" v-else :key="section.title">
      <h2>{{ section.title }}</h2>
      <p v-if="!section.items.length" class="empty">{{ section.empty }}</p>
      <article v-for="x in section.items" :key="x.id">
        <div><strong>{{ x.title }}</strong><span class="tag">{{ status(x) }}</span></div>
        <div class="actions"><button class="button primary" @click="open(x.id)">{{ !x.attempt_id ? '开始补练' : x.attempt_status === 'draft' && x.available ? '继续写' : '查看记录' }}</button>
          <button v-if="section.items === pending" class="button secondary" @click="archive(x)">移出待练</button></div>
      </article>
    </section>
    <button v-if="cursor" class="button secondary" :disabled="loading" @click="load(true)">更多练习记录</button>
    <PracticeDrawer v-if="target" :key="target" ref="drawer" :target-id="target" @close="target='';load()" />
  </div>
</template>
<style scoped>
.practice-page section{margin:25px 0}.practice-page h2{font-size:18px}.practice-page article,.empty{border:1px solid var(--line);background:#fff;border-radius:13px;padding:16px;margin:10px 0}.empty{color:var(--muted)}.practice-page article{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}.actions{display:flex;flex-wrap:wrap;gap:8px}.tag{margin-left:10px}
</style>
