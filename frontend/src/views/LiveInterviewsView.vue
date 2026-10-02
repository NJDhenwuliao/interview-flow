<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { interviewApi, interviewLabels, type InterviewSession } from '@/services/interviewApi'
const items = ref<InterviewSession[]>([]), page = ref(1), more = ref(false), busy = ref(false), error = ref('')
let active = true
async function load() {
  busy.value = true; error.value = ''
  try { const result = await interviewApi.list(page.value); if (active) { items.value = result.items; more.value = result.has_more } }
  catch (e) { if (active) error.value = e instanceof Error ? e.message : '读取面试记录失败' }
  finally { if (active) busy.value = false }
}
async function remove(s: InterviewSession) {
  if (!confirm('删除此面试及其问答、评价和复盘？')) return
  busy.value = true
  try { await interviewApi.remove(s.id, s.row_version); if (active) await load() }
  catch (e) { if (active) { error.value = e instanceof Error ? e.message : '删除失败'; busy.value = false } }
}
onMounted(load); onBeforeUnmount(() => { active = false })
</script>
<template>
  <div class="page">
    <div class="page-title"><div><div class="eyebrow">PRACTICE WITH EVIDENCE</div><h1>模拟面试</h1><p>从个人题库出发，在回答、追问与复盘中检验理解。</p></div><RouterLink to="/interviews/new" class="button primary">开始一场面试</RouterLink></div>
    <div class="intro"><div><span class="tag green">文字面试 Agent</span><h2>让每一次练习都有依据</h2><p>训练模式在每组问题结束后反馈；模拟模式结束后统一复盘。支持暂停、恢复与短期草稿。</p></div><span class="intro-mark" aria-hidden="true">Q → A</span></div>
    <p v-if="error" class="error-text" role="alert">{{ error }} <button class="button secondary" @click="load">刷新</button></p>
    <p v-if="busy" role="status">正在读取…</p>
    <div v-else-if="!items.length && !error" class="empty-state"><h2>你的第一场练习从这里开始</h2><p>先整理面经进入个人题库，再选择目标岗位与参考资料。</p><RouterLink to="/explore">前往个人题库 →</RouterLink></div>
    <div class="records"><article v-for="s in items" :key="s.id" class="record"><div class="tag-row"><span class="tag" :class="{ green: s.status === 'completed' }">{{ interviewLabels[s.status] }}</span><span class="tag">{{ s.mode === 'training' ? '训练模式' : '模拟模式' }}</span></div><h2>{{ s.settings.target.role }}</h2><p class="muted">{{ s.settings.target.company || '通用岗位练习' }} · {{ s.question_limit }} 个主题 · {{ new Date(s.created_at).toLocaleString() }}</p><div class="form-actions"><RouterLink :to="`/interviews/${s.id}${s.status === 'completed' ? '/report' : ''}`" class="button primary">{{ s.status === 'completed' ? '查看复盘' : '继续面试' }}</RouterLink><button class="button secondary" :disabled="busy" @click="remove(s)">删除</button></div></article></div>
    <div class="pagination"><span>第 {{ page }} 页</span><div><button class="button secondary" :disabled="busy || page === 1" @click="page--; load()">上一页</button><button class="button secondary" :disabled="busy || !more" @click="page++; load()">下一页</button></div></div>
  </div>
</template>
<style scoped>
.intro{display:flex;justify-content:space-between;gap:24px;padding:32px;background:#eff7f2;border:1px solid #d9e9df;border-radius:16px;margin-bottom:28px}.intro h2{margin:14px 0}.intro p{max-width:630px;color:#576b61;line-height:1.8}.intro-mark{font-size:46px;color:#97b4a4;align-self:center;white-space:nowrap}.records{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}.record{background:white;border:1px solid var(--line);border-radius:14px;padding:24px}.record h2{margin:18px 0 10px;overflow-wrap:anywhere}@media(max-width:700px){.records{grid-template-columns:1fr}.intro{padding:22px}.intro-mark{display:none}}
</style>
