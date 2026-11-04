<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { retrievalApi, type EmbeddingConfig, type PreviewRequest, type RetrievalPreview, type RetrievalStrategy } from '@/services/retrievalApi'
import { ApiError } from '@/services/liveApi'
import { useModelConfigUpdates } from '@/composables/useModelSettings'

const props = defineProps<{ questionId: string; questionVersion?: number; referenceIds: string[]; technology: string; techVersion: string; disabled?: boolean }>()
const emit = defineEmits<{ ready: [preview: RetrievalPreview | null] }>()
const configs = ref<EmbeddingConfig[]>([]), configId = ref(''), strategy = ref<RetrievalStrategy>('keyword')
const consent = ref(false), fallback = ref(false), busy = ref(false), error = ref('')
const preview = ref<RetrievalPreview | null>(null), pendingId = ref('')
const history = ref<RetrievalPreview[]>([])
const active = computed(() => !!pendingId.value && (!preview.value || ['queued', 'running'].includes(preview.value.status)))
const labels = { keyword: '关键词', vector: '纯向量', hybrid: '混合检索' }
let alive = true, epoch = 0, pollTimer: ReturnType<typeof setTimeout> | undefined, expiryTimer: ReturnType<typeof setTimeout> | undefined
let retry: { signature: string; key: string } | null = null
let configSequence = 0
async function refreshConfigs() {
  const sequence = ++configSequence
  const result = await retrievalApi.configs()
  if (!alive || sequence !== configSequence) return
  const previous = configs.value.find(c => c.id === configId.value)
  configs.value = result.filter(c => c.enabled)
  const current = configs.value.find(c => c.is_default)
  configId.value = current?.id ?? ''
  if (!current || current.row_version !== previous?.row_version) {
    retry = null
    if (strategy.value !== 'keyword') clear()
  }
}
useModelConfigUpdates('embedding', () => {
  void refreshConfigs().catch(e => { if (alive) error.value = e instanceof Error ? e.message : 'Embedding 配置刷新失败' })
})
function clear() {
  epoch++; preview.value = null; pendingId.value = ''; consent.value = false; emit('ready', null)
  clearTimeout(pollTimer); clearTimeout(expiryTimer)
}
watch(() => [props.questionId, props.questionVersion, ...props.referenceIds, props.technology, props.techVersion], clear)
watch(strategy, clear)
watch([configId, fallback], () => { if (strategy.value !== 'keyword') clear() })
function schedule(sequence: number) {
  clearTimeout(pollTimer)
  if (alive && sequence === epoch && active.value) pollTimer = setTimeout(() => { void refresh(sequence) }, document.hidden ? 12000 : 2500)
}
async function refresh(sequence = epoch) {
  if (!pendingId.value) return
  const id = pendingId.value
  try {
    const result = await retrievalApi.preview(id)
    if (!alive || sequence !== epoch || id !== pendingId.value) return
    preview.value = result; error.value = ''
    clearTimeout(expiryTimer)
    emit('ready', result.status === 'ready' ? result : null)
    if (result.status === 'ready') {
      const ttl = Date.parse(result.expires_at) - Date.now()
      if (ttl <= 0) { emit('ready', null); error.value = '预览已过期，请重新创建。' }
      else expiryTimer = setTimeout(() => {
        if (alive && sequence === epoch) { emit('ready', null); error.value = '预览已过期，请重新创建。' }
      }, ttl)
    }
  } catch (e) {
    if (alive && sequence === epoch) {
      error.value = e instanceof Error ? e.message : '预览查询失败，不会重新调用模型'
      if (e instanceof ApiError && [404, 410].includes(e.status)) {
        clear(); history.value = []
      }
    }
  } finally { schedule(sequence) }
}
async function submit() {
  if (busy.value || props.disabled || !props.referenceIds.length || active.value) return
  const config = configs.value.find(c => c.id === configId.value)
  if (strategy.value !== 'keyword' && !config) return
  const body: PreviewRequest = { reference_ids: [...props.referenceIds], technology: props.technology,
    tech_version: props.techVersion, strategy: strategy.value, allow_keyword_fallback: fallback.value,
    ...(strategy.value !== 'keyword' && config ? { embedding_config_id: config.id, config_version: config.row_version, consent: true } : {}) }
  const signature = JSON.stringify([props.questionId, body])
  if (!retry || retry.signature !== signature) retry = { signature, key: crypto.randomUUID() }
  const key = retry.key
  clearTimeout(expiryTimer); preview.value = null; emit('ready', null)
  const sequence = ++epoch
  busy.value = true; error.value = ''
  try {
    const result = await retrievalApi.createPreview(props.questionId, body, key)
    if (!alive || sequence !== epoch) return
    retry = null; pendingId.value = result.id; consent.value = false
    await refresh(sequence)
  } catch (e) { if (alive && sequence === epoch) error.value = e instanceof Error ? e.message : '创建失败' }
  finally { if (alive) busy.value = false }
}
async function loadHistory() {
  try { const result = await retrievalApi.previews(props.questionId); if (alive) history.value = result.items }
  catch (e) { if (alive) error.value = e instanceof Error ? e.message : '查询失败' }
}
function recover(id: string) {
  if (busy.value || props.disabled) return
  clear(); pendingId.value = id; void refresh()
}
onMounted(async () => {
  try {
    await refreshConfigs()
  } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '无法读取 Embedding 配置；可使用关键词检索' }
})
onBeforeUnmount(() => { alive = false; epoch++; clearTimeout(pollTimer); clearTimeout(expiryTimer) })
</script>
<template>
  <section class="retrieval-preview" aria-label="检索策略与预览">
    <fieldset :disabled="busy || disabled">
      <label>检索策略<select v-model="strategy"><option value="keyword">关键词 · 不调用 Embedding</option><option value="vector">纯向量</option><option value="hybrid">混合检索 · RRF 排序融合</option></select></label>
      <template v-if="strategy !== 'keyword'">
        <p class="default-model"><strong>默认 Embedding</strong><span>{{ configs.find(c => c.id === configId) ? `${configs.find(c => c.id === configId)!.name} · ${configs.find(c => c.id === configId)!.model}` : '尚未设置默认模型' }}</span></p>
        <p v-if="configs.find(c => c.id === configId)" class="muted">本次题干接收地址：{{ configs.find(c => c.id === configId)?.base_url }}/embeddings</p>
        <p v-else class="muted">请先在右上角模型设置中指定默认 Embedding。</p>
        <p class="muted">所选资料须先在参考资料页完成当前版本索引。本次仅向 Embedding 提供商发送题干；后续答案生成需另行确认。</p>
        <label v-if="strategy === 'hybrid'" class="check"><input v-model="fallback" type="checkbox" />索引未全部就绪时，允许整次降级为关键词检索（不发送题干）</label>
        <p class="muted">向量检索会发送题干，可能产生费用。</p>
      </template>
      <button class="button secondary" :disabled="active || !referenceIds.length || (strategy !== 'keyword' && !configId)" @click="submit">预览参考片段{{ strategy === 'keyword' ? '（不调用模型）' : '（可能计费）' }}</button>
    </fieldset>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p v-if="active" role="status">检索预览处理中；刷新页面不会自动重发请求。需要运行 retrieval_worker。</p>
    <template v-if="preview">
      <p>请求：{{ labels[preview.requested_strategy] }} → 实际：{{ labels[preview.effective_strategy] }}</p>
      <p v-if="preview.fallback_reason" class="muted">降级原因：所选资料的当前版本索引未全部就绪。</p>
      <p v-if="preview.status === 'ready'" class="muted">证据已固定，30分钟内可用于生成答案。相关排序不等于证据充分或答案正确。</p>
      <p v-if="preview.error_code" class="error-text">{{ preview.error_code }}；失败不会自动重试，外部调用可能已计费。</p>
    </template>
    <div class="actions"><button v-if="pendingId" class="button secondary" :disabled="busy || disabled" @click="refresh()">刷新预览状态</button>
      <button class="button secondary" :disabled="busy || disabled" @click="loadHistory">找回本题近期预览</button></div>
    <button v-for="item in history" :key="item.id" class="history button secondary" :disabled="busy || disabled" @click="recover(item.id)">{{ labels[item.requested_strategy] }} · {{ item.status }} · {{ item.id.slice(0, 8) }}</button>
  </section>
</template>
<style scoped>
.retrieval-preview { background:#f0f3fc; padding:16px; border-radius:10px; }
fieldset { border:0; padding:0; display:grid; gap:14px; }label { display:grid; gap:8px; }
.check,.actions { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }.actions { margin-top:14px; }
select { width:100%; border:1px solid #d8deea; border-radius:8px; padding:10px; }.default-model{display:flex;justify-content:space-between;gap:12px;padding:10px;background:#fff;border:1px solid #d8deea;border-radius:6px}.default-model span{color:var(--muted);text-align:right}.history { margin:10px 10px 0 0; }
</style>
