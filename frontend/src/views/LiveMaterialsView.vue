<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import AppDialog from '@/components/AppDialog.vue'
import AppIcon from '@/components/AppIcon.vue'
import ImageImportPanel from '@/components/ImageImportPanel.vue'
import LinkImportPanel from '@/components/LinkImportPanel.vue'
import { imageApi, imageUrl } from '@/services/imageApi'
import { ApiError, liveApi, type SourceDetail, type SourcePage, type VersionSummary } from '@/services/liveApi'

const route = useRoute()
const router = useRouter()
const page = ref(1)
const searchInput = ref('')
const search = ref('')
const result = ref<SourcePage>({ items: [], page: 1, page_size: 20, total: 0 })
const loading = ref(false)
const listError = ref('')
const error = ref('')
const notice = ref('')
const detail = ref<SourceDetail | null>(null)
const detailLoading = ref(false)
const editing = ref(false)
const deleting = ref(false)
const busy = ref(false)
const conflict = ref(false)
const versions = ref<VersionSummary[]>([])
const historyPage = ref(1)
const moreHistory = ref(false)
const oldVersion = ref<(VersionSummary & { raw_text: string }) | null>(null)
const previewImage = ref('')
const confirmDiscard = ref(false)
const form = reactive({ title: '', raw_text: '' })
const imageHistory = ref<InstanceType<typeof ImageImportPanel>>()
const imagePanel = ref<InstanceType<typeof ImageImportPanel>>()
const linkPanel = ref<InstanceType<typeof LinkImportPanel>>()
const linkHistory = ref<InstanceType<typeof LinkImportPanel>>()
const importKind = ref<'manual' | 'link'>('link')
const sourceImages = ref<{ asset_id: string; ordinal: number }[]>([])
const creating = computed(() => route.query.import === '1')
const selectedId = computed(() => typeof route.query.source === 'string' ? route.query.source : '')
const dialogOpen = computed(() => creating.value || !!selectedId.value)
const pages = computed(() => Math.max(1, Math.ceil(result.value.total / 20)))
const dirty = computed(() => editing.value && (form.title !== detail.value?.title || form.raw_text !== detail.value?.raw_text))
let listController: AbortController | null = null
let detailController: AbortController | null = null
let detailGeneration = 0
let attempt: { signature: string; key: string } | null = null
let active = true
let internalNavigation = false
let discardDecision: ((allowed: boolean) => void) | null = null

function message(e: unknown) {
  if (e instanceof ApiError) return e.message + (e.requestId ? `（请求 ${e.requestId.slice(0, 8)}）` : '')
  return '请求未完成，请检查连接；保存操作可原样重试，不会重复创建。'
}
function date(value: string) { return new Date(value).toLocaleString('zh-CN') }
async function loadList() {
  listController?.abort()
  const controller = new AbortController()
  listController = controller
  loading.value = true
  listError.value = ''
  try {
    const data = await liveApi.sources(page.value, search.value, controller.signal)
    if (!active || controller.signal.aborted) return
    result.value = data
    if (page.value > Math.max(1, Math.ceil(data.total / 20))) page.value = Math.max(1, Math.ceil(data.total / 20))
  } catch (e) {
    if (active && !controller.signal.aborted) listError.value = message(e)
  } finally { if (active && !controller.signal.aborted) loading.value = false }
}
function runSearch() {
  const changed = search.value !== searchInput.value.trim() || page.value !== 1
  search.value = searchInput.value.trim()
  page.value = 1
  if (!changed) void loadList()
}
watch([page, search], () => void loadList(), { immediate: true })

