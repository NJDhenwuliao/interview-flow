<script setup lang="ts">
import ReferenceIndexStatus from '@/components/ReferenceIndexStatus.vue'
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import { answerApi, type Reference, type ReferenceSummary, type ReferenceInput, type ReferenceVersion, type Chunk } from '@/services/answerApi'
const items = ref<ReferenceSummary[]>([])
const page = ref(1), more = ref(false), search = ref('')
let appliedSearch = ''
const current = ref<Reference | null>(null)
const history = ref<ReferenceVersion[]>([]), historyPage = ref(1), historyMore = ref(false)
const chunks = ref<Chunk[]>([]), chunkPage = ref(1), chunkMore = ref(false)
const historical = ref<ReferenceVersion | null>(null)
const editing = ref(false), busy = ref(false), error = ref(''), notice = ref(''), ack = ref(false)
const empty = (): ReferenceInput => ({
  title: '', raw_text: '', content_format: 'markdown', source_url: '', source_note: '',
  technology: '', tech_version: '', license_note: '用户确认有权录入和使用', authorization_ack: true, is_demo: false,
})
const form = ref(empty())
const fileInput = ref<HTMLInputElement | null>(null)
const importKind = ref<'word' | 'text'>('word')
function chooseFile(kind: 'word' | 'text') {
  importKind.value = kind
  const input = fileInput.value
  if (!input || busy.value) return
  input.accept = kind === 'word' ? '.docx' : '.md,.txt'
  input.click()
}
const route = useRoute()
let active = true
let retry: { signature: string; key: string } | null = null
onBeforeRouteLeave(to => to.path === '/login' || (!busy.value && (!editing.value || confirm('离开将丢弃未保存草稿，是否继续？'))))
onBeforeRouteUpdate(() => !busy.value && (!editing.value || confirm('切换资料将丢弃未保存草稿，是否继续？')))
function unload(e: BeforeUnloadEvent) { if (editing.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => { window.addEventListener('beforeunload', unload); void run(async () => {
  await load()
  if (typeof route.query.reference === 'string' && /^[0-9a-f-]{36}$/i.test(route.query.reference)) await details(route.query.reference)
}) })
watch(() => route.query.reference, value => {
  // The route guard already obtained permission to discard the draft.
  if (typeof value === 'string' && /^[0-9a-f-]{36}$/i.test(value)) {
    editing.value = false
    void run(() => details(value))
  }
})
onBeforeUnmount(() => { active = false; window.removeEventListener('beforeunload', unload) })
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await fn() } catch (e) { if (active) error.value = e instanceof Error ? e.message : '操作失败' }
  finally { if (active) busy.value = false }
}
async function load() {
  const result = await answerApi.references(page.value, appliedSearch)
  if (active) { items.value = result.items; more.value = result.has_more }
}
async function details(id: string) {
  const [detail, versions, blocks] = await Promise.all([answerApi.reference(id), answerApi.versions(id), answerApi.chunks(id)])
  if (!active) return
  current.value = detail; history.value = versions.items; chunks.value = blocks.items
  historyPage.value = 1; chunkPage.value = 1; historyMore.value = versions.has_more; chunkMore.value = blocks.has_more
  historical.value = null
}
function open(id: string) {
  if (editing.value && !confirm('丢弃未保存草稿？')) return
  editing.value = false
  void run(() => details(id))
}
function edit(create = false) {
  if (editing.value && !confirm('丢弃未保存草稿？')) return
  if (create) { current.value = null; history.value = []; chunks.value = []; historical.value = null }
  form.value = current.value ? { ...empty(), ...current.value.metadata, title: current.value.title,
    raw_text: current.value.raw_text, is_demo: current.value.is_demo } : empty()
  ack.value = false; editing.value = true; retry = null
}
async function importFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  // Serialize the read with save/navigation/edit actions. A late file read must
  // never overwrite a different draft or text entered while reading.
  await run(async () => {
    if (/\.docx$/i.test(file.name)) {
      if (file.size > 5 * 1024 * 1024) throw new Error('Word 文件最多 5 MiB')
      const result = await answerApi.importWord(file)
      if (active) {
        form.value.raw_text = result.raw_text; form.value.content_format = result.content_format
        if (!form.value.title) form.value.title = Array.from(file.name.replace(/\.docx$/i, '')).slice(0, 160).join('')
        notice.value = result.notice
      }
      return
    }
    if (!/\.(md|txt)$/i.test(file.name) || file.size > 120000) throw new Error('仅支持不超过120KB的 UTF-8 .md / .txt 文件')
    const body = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()).replace(/\r\n?/g, '\n')
    if (body.includes('\0') || Array.from(body).length > 30000) throw new Error('正文不能包含空字符，最多30000字符')
    if (active) { form.value.raw_text = body; form.value.content_format = /\.md$/i.test(file.name) ? 'markdown' : 'plain' }
  })
  input.value = ''
}
function save() {
  if (!ack.value) { error.value = '请确认资料使用授权'; return }
  const body = { ...form.value, ...(current.value ? { row_version: current.value.row_version } : {}) }
  const signature = JSON.stringify([current.value?.id, body])
  if (!retry || retry.signature !== signature) retry = { signature, key: crypto.randomUUID() }
  const key = retry.key
  void run(async () => {
    const saved = await answerApi.saveReference(body, key, current.value?.id)
    if (!active) return
    retry = null; editing.value = false; await details(saved.id); await load(); notice.value = '资料及可追溯片段已保存。'
  })
}
function reloadDraft() { if (current.value) void run(() => details(current.value!.id)) }
function remove() {
  if (!current.value || !confirm('移除后，使用该资料的答案将不可读取，运行中的生成结果也不能发布。确认移除？')) return
  void run(async () => {
    await answerApi.removeReference(current.value!)
    current.value = null; editing.value = false; history.value = []; chunks.value = []; historical.value = null
    await load(); notice.value = '资料已逻辑移除；并非物理擦除。'
  })
}
function next(delta: number) { page.value += delta; void run(load) }
function moreHistory() {
  if (!current.value) return
  void run(async () => { const p = await answerApi.versions(current.value!.id, historyPage.value+1)
    if (active) { history.value.push(...p.items); historyPage.value++; historyMore.value = p.has_more } })
}
function moreChunks() {
  if (!current.value) return
  void run(async () => { const p = await answerApi.chunks(current.value!.id, chunkPage.value+1)
    if (active) { chunks.value.push(...p.items); chunkPage.value++; chunkMore.value = p.has_more } })
}
</script>

