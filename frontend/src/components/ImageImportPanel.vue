<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { imageApi, imageErrorMessage, imageStatus, imageUrl, type ImageImport } from '@/services/imageApi'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
import { ApiError, liveApi, request, type SourceSummary } from '@/services/liveApi'
import AppDialog from '@/components/AppDialog.vue'
const props = withDefaults(defineProps<{ formVisible?: boolean; historyVisible?: boolean }>(), { formVisible: true, historyVisible: true })
const emit = defineEmits<{ saved: [id?: string]; accepted: [id: string] }>()
const showSettings = useModelSettings()
const form = reactive({ title: '', supplemental_text: '', mode: 'automatic', vision_config_id: '', chat_config_id: '',
  is_demo: false, authorization_ack: false, same_post_ack: false, consent: false })
const duplicates = ref<SourceSummary[]>([])
const allowDuplicate = ref(false)
const files = ref<{ file: File; url: string; key: string; asset: string }[]>([])
const vision = ref<ModelConfig[]>([])
const chat = ref<ModelConfig[]>([])
const jobs = ref<ImageImport[]>([])
const selected = ref<ImageImport | null>(null)
const previewImage = ref('')
const confirmAction = ref<{ job: ImageImport; kind: 'retry' | 'cancel' | 'remove' | 'publish' } | null>(null)
const page = ref(1)
const more = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const actionFeedback = ref<{ id: string; error: string; notice: string } | null>(null)
const loading = ref(false)
const dirty = computed(() => files.value.length > 0 || !!form.title || !!form.supplemental_text)
const hasTranscript = computed(() => selected.value?.items?.some(item => !!item.text_content?.trim()) ?? false)
defineExpose({ busy, dirty, refresh, open })
let alive = true
let polling = false
let timer: ReturnType<typeof setInterval>
let attempt: { signature: string; key: string } | null = null
let selectionGeneration = 0
let publishedSignature = ''
async function models() {
  const [v, c] = await Promise.all([extractionApi.visionModels(), extractionApi.models()])
  if (!alive) return
  vision.value = v.filter(m => m.enabled); chat.value = c.filter(m => m.enabled)
  form.vision_config_id = vision.value.find(m => m.is_default)?.id || ''
  form.chat_config_id = chat.value.find(m => m.is_default)?.id || ''
}
useModelConfigUpdates('vision', () => { if (!props.formVisible) return; form.consent = false; void models().catch(report) })
useModelConfigUpdates('chat', () => { if (!props.formVisible) return; form.consent = false; void models().catch(report) })
watch(() => [form.title, form.supplemental_text, form.mode, form.is_demo], () => { form.consent = false })
watch(() => form.supplemental_text, () => { duplicates.value = []; allowDuplicate.value = false })
const recognition = computed(() => vision.value.find(m => m.id === form.vision_config_id))
const modes = { multimodal: '多模态', openai_ocr: '通用 OCR', paddleocr: '通用文字识别 /ocr', mistral_ocr: '文档识别 /ocr' }
function report(e: unknown) { if (alive) error.value = e instanceof Error ? e.message : '请求未完成，可原样重试' }
function add(values: File[]) {
  if (busy.value) return
  const images = values.filter(f => ['image/png', 'image/jpeg', 'image/webp'].includes(f.type))
  if (images.length !== values.length) { error.value = '只支持 PNG、JPEG、WebP 图片。'; return }
  if (files.value.length + images.length > 10 || images.some(f => f.size > 10 * 1024**2)
    || files.value.reduce((n, f) => n + f.file.size, 0) + images.reduce((n, f) => n + f.size, 0) > 50 * 1024**2) {
    error.value = '最多10张，每张10 MiB，总计50 MiB。'; return
  }
  error.value = ''
  for (const file of images) files.value.push({ file, url: URL.createObjectURL(file), key: crypto.randomUUID(), asset: '' })
  form.consent = false
}
function choose(e: Event) { const input = e.target as HTMLInputElement; add(Array.from(input.files || [])); input.value = '' }
function paste(e: ClipboardEvent) {
  const images = Array.from(e.clipboardData?.items || []).filter(i => i.kind === 'file' && i.type.startsWith('image/'))
    .map(i => i.getAsFile()).filter((f): f is File => !!f)
  if (images.length) { e.preventDefault(); add(images) }
}
function drop(e: DragEvent) { add(Array.from(e.dataTransfer?.files || [])) }
function move(index: number, direction: number) {
  const items = [...files.value]; const target = index + direction
  if (target < 0 || target >= items.length) return
  const item = items.splice(index, 1)[0]!
  items.splice(target, 0, item); files.value = items; form.consent = false
}
async function remove(index: number) {
  if (busy.value) return
  const f = files.value[index]!
  busy.value = true
  try {
    if (f.asset) await imageApi.removeAsset(f.asset)
    URL.revokeObjectURL(f.url); files.value.splice(index, 1); form.consent = false
  } catch (e) { report(e) } finally { if (alive) busy.value = false }
}
async function refresh() {
  if (!alive || polling) return
  polling = true
  try {
    const result = await imageApi.list(page.value)
    if (!alive) return
    jobs.value = result.items; more.value = result.has_more
    const id = selected.value?.id; const generation = selectionGeneration
    if (id) {
      try {
        const detail = await imageApi.detail(id)
        if (alive && generation === selectionGeneration) selected.value = detail
      } catch (e) {
        if (alive && generation === selectionGeneration && e instanceof ApiError && [401, 404, 410].includes(e.status)) {
          selected.value = null; selectionGeneration++
        }
        throw e
      }
    }
    const published = jobs.value.filter(j => j.document_id).map(j => j.document_id).join(',')
    if (published && published !== publishedSignature) { publishedSignature = published; emit('saved') }
  } catch (e) { report(e) } finally { polling = false }
}
async function open(j: ImageImport) {
  const generation = ++selectionGeneration
  loading.value = true
  try { const value = await imageApi.detail(j.id); if (alive && generation === selectionGeneration) selected.value = value }
  catch (e) { report(e) } finally { if (alive && generation === selectionGeneration) loading.value = false }
}
async function submit() {
  if (busy.value || !form.title.trim() || !form.authorization_ack) return
  if (!files.value.length) { await saveText(); return }
  if (!form.same_post_ack) return
  if (form.supplemental_text.length > 5000) { error.value = '附带图片时，补充原文最多5000字。请精简文字或分开录入。'; return }
  const visionConfig = vision.value.find(m => m.id === form.vision_config_id)
  const chatConfig = chat.value.find(m => m.id === form.chat_config_id)
  if (!visionConfig || !chatConfig) { error.value = '请先在模型设置中配置默认图片识别模型和默认聊天模型'; return }
  busy.value = true; error.value = ''
  try {
    for (const f of files.value) {
      if (!f.asset) f.asset = (await imageApi.upload(f.file, f.key)).id
      if (!alive) return
    }
    const body = { ...form, consent: true as const, asset_ids: files.value.map(f => f.asset),
      vision_config_version: visionConfig.row_version, chat_config_version: chatConfig.row_version }
    const signature = JSON.stringify(body)
    if (!attempt || attempt.signature !== signature) attempt = { signature, key: crypto.randomUUID() }
    const result = await imageApi.create(body, attempt.key)
    if (!alive) return
    for (const f of files.value) URL.revokeObjectURL(f.url)
    files.value = []; attempt = null
    form.title = ''; form.supplemental_text = ''; form.consent = false; form.authorization_ack = false; form.same_post_ack = false
    notice.value = '导入已登记，关闭页面也会继续。图片识别完成后将自动进入文本整理。'
    if (props.historyVisible) { await refresh(); await open({ id: result.id } as ImageImport) }
    emit('accepted', result.id)
  } catch (e) { report(e) } finally { if (alive) busy.value = false }
}
async function saveText() {
  if (!form.supplemental_text.trim()) { error.value = '请填写面经原文，或添加至少一张图片。'; return }
  busy.value = true; error.value = ''
  try {
    const body = { title: form.title, raw_text: form.supplemental_text, is_demo: form.is_demo, authorization_ack: true as const,
      ...(allowDuplicate.value ? { allow_duplicate: true } : {}) }
    const signature = JSON.stringify(['text', body])
    if (!allowDuplicate.value && attempt?.signature !== signature) {
      duplicates.value = (await liveApi.duplicates(body)).items
      if (!alive) return
      if (duplicates.value.length) { error.value = '已有相同正文，请查看已有资料，或确认保留副本。'; return }
    }
    if (!attempt || attempt.signature !== signature) attempt = { signature, key: crypto.randomUUID() }
    const saved = await liveApi.create(body, attempt.key)
    if (!alive) return
    attempt = null; form.title = ''; form.supplemental_text = ''; form.authorization_ack = false
    notice.value = '已保存到个人资料库，未调用模型。'
    emit('saved', saved.id)
  } catch (e) { report(e) } finally { if (alive) busy.value = false }
}
async function action(j: ImageImport, kind: 'retry' | 'cancel' | 'remove' | 'publish') {
  if (busy.value) return
  confirmAction.value = { job: j, kind }
}
async function performAction() {
  if (!confirmAction.value) return
  const { job: j, kind } = confirmAction.value
  confirmAction.value = null
  busy.value = true
  actionFeedback.value = { id: j.id, error: '', notice: '' }
  try {
    if (kind === 'retry') await imageApi.retry(j)
    else if (kind === 'publish') await request(`/image-imports/${j.id}/publish`, { method: 'POST', body: { row_version: j.row_version } })
    else await imageApi.cancel(j, kind === 'remove')
    if (!alive) return
    if (kind === 'retry') actionFeedback.value = { id: j.id, error: '',
      notice: '重试请求已受理，正在等待抽取 Worker。领取后尝试次数才会增加；当前显示的旧结果不代表本次重试失败。' }
    if (kind === 'remove') { selected.value = null; selectionGeneration++ }
    await refresh()
  } catch (e) {
    if (alive) actionFeedback.value = { id: j.id, notice: '', error:
      e instanceof ApiError ? `${e.message}（${e.code}）` : e instanceof Error ? e.message : '操作结果尚未确认，请刷新任务状态，避免重复提交。' }
  } finally { if (alive) busy.value = false }
}
function beforeUnload(e: BeforeUnloadEvent) { if (dirty.value || busy.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => {
  if (props.formVisible) void models().catch(report)
  if (props.historyVisible) { void refresh(); timer = setInterval(() => { if (!busy.value && !document.hidden) void refresh() }, 5000) }
  window.addEventListener('beforeunload', beforeUnload)
})
onBeforeUnmount(() => {
  alive = false; clearInterval(timer); window.removeEventListener('beforeunload', beforeUnload)
  for (const f of files.value) URL.revokeObjectURL(f.url)
})
</script>
<template>
  <section v-show="formVisible || jobs.length || error" class="image-section" :class="{ composer: formVisible && !historyVisible }">
    <div v-if="formVisible" class="import-intro"><span class="eyebrow">CAPTURE YOUR EXPERIENCE</span><h2>文字、截图，随手记录</h2><p>粘贴原文，或添加截图，也可以同时提供。我们会保留你的原始材料。</p></div>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <form v-if="formVisible" @submit.prevent="submit" @paste="paste">
      <fieldset :disabled="busy">
        <label class="field"><span>面经标题 *</span><input v-model="form.title" required maxlength="120" placeholder="例如：后端开发一面复盘" /></label>
        <label class="field"><span>面经原文 <small>可选，有图片时可留空</small></span><textarea v-model="form.supplemental_text" maxlength="20000" rows="7" placeholder="粘贴问题、流程和原始上下文，不必先做分类。也可以只添加下方的面经截图。" /><small :class="{ 'error-text': files.length && form.supplemental_text.length > 5000 }">{{ form.supplemental_text.length }} / {{ files.length ? 5000 : 20000 }}{{ files.length ? ' · 作为图片的补充原文' : '' }}</small></label>
        <div class="attachment-heading"><strong>附件图片 <span class="optional">可选</span></strong><small>{{ files.length ? `${files.length} / 10 张` : '没有图片也能录入' }}</small></div>
        <div class="drop-zone" tabindex="0" @dragover.prevent @drop.prevent="drop">
          <strong>拖入面经截图，或按 Ctrl+V 粘贴</strong>
          <p>PNG / JPEG / WebP · 最多10张 · 单张10 MiB · 总计50 MiB</p>
          <label class="button secondary">选择图片<input type="file" accept="image/png,image/jpeg,image/webp" multiple class="file-input" @change="choose" /></label>
        </div>
        <div v-if="files.length" class="image-grid">
          <article v-for="(f, i) in files" :key="f.key" class="image-card"><img :src="f.url" :alt="`第${i + 1}张待导入面经`" @dblclick="previewImage = f.url" />
            <div class="image-actions"><button type="button" :disabled="i === 0" :aria-label="`第${i + 1}张前移`" @click="move(i, -1)">前移</button><button type="button" :disabled="i === files.length - 1" :aria-label="`第${i + 1}张后移`" @click="move(i, 1)">后移</button><button type="button" :aria-label="`移除第${i + 1}张图片`" @click="remove(i)">移除</button></div>
          </article>
        </div>
        <div v-if="files.length" class="recognition-options"><div class="attachment-heading"><strong>识别与整理</strong><span class="tag green">{{ modes[recognition?.recognition_mode || 'multimodal'] }}</span></div><div class="form-grid">
          <p class="default-model"><strong>图片识别</strong><span>{{ recognition ? `${recognition.name} · ${modes[recognition.recognition_mode || 'multimodal']} · ${recognition.model}` : '尚未设置默认图片识别模型' }}</span></p>
          <p class="default-model"><strong>文本整理</strong><span>{{ chat.find(m => m.id === form.chat_config_id) ? `${chat.find(m => m.id === form.chat_config_id)!.name} · ${chat.find(m => m.id === form.chat_config_id)!.model}` : '尚未设置默认聊天模型' }}</span></p>
        </div>
        <button type="button" class="button secondary" @click="showSettings">打开模型设置</button>
        <label class="field"><span>入库方式</span><select v-model="form.mode"><option value="automatic">自动整理并入库，遇到不确定内容转人工核对</option><option value="review">整理完成后由我确认入库</option></select></label>
        </div>
        <label class="check-label"><input v-model="form.is_demo" type="checkbox" />演示或自编材料</label>
        <label v-if="files.length" class="check-label"><input v-model="form.same_post_ack" type="checkbox" required />这些图片属于同一篇面经，顺序正确；不同帖子请分开导入。</label>
        <label class="check-label"><input v-model="form.authorization_ack" type="checkbox" required />我有权使用这些内容，同意将原文与附件保存到个人资料库。</label>
      <p v-if="files.length" class="muted">图片与转录将发送至各自默认模型配置；每张图片一次识别、整份面经一次抽取，可能计费。</p>
        <p v-if="files.length" class="muted">开始识别会向已配置模型发送图片和补充文字，可能产生费用；自动结果请核对。</p>
        <div v-if="duplicates.length && !files.length" class="duplicate-notice"><strong>发现相同正文</strong><RouterLink v-for="item in duplicates" :key="item.id" :to="{ path: '/extractions', query: { source: item.id } }">{{ item.title }} · 打开并继续整理 →</RouterLink><label class="check-label"><input v-model="allowDuplicate" type="checkbox" />确认仍要保留一份副本；这不代表独立面试样本。</label></div>
        <p v-if="!files.length" class="local-hint">仅保存原文，不会调用模型；保存后可按需 AI 整理。</p>
        <div class="form-actions"><button class="button primary" :disabled="busy || !form.authorization_ack || (!files.length && !form.supplemental_text.trim()) || (files.length > 0 && (!form.same_post_ack || form.supplemental_text.length > 5000))">{{ busy ? '正在保存…' : files.length ? '开始识别与整理' : '保存到个人资料库' }}</button></div>
      </fieldset>
    </form>
    <div v-if="historyVisible" class="import-history"><h2>图片导入进度</h2><button class="button secondary" :disabled="busy" @click="refresh">刷新</button>
      <p v-if="!jobs.length" class="muted">尚无图片导入任务。</p>
      <button v-for="j in jobs" :key="j.id" class="import-row" @click="open(j)"><strong>{{ j.title }}</strong><span>{{ imageStatus(j) }}</span></button>
      <div class="form-actions"><button class="button secondary" :disabled="page === 1 || busy" @click="page--; refresh()">上一页</button><span>第{{ page }}页</span><button class="button secondary" :disabled="!more || busy" @click="page++; refresh()">下一页</button></div>
    </div>
    <p v-if="loading" role="status">正在读取识别内容…</p>
    <article v-if="historyVisible && selected" class="recognition-detail"><h3>{{ selected.title }}</h3><span class="tag">{{ imageStatus(selected) }}</span>
      <p v-if="actionFeedback?.id === selected.id && actionFeedback.error" class="error-text" role="alert">{{ actionFeedback.error }}</p>
      <p v-if="actionFeedback?.id === selected.id && actionFeedback.notice && ['queued', 'recognizing'].includes(selected.status)" role="status">{{ actionFeedback.notice }}</p>
      <p v-if="selected.error_code" class="error-text" role="alert">{{ imageErrorMessage(selected.error_code) }} <small>（{{ selected.error_code }}）</small></p>
      <p v-if="selected.error_code" class="muted">{{ hasTranscript ? '已保存的可用转录保留在下方，失败图片不会覆盖成功图片。' : '当前没有通过校验的可用转录，原图仍可在下方查看。' }}</p>
      <p v-if="selected.status === 'failed' && !selected.document_id" class="muted">重启服务或刷新页面不会重新识别此失败记录。主动重试需模型配置版本保持不变；修改过配置后，请重新导入并确认外发。</p>
      <button v-if="selected.error_code?.startsWith('RECOGNITION_INVALID')" type="button" class="button secondary" @click="showSettings">检查图片识别配置</button>
      <p v-for="(w, i) in selected.warnings" :key="i" class="warning">{{ w }}</p>
      <div class="form-actions">
        <RouterLink v-if="selected.document_id" class="button secondary" :to="{ path: '/materials', query: { source: selected.document_id } }">查看 / 修正转录</RouterLink>
        <RouterLink v-if="selected.extraction_job_id" class="button primary" :to="{ path: '/extractions', query: { job: selected.extraction_job_id } }">查看整理与审核</RouterLink>
        <RouterLink v-if="selected.duplicate_document_id" class="button primary" :to="{ path: '/extractions', query: { source: selected.duplicate_document_id } }">继续整理已有面经</RouterLink>
        <button v-if="selected.status === 'failed' && !selected.document_id" class="button secondary" :disabled="busy" @click="action(selected, 'retry')">重试失败图片（可能计费）</button>
        <button v-if="selected.error_code === 'AUTO_PUBLICATION_FAILED'" class="button secondary" :disabled="busy" @click="action(selected, 'publish')">重新尝试入库</button>
        <button v-if="!selected.document_id" class="button danger" :disabled="busy" @click="action(selected, 'remove')">移除任务及图片</button>
        <button v-if="selected.status !== 'cancelled' && selected.extraction_status !== 'approved'" class="button secondary" :disabled="busy" @click="action(selected, 'cancel')">取消处理</button>
      </div>
      <div v-for="item in selected.items" :key="item.id" class="transcript">
        <img :src="imageUrl(item.asset_id)" :alt="`原图${item.ordinal + 1}`" @dblclick="previewImage = imageUrl(item.asset_id)" />
        <div><h4>图片{{ item.ordinal + 1 }} · {{ item.status }} · 尝试{{ item.attempt }}</h4><p v-if="item.error_code" class="error-text">{{ imageErrorMessage(item.error_code) }} <small>（{{ item.error_code }}）</small></p><p v-for="(w, i) in item.warnings || []" :key="i" class="warning">{{ w }}</p><pre>{{ item.text_content || '尚无可用转录' }}</pre></div>
      </div>
    </article>
    <AppDialog :open="!!previewImage" title="面经原图" wide @close="previewImage = ''"><img v-if="previewImage" class="image-preview" :src="previewImage" alt="面经原图预览" /></AppDialog>
    <AppDialog :open="!!confirmAction" title="确认操作" @close="confirmAction = null">
      <p>{{ confirmAction ? ({ retry: '重试可能再次计费；上一请求结果未知时也可能已经计费。', cancel: '取消后会拒绝迟到结果，但已发送的请求仍可能计费。', remove: '移除此导入任务及其本地图片。', publish: '使用已保存的整理结果重新尝试入库，不会再次调用模型。' }[confirmAction.kind]) : '' }}</p>
      <div class="form-actions"><button class="button secondary" @click="confirmAction = null">返回</button><button class="button primary" :disabled="busy" @click="performAction">确认</button></div>
    </AppDialog>
  </section>
</template>
<style scoped>
.image-section.composer{border:0;padding:0;margin:0}.import-intro{margin-bottom:24px}.import-intro h2{font-size:23px;margin:10px 0}.import-intro p,.local-hint{color:var(--muted);font-size:13px;line-height:1.8}.attachment-heading{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:22px 0 12px}.attachment-heading small,.optional{font-size:12px;color:var(--muted);font-weight:400}.optional{margin-left:8px}.recognition-options{margin:24px 0;padding:0 18px 18px;background:#f4f8f5;border:1px solid #dfe9e3;border-radius:8px}.default-model{display:flex;gap:12px;justify-content:space-between;border-bottom:1px solid #dfe9e3;padding:10px 0;font-size:13px}.default-model span{color:var(--muted);text-align:right;overflow-wrap:anywhere}.duplicate-notice{padding:16px;background:var(--soft);border-radius:8px}.duplicate-notice a{display:block;margin:12px 0}.image-section{border:1px solid var(--line);border-radius:8px;background:var(--surface,white);padding:24px;margin-bottom:28px}fieldset{border:0;padding:0;min-width:0}.drop-zone{border:2px dashed #b7cdc5;background:var(--soft);border-radius:8px;text-align:center;padding:28px}.drop-zone:focus-visible{outline:2px solid var(--primary)}.drop-zone p{font-size:12px;color:var(--muted)}.file-input{position:absolute;width:1px;height:1px;opacity:0}.image-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin:16px 0}.image-card{border:1px solid var(--line);border-radius:8px;padding:8px;min-width:0}.image-card img{width:100%;height:140px;object-fit:contain;cursor:zoom-in}.image-preview{display:block;max-width:100%;max-height:75vh;margin:auto;object-fit:contain}.image-card small{display:block;overflow-wrap:anywhere}.image-actions{display:flex;gap:6px;margin-top:8px}.image-actions button{border:1px solid var(--line);border-radius:4px;background:white;padding:5px}.field{margin:16px 0}.import-history{border-top:1px solid var(--line);margin-top:24px;padding-top:20px}.import-row{display:flex;justify-content:space-between;gap:16px;width:100%;padding:14px 0;border:0;border-bottom:1px solid var(--line);background:none;text-align:left}.import-row span{font-size:12px;color:var(--muted)}.recognition-detail{background:var(--soft);padding:20px;border-radius:8px;margin-top:20px}.transcript{display:grid;grid-template-columns:160px minmax(0,1fr);gap:20px;margin-top:20px}.transcript img{width:100%;max-height:250px;object-fit:contain;cursor:zoom-in}.transcript pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.8}.warning{color:#925d15}@media(max-width:640px){.image-section{padding:16px}.transcript{grid-template-columns:1fr}.transcript img{max-height:180px}.import-row{flex-direction:column;gap:5px}}
</style>