async function readSelection() {
  const generation = ++detailGeneration
  detailController?.abort()
  detailController = new AbortController()
  detail.value = null; editing.value = false; deleting.value = false
  sourceImages.value = []
  oldVersion.value = null; versions.value = []; historyPage.value = 1
  error.value = ''; conflict.value = false; attempt = null
  Object.assign(form, { title: '', raw_text: '' })
  if (creating.value || !selectedId.value) { detailLoading.value = false; return }
  detailLoading.value = true
  const id = selectedId.value
  try {
    const current = await liveApi.source(id, detailController.signal)
    if (!active || generation !== detailGeneration) return
    detail.value = current
    const images = await imageApi.sourceImages(id)
    if (!active || generation !== detailGeneration) return
    sourceImages.value = images
    const history = await liveApi.versions(id, 1)
    if (!active || generation !== detailGeneration) return
    versions.value = history.items; moreHistory.value = history.has_more
  } catch (e) { if (active && generation === detailGeneration) error.value = message(e) }
  finally { if (active && generation === detailGeneration) detailLoading.value = false }
}
watch(() => [route.query.source, route.query.import], () => void readSelection(), { immediate: true })
function edit() {
  if (!detail.value) return
  form.title = detail.value.title; form.raw_text = detail.value.raw_text
  editing.value = true; error.value = ''; conflict.value = false; oldVersion.value = null
}
function canLeave() {
  if (busy.value || imagePanel.value?.busy || imageHistory.value?.busy || linkPanel.value?.busy) return false
  if (!(dirty.value || imagePanel.value?.dirty || linkPanel.value?.dirty)) return true
  confirmDiscard.value = true
  return new Promise<boolean>(resolve => { discardDecision = resolve })
}
function decideDiscard(allowed: boolean) {
  confirmDiscard.value = false
  discardDecision?.(allowed)
  discardDecision = null
}
async function close() { await router.replace({ query: {} }) }
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate((to, from) => {
  if (to.query.source === from.query.source && to.query.import === from.query.import) return true
  return internalNavigation || canLeave()
})
async function navigateAfterSave(query: Record<string, string>) {
  internalNavigation = true
  try { await router.replace({ query }) }
  finally { internalNavigation = false }
}
function keyFor(signature: string) {
  if (attempt?.signature !== signature) attempt = { signature, key: crypto.randomUUID() }
  return attempt.key
}
async function save() {
  if (busy.value || !form.title.trim() || !form.raw_text.trim()) return
  busy.value = true; error.value = ''; conflict.value = false
  const generation = detailGeneration
  try {
    let saved: SourceDetail
    if (!detail.value) return
    const body = { title: form.title, raw_text: form.raw_text, row_version: detail.value.row_version }
    saved = await liveApi.update(detail.value.id, body, keyFor(JSON.stringify(['update', detail.value.id, body])))
    if (!active || generation !== detailGeneration) return
    attempt = null; editing.value = false
    form.title = ''; form.raw_text = ''
    notice.value = '已保存到个人资料库。'
    if (selectedId.value === saved.id) await readSelection()
    else await navigateAfterSave({ source: saved.id })
    await loadList()
  } catch (e) {
    if (active && generation === detailGeneration) {
      error.value = message(e)
      conflict.value = e instanceof ApiError && e.code === 'VERSION_CONFLICT'
    }
  } finally { if (active) busy.value = false }
}
async function textSaved(id?: string) {
  notice.value = '已保存到个人资料库。原文保存不会调用模型；现在可以查看资料或发起 AI 整理。'
  await loadList()
  if (id) await navigateAfterSave({ source: id })
}
async function imageAccepted(id: string) {
  notice.value = '面经已登记，识别与整理会在后台继续，可在导入进度中查看。'
  await navigateAfterSave({})
  await imageHistory.value?.refresh()
  await imageHistory.value?.open({ id } as import('@/services/imageApi').ImageImport)
}
async function linkAccepted() {
  notice.value = '链接已登记，可在链接导入进度中查看。'
  await navigateAfterSave({})
  await linkHistory.value?.refresh()
}
async function manualImport() {
  importKind.value = 'manual'
  await router.replace({ query: { import: '1' } })
}
watch(() => route.query.imageImport, async id => {
  if (typeof id === 'string') await imageHistory.value?.open({ id } as import('@/services/imageApi').ImageImport)
})
onMounted(() => {
  const id = route.query.imageImport
  if (typeof id === 'string') void imageHistory.value?.open({ id } as import('@/services/imageApi').ImageImport)
})
async function reloadLatest() {
  // Keep the user's unsaved text, but show the new original and update CAS version.
  if (!detail.value || busy.value) return
  busy.value = true
  try {
    detail.value = await liveApi.source(detail.value.id)
    attempt = null; conflict.value = false
    error.value = '已获取最新版本，草稿仍保留。请核对最新原文后再保存。'
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
async function remove() {
  if (!detail.value || busy.value) return
  busy.value = true; error.value = ''
  try {
    await liveApi.remove(detail.value.id, detail.value.row_version)
    if (!active) return
    editing.value = false; deleting.value = false
    await navigateAfterSave({})
    notice.value = '资料已移除，正文和历史版本不再通过应用提供访问。'
    await loadList()
  } catch (e) {
    if (active) {
      error.value = message(e)
      conflict.value = e instanceof ApiError && e.code === 'VERSION_CONFLICT'
    }
  } finally { if (active) busy.value = false }
}
async function historyPageTo(next: number) {
  if (!detail.value || busy.value) return
  busy.value = true
  const generation = detailGeneration
  try {
    const history = await liveApi.versions(detail.value.id, next)
    if (!active || generation !== detailGeneration) return
    versions.value = history.items; moreHistory.value = history.has_more; historyPage.value = next
  } catch (e) { if (active) error.value = message(e) }
  finally { if (active) busy.value = false }
}
async function showVersion(number: number) {
  if (!detail.value || busy.value) return
  const generation = detailGeneration
  busy.value = true
  try {
    const version = await liveApi.version(detail.value.id, number)
    if (active && generation === detailGeneration) oldVersion.value = version
  } catch (e) { if (active) error.value = message(e) }
  finally { if (active) busy.value = false }
}
onBeforeUnmount(() => { active = false; detailGeneration++; listController?.abort(); detailController?.abort() })
</script>

<template>
  <div class="page">
    <div class="page-title"><div><div class="eyebrow">PRIVATE SOURCE LIBRARY</div><h1>我的面经资料</h1><p>先保留真实原文，让每次修改都有迹可循。</p></div><div class="form-actions"><button class="button primary" @click="router.replace({ query: { import: '1' } })"><AppIcon name="Plus" />录入面经</button></div></div>
    <div class="live-notice"><AppIcon name="ShieldCheck" :size="17" /><span>仅自己可见 · 保存原文不会调用模型。详情中的“AI 整理”需要单独确认；修改原文会使旧版抽取及派生题目失效。</span></div>
    <p v-if="notice" class="success-text" role="status">{{ notice }}</p>
    <ImageImportPanel ref="imageHistory" :form-visible="false" @saved="() => { if (!loading) void loadList() }" />
    <LinkImportPanel ref="linkHistory" :form-visible="false" @saved="() => { if (!loading) void loadList() }" @manual="manualImport" />
    <form class="material-tools" @submit.prevent="runSearch"><label class="search-input"><AppIcon name="Search" :size="16" /><input v-model="searchInput" maxlength="120" aria-label="搜索标题" placeholder="搜索面经标题…" /></label><button class="button secondary" type="submit">搜索</button><span class="muted text-small">{{ result.total }} 份资料</span></form>
    <div v-if="listError" class="empty-state" role="alert"><p>{{ listError }}</p><button class="button primary" @click="loadList">重新加载</button></div>
    <div v-else class="table-wrap" :aria-busy="loading">
      <p v-if="loading" class="live-loading" role="status">正在读取资料…</p>
      <table v-else class="data-table"><thead><tr><th>标题 / 来源</th><th>保存时间</th><th>版本</th><th>状态</th><th>可见范围</th><th></th></tr></thead><tbody>
        <tr v-for="source in result.items" :key="source.id">
          <td><button class="document-title" @click="router.replace({ query: { source: source.id } })"><AppIcon name="FileText" :size="18" /><span>{{ source.title }}<small>{{ source.is_demo ? '演示材料' : source.source_type === 'permitted_web' ? '链接导入' : source.source_type === 'upload' ? '图片转录' : '手工录入' }}</small></span></button></td>
          <td>{{ date(source.created_at) }}</td><td>v{{ source.version_no }}</td><td><span class="tag green">已保存 · 待整理</span></td><td><span class="muted text-small">仅自己</span></td><td><button class="icon-button" :aria-label="`查看 ${source.title}`" @click="router.replace({ query: { source: source.id } })"><AppIcon name="ChevronRight" /></button></td>
        </tr>
      </tbody></table>
      <div v-if="!loading && !result.items.length" class="empty-state"><AppIcon name="FolderOpen" :size="32" /><h2>{{ search ? '没有匹配的资料' : '你的资料库还是空的' }}</h2><p>{{ search ? '尝试更换标题关键词。' : '粘贴一篇你有权使用的面经，从记录开始。' }}</p></div>
    </div>
    <div class="pagination"><span>共 {{ result.total }} 份 · 第 {{ page }} / {{ pages }} 页</span><div><button class="button secondary" :disabled="loading || page <= 1" @click="page--">上一页</button><button class="button secondary" :disabled="loading || page >= pages" @click="page++">下一页</button></div></div>

    <AppDialog :open="dialogOpen && !deleting" :title="creating ? '录入面经' : editing ? '编辑资料 · 保留历史版本' : '面经资料详情'" wide @close="close">
      <p v-if="detailLoading" role="status">正在读取资料和版本…</p>
      <template v-else>
        <template v-if="creating">
          <div class="form-actions import-tabs"><button class="button" :class="importKind === 'link' ? 'primary' : 'secondary'" @click="importKind = 'link'">链接导入</button><button class="button" :class="importKind === 'manual' ? 'primary' : 'secondary'" @click="importKind = 'manual'">粘贴文字 / 上传图片</button></div>
          <LinkImportPanel v-show="importKind === 'link'" ref="linkPanel" :history-visible="false" @accepted="linkAccepted" />
          <ImageImportPanel v-show="importKind === 'manual'" ref="imagePanel" :history-visible="false" @saved="textSaved" @accepted="imageAccepted" />
        </template>
        <form v-else-if="editing" @submit.prevent="save">
          <div class="form-grid"><label class="field full"><span>标题 *</span><input v-model="form.title" required maxlength="120" :disabled="busy" placeholder="例如：后端开发一面复盘" /></label><label class="field full"><span>面经原文 *</span><textarea v-model="form.raw_text" required maxlength="20000" rows="12" :disabled="busy" placeholder="粘贴问题、流程及原始上下文，不必先完成分类。" /><small class="muted">{{ form.raw_text.length }} / 20000</small></label></div>
          <details v-if="editing && detail" class="current-original"><summary>核对当前服务器原文（v{{ detail.version_no }}）</summary><h3>{{ detail.title }}</h3><pre>{{ detail.raw_text }}</pre></details>
          <p v-if="error" class="error-text" role="alert">{{ error }}</p>
          <button v-if="conflict" class="button secondary" type="button" :disabled="busy" @click="reloadLatest">保留草稿并读取最新版本</button>
          <div class="form-actions"><button class="button secondary" type="button" :disabled="busy" @click="close">取消</button><button class="button primary" type="submit" :disabled="busy || conflict">{{ busy ? '正在保存…' : '保存修改' }}</button></div>
        </form>
        <div v-else-if="detail" class="source-detail">
          <div class="tag-row"><span class="tag green">已保存 · 待整理</span><span class="tag">仅自己</span><span v-if="detail.is_demo" class="tag orange">演示材料</span></div>
          <h2>{{ detail.title }}</h2><p class="muted text-small">录入于 {{ date(detail.created_at) }} · 当前版本 v{{ detail.version_no }}</p>
          <p v-if="detail.canonical_url"><a :href="detail.canonical_url" target="_blank" rel="noopener noreferrer">打开来源原帖 ↗</a></p>
          <p class="source-original">{{ detail.raw_text }}</p>
          <p v-if="notice" class="success-text" role="status">{{ notice }}</p>
          <div v-if="sourceImages.length" class="source-images"><h3>来源图片</h3><img v-for="image in sourceImages" :key="image.asset_id" :src="imageUrl(image.asset_id)" :alt="`面经原图${image.ordinal + 1}`" @dblclick="previewImage = imageUrl(image.asset_id)" /></div>
          <div class="form-actions"><button class="button danger" :disabled="busy" @click="deleting = true">移除资料</button><button class="button secondary" :disabled="busy" @click="edit">编辑原文</button><button class="button primary" :disabled="busy" @click="router.push({ path: '/extractions', query: { source: detail.id } })">AI 整理</button></div>
          <section class="version-history"><h3>历史版本</h3><p class="muted text-small">正文修改产生新版本；旧版本只读，不自动覆盖当前内容。</p><button v-for="version in versions" :key="version.id" class="version-row" :disabled="busy" @click="showVersion(version.version_no)"><strong>v{{ version.version_no }}</strong><span>{{ version.title_snapshot }}</span><small>{{ date(version.created_at) }}</small></button>
            <div class="form-actions"><button class="button secondary" :disabled="busy || historyPage <= 1" @click="historyPageTo(historyPage - 1)">上一页版本</button><button class="button secondary" :disabled="busy || !moreHistory" @click="historyPageTo(historyPage + 1)">下一页版本</button></div>
            <div v-if="oldVersion" class="current-original"><h3>v{{ oldVersion.version_no }} · {{ oldVersion.title_snapshot }}</h3><pre>{{ oldVersion.raw_text }}</pre></div>
          </section>
          <p v-if="error" class="error-text" role="alert">{{ error }}</p>
        </div>
        <div v-else><p class="error-text" role="alert">{{ error || '资料无法读取' }}</p><button class="button secondary" @click="readSelection">重试</button></div>
      </template>
    </AppDialog>
    <AppDialog :open="deleting" title="移除这份面经？" @close="() => { if (!busy) deleting = false }">
      <p>移除后，这份资料及其历史正文将不能再通过应用读取。本轮为逻辑删除，不代表备份和存储中的内容已经物理擦除。</p>
      <p v-if="error" class="error-text" role="alert">{{ error }}</p>
      <div class="form-actions"><button class="button secondary" :disabled="busy" @click="deleting = false">取消</button><button class="button danger" :disabled="busy" @click="remove">{{ busy ? '正在移除…' : '确认移除' }}</button></div>
    </AppDialog>
    <AppDialog :open="!!previewImage" title="面经原图" wide @close="previewImage = ''"><img v-if="previewImage" class="image-preview" :src="previewImage" alt="面经原图预览" /></AppDialog>
    <AppDialog :open="confirmDiscard" title="放弃未保存的内容？" @close="decideDiscard(false)">
      <p>当前录入或编辑内容尚未保存，离开后这些内容将丢失。</p>
      <div class="form-actions"><button class="button secondary" @click="decideDiscard(false)">继续编辑</button><button class="button danger" @click="decideDiscard(true)">放弃并离开</button></div>
    </AppDialog>
  </div>
</template>
<style scoped>
.live-notice { padding: 14px 18px; display: flex; gap: 10px; align-items: center; background: #eaf4ef; color: #397567; border: 1px solid #dcece3; border-radius: 8px; margin-bottom: 22px; }
.success-text { color: var(--primary); padding: 10px 0; }
.live-loading { padding: 40px; text-align: center; color: var(--muted); }
.version-history { border-top: 1px solid var(--line); margin-top: 26px; padding-top: 16px; }
.version-row { display: flex; gap: 14px; width: 100%; text-align: left; align-items: center; padding: 12px 0; background: none; border: none; border-bottom: 1px solid var(--line); }
.version-row span { flex: 1; overflow: hidden; text-overflow: ellipsis; }
.version-row small { color: var(--muted); }
.current-original { background: var(--soft); padding: 16px; border-radius: 8px; margin-top: 16px; }
.current-original summary { cursor: pointer; color: var(--primary); }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.9; }
.source-original { overflow-wrap: anywhere; }
.source-images img { width:140px; height:180px; object-fit:contain; border:1px solid var(--line); margin:8px; border-radius:8px;cursor:zoom-in }.image-preview{display:block;max-width:100%;max-height:76vh;object-fit:contain;margin:auto}
@media(max-width:640px) { .page-title { flex-direction:column; gap:14px; }.page-title .form-actions { margin:0; }.version-row { flex-wrap: wrap; } .version-row small { width: 100%; } }
</style>