<template>
  <section class="page reference-page">
    <header class="page-heading"><div><span class="eyebrow">TECHNICAL REFERENCES</span><h1>技术参考资料</h1>
      <p class="muted">面经证明问过什么，参考资料帮助核对如何回答。资料仅自己可见。</p></div>
      <button class="button primary" :disabled="busy" @click="edit(true)">添加参考资料</button></header>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <div class="reference-layout">
      <aside class="panel reference-list">
        <form @submit.prevent="page = 1; appliedSearch = search; run(load)"><label>搜索资料<input v-model="search" maxlength="120" placeholder="按标题搜索" /></label>
          <button class="button secondary" :disabled="busy">搜索</button></form>
        <p v-if="!items.length" class="muted">还没有资料。可添加获许可的文档节选或自编笔记。</p>
        <button v-for="item in items" :key="item.id" class="reference-item" :class="{ selected: current?.id === item.id }" :disabled="busy" @click="open(item.id)">
          <strong>{{ item.title }}</strong><small>版本 {{ item.version_no }}</small>
        </button>
        <div class="actions"><button class="button secondary" :disabled="busy || page === 1" @click="next(-1)">上一页</button>
          <span>{{ page }}</span><button class="button secondary" :disabled="busy || !more" @click="next(1)">下一页</button></div>
      </aside>
      <article class="panel reference-content">
        <form v-if="editing" class="reference-form" @submit.prevent="save">
          <fieldset :disabled="busy">
          <h2>{{ current ? '修订资料：保留原版本' : '录入参考资料' }}</h2>
          <label>标题<input v-model="form.title" required maxlength="160" /></label>
          <div class="file-import-panel">
            <strong>从文件导入资料</strong>
            <div class="actions"><button type="button" class="button primary" :disabled="busy" @click="chooseFile('word')">导入 Word 文档（.docx）</button>
              <button type="button" class="button secondary" :disabled="busy" @click="chooseFile('text')">导入 Markdown / TXT</button></div>
            <input ref="fileInput" type="file" :accept="importKind === 'word' ? '.docx' : '.md,.txt'" hidden aria-label="选择参考资料文件" @change="importFile" />
            <small class="muted">Word 最多5 MiB，导入后在下方编辑正文；旧版 .doc 请另存为 .docx。Markdown / TXT 需为UTF-8，最多120KB。</small>
          </div>
          <label>正文（最多30000字符）<textarea v-model="form.raw_text" required rows="16" /></label>
          <div class="two-columns">
            <label>正文格式<select v-model="form.content_format"><option value="markdown">Markdown 源文</option><option value="plain">纯文本（Word 导入后使用）</option></select><small class="muted">此处设置正文格式；Word 文件请使用上方“导入 Word 文档”。</small></label>
          </div>
          <label class="check"><input v-model="ack" type="checkbox" />我确认有权录入和使用这些资料</label>
          <label class="check"><input v-model="form.is_demo" type="checkbox" :disabled="!!current" />自编演示资料</label>
          <div class="actions"><button class="button primary" :disabled="busy || !ack">保存新版本</button>
            <button type="button" class="button secondary" :disabled="busy" @click="editing = false">取消</button>
            <button v-if="current" type="button" class="button secondary" :disabled="busy" @click="reloadDraft">保留草稿并读取最新状态</button></div>
          </fieldset>
        </form>
        <template v-else-if="current">
          <div class="actions"><h2>{{ current.title }}</h2><span class="tag">v{{ current.version_no }}</span>
            <button class="button secondary" :disabled="busy" @click="edit()">修改</button>
            <button class="button secondary" :disabled="busy" @click="remove">移除</button></div>
          <p class="muted">{{ current.metadata.technology }} {{ current.metadata.tech_version }} · {{ current.metadata.source_note }}</p>
          <p>授权说明：{{ current.metadata.license_note }}</p>
          <p v-if="current.metadata.source_url" class="muted">出处：{{ current.metadata.source_url }}</p>
          <ReferenceIndexStatus :key="current.id + ':' + current.version_id" :reference-id="current.id" />
          <pre class="source-text">{{ current.raw_text }}</pre>
          <details><summary>资料版本</summary>
            <button v-for="v in history" :key="v.id" class="button secondary" :disabled="busy" @click="run(async () => { const result = await answerApi.version(current!.id, v.version_no); if (active) historical = result })">v{{ v.version_no }}</button>
            <button v-if="historyMore" class="button secondary" :disabled="busy" @click="moreHistory">更多版本</button>
            <pre v-if="historical" class="source-text">{{ historical.raw_text }}</pre>
          </details>
          <details><summary>可追溯片段（{{ chunks.length }}{{ chunkMore ? '+' : '' }}）</summary>
            <section v-for="chunk in chunks" :key="chunk.id" class="chunk"><small>字符 {{ chunk.source_char_start }}–{{ chunk.source_char_end }}</small><pre class="source-text">{{ chunk.body }}</pre></section>
            <button v-if="chunkMore" class="button secondary" :disabled="busy" @click="moreChunks">更多片段</button>
          </details>
        </template>
        <div v-else class="empty-state"><h2>为答案准备依据</h2><p>选择左侧资料，或添加一份技术文档节选。</p><p class="muted">首版以安全的原文方式展示 Markdown，不执行 HTML 或加载远程图片。</p></div>
      </article>
    </div>
  </section>
