<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { retrievalApi, type EmbeddingConfig, type IndexJob, type IndexStatus } from '@/services/retrievalApi'
import { useModelConfigUpdates } from '@/composables/useModelSettings'
const props = defineProps<{ referenceId: string }>()
const configs = ref<EmbeddingConfig[]>([]), configId = ref(''), consent = ref(false)
const status = ref<IndexStatus | null>(null), job = ref<IndexJob | null>(null)
const busy = ref(false), error = ref('')
const active = computed(() => job.value && ['queued', 'running'].includes(job.value.status))
const ready = computed(() => status.value?.indexes.some(i => i.current_version && i.embedding_space_id === configs.value.find(c => c.id === configId.value)?.embedding_space_id))
let alive = true, timer: ReturnType<typeof setTimeout> | undefined
let retry: { signature: string; key: string } | null = null
let configSequence = 0
async function refreshConfigs() {
  const sequence = ++configSequence
  const result = await retrievalApi.configs()
  if (!alive || sequence !== configSequence) return
  const previous = configs.value.find(c => c.id === configId.value)
  configs.value = result.filter(c => c.enabled)
  const current = configs.value.find(c => c.id === configId.value)
  if (!current) configId.value = configs.value[0]?.id ?? ''
  if (!current || current.row_version !== previous?.row_version) { consent.value = false; retry = null }
}
useModelConfigUpdates('embedding', () => {
  void refreshConfigs().catch(e => { if (alive) error.value = e instanceof Error ? e.message : 'Embedding 配置刷新失败' })
})
function schedule() {
  clearTimeout(timer)
  if (alive && active.value) timer = setTimeout(() => { void run(refresh) }, document.hidden ? 12000 : 2500)
}
async function run(fn: () => Promise<void>) {
  if (busy.value) { schedule(); return }
  busy.value = true; error.value = ''
  try { await fn() } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '状态查询失败' }
  finally { if (alive) { busy.value = false; schedule() } }
}
async function refresh() {
  const result = await retrievalApi.indexStatus(props.referenceId)
  if (!alive) return
  status.value = result
  if (result.latest_job_id) {
    const value = await retrievalApi.indexJob(result.latest_job_id)
    if (alive) job.value = value
  }
}
function submit() {
  const config = configs.value.find(c => c.id === configId.value)
  if (!config || !status.value || !consent.value || active.value) return
  const body = { embedding_config_id: config.id, config_version: config.row_version, source_row_version: status.value.row_version, consent: true as const }
  const signature = JSON.stringify([props.referenceId, body])
  if (!retry || retry.signature !== signature) retry = { signature, key: crypto.randomUUID() }
  const key = retry.key
  void run(async () => {
    const result = await retrievalApi.createIndex(props.referenceId, body, key)
    if (!alive) return
    retry = null; consent.value = false
    job.value = { id: result.id, status: 'queued', row_version: 1, completed: 0, total: 0, error_code: null }
    await refresh()
  })
}
function cancel() {
  if (!job.value || !confirm('取消无法撤回已发送的片段或保证撤销计费，继续？')) return
  void run(async () => { await retrievalApi.cancelIndex(job.value!); await refresh() })
}
onMounted(() => { void run(async () => {
  await refreshConfigs()
  if (!alive) return
  await refresh()
}) })
onBeforeUnmount(() => { alive = false; clearTimeout(timer) })
</script>
<template>
  <section class="index-panel" aria-label="语义索引">
    <div class="heading"><h3>语义索引</h3><span class="tag">{{ ready ? '当前版本可检索' : '当前版本尚未就绪' }}</span></div>
    <p class="muted">建立索引会向 Embedding 服务发送本份资料的片段。修改资料后需为新版本重新建立；不会自动外发。</p>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p v-if="job" role="status">任务：{{ ({ queued:'排队中', running:'处理中', succeeded:'已完成', failed:'失败', cancelled:'已取消', invalidated:'输入已失效' })[job.status] }} · {{ job.completed }}/{{ job.total }} 片段 <span v-if="job.error_code">· {{ job.error_code }}</span></p>
    <p v-if="job?.error_code === 'EMBEDDING_OUTCOME_UNKNOWN'" class="error-text">调用结果未知，可能已计费。不会自动重试；主动重建仅复用已成功入库的片段。</p>
    <fieldset :disabled="busy || !!active">
      <label>Embedding 配置<select v-model="configId" @change="consent = false"><option disabled value="">请先到模型设置添加配置</option><option v-for="config in configs" :key="config.id" :value="config.id">{{ config.name }} · {{ config.model }}</option></select></label>
      <p v-if="configs.find(c => c.id === configId)" class="muted">本次资料接收地址：{{ configs.find(c => c.id === configId)?.base_url }}/embeddings</p>
      <label class="check"><input v-model="consent" type="checkbox" />同意向所选提供商发送本份资料，可能产生费用</label>
      <button class="button primary" :disabled="!consent || !configId || !status" @click="submit">确认建立索引</button>
    </fieldset>
    <div class="actions"><button class="button secondary" :disabled="busy" @click="run(refresh)">刷新索引状态</button><button v-if="active" class="button secondary" :disabled="busy" @click="cancel">取消索引任务</button></div>
  </section>
</template>
<style scoped>
.index-panel { background:#f6f8ff; border:1px solid #dce2f3; border-radius:12px; padding:20px; margin:20px 0; }
.heading,.actions,.check { display:flex; align-items:center; flex-wrap:wrap; gap:12px; }.actions { margin-top:12px; }
fieldset { border:0; padding:0; display:grid; gap:14px; }label { display:grid; gap:8px; }select { padding:10px; border:1px solid #d8deea; border-radius:8px; max-width:100%; }
</style>