</template>

<style scoped>
.file-import-panel{display:grid;gap:12px;border:1px solid #cde2d6;background:#f3faf6;padding:18px;border-radius:12px}.file-import-panel input[hidden]{display:none}
.reference-page { max-width: 1400px; margin: auto; }
.page-heading,.actions { display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
.page-heading { justify-content:space-between; margin-bottom:24px; }
.reference-layout { display:grid; grid-template-columns:290px minmax(0,1fr); gap:24px; }
.panel { padding:24px; border:1px solid var(--border, #e2e8f0); border-radius:16px; background:var(--surface,#fff); }
.reference-list form,.reference-form { display:grid; gap:16px; }
fieldset { border:0; padding:0; margin:0; min-width:0; display:grid; gap:16px; }
label { display:grid; gap:8px; font-size:14px; }
input,textarea,select { width:100%; padding:10px; border:1px solid #d8deea; border-radius:8px; background:transparent; color:inherit; }
.check { display:flex; align-items:center; }.check input { width:auto; }
.reference-item { display:grid; gap:6px; width:100%; text-align:left; padding:14px; margin:12px 0; border:1px solid #e2e8f0; border-radius:10px; background:transparent; }
.reference-item.selected { border-color:#5369e8; background:#f3f5ff; }
.reference-item small,.chunk small { color:#64748b; }
.source-text { white-space:pre-wrap; overflow-wrap:anywhere; font-family:inherit; line-height:1.8; background:#f7f9fc; border-radius:10px; padding:16px; }
details { margin-top:20px; }summary { cursor:pointer; font-weight:600; }.two-columns { display:grid; grid-template-columns:1fr 1fr; gap:16px; }
@media(max-width:800px) { .reference-layout,.two-columns { grid-template-columns:1fr; } }
</style>
