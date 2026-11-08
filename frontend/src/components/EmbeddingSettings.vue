<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import AppDialog from '@/components/AppDialog.vue'
import { retrievalApi, type EmbeddingConfig } from '@/services/retrievalApi'
import { syncDefaultDraft } from '@/composables/syncDefaultDraft'
const props = defineProps<{ embedded?: boolean }>()
const emit = defineEmits<{ changed: [] }>()

const configs = ref<EmbeddingConfig[]>([]), editing = ref<EmbeddingConfig | null>(null)
const removeTarget = ref<EmbeddingConfig | null>(null), leaveDialog = ref(false)
const busy = ref(false), error = ref(''), notice = ref('')
const form = reactive({ name: '', base_url: 'https://api.siliconflow.cn/v1',
  model: 'Qwen/Qwen3-Embedding-0.6B', dimensions: 1024, request_dimensions: true,
  api_key: '', enabled: true, is_default: false })
const snapshot = ref(JSON.stringify(form))
const dirty = computed(() => JSON.stringify(form) !== snapshot.value)
defineExpose({ busy, dirty })
let alive = true
let resolveLeave: ((value: boolean) => void) | null = null
onBeforeUnmount(() => { alive = false; form.api_key = ''; configs.value = [] })
if (!props.embedded) onBeforeRouteLeave(async to => to.path === '/login' || (!busy.value && (!dirty.value || await askLeave())))
function askLeave() {
  leaveDialog.value = true
  return new Promise<boolean>(resolve => { resolveLeave = resolve })
}
function settleLeave(value: boolean) {
  leaveDialog.value = false
  resolveLeave?.(value); resolveLeave = null
}
async function load() {
  const result = await retrievalApi.configs()
  if (!alive) return
  configs.value = result
  syncDefaultDraft(editing, form, snapshot, result)
  if (!editing.value && !dirty.value) {
    form.is_default = !result.some(c => c.is_default)
    snapshot.value = JSON.stringify(form)
  }
}
function makeDefault(config: EmbeddingConfig) {
  void run(async () => {
    await retrievalApi.setDefault(config)
    if (!alive) return
    emit('changed'); notice.value = `已将“${config.name}”设为默认 Embedding 模型。`
    await load()
  })
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await fn() } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '操作失败' }
  finally { if (alive) busy.value = false }
}
function reset() { editing.value = null; Object.assign(form, { name: '', base_url: 'https://api.siliconflow.cn/v1',
  model: 'Qwen/Qwen3-Embedding-0.6B', dimensions: 1024, request_dimensions: true,
  api_key: '', enabled: true, is_default: !configs.value.some(c => c.is_default) }); snapshot.value = JSON.stringify(form) }
function edit(config: EmbeddingConfig) {
  editing.value = config
  Object.assign(form, { name: config.name, base_url: config.base_url, model: config.model,
    dimensions: config.dimensions, request_dimensions: config.request_dimensions,
    api_key: '', enabled: config.enabled, is_default: config.is_default })
  snapshot.value = JSON.stringify(form)
}
function save() {
  void run(async () => {
    const body = { name: form.name, provider: editing.value?.provider ?? 'openai_compatible',
      base_url: form.base_url, model: form.model,
      dimensions: Number(form.dimensions), request_dimensions: form.request_dimensions,
      is_default: form.is_default,
      ...(form.api_key ? { api_key: form.api_key } : {}),
      ...(editing.value ? { row_version: editing.value.row_version, enabled: form.enabled } : {}) }
    try { await retrievalApi.saveConfig(body, editing.value?.id) } finally { form.api_key = '' }
    if (!alive) return
    emit('changed')
    reset(); await load(); notice.value = 'Embedding 配置已保存，未调用外部服务。'
  })
}
function remove(config: EmbeddingConfig) {
  removeTarget.value = config
}
function confirmRemove() {
  const config = removeTarget.value
  if (!config) return
  removeTarget.value = null
  void run(async () => {
    await retrievalApi.removeConfig(config)
    if (!alive) return
    emit('changed')
    if (editing.value?.id === config.id) reset()
    await load()
  })
}
onMounted(() => { void run(load) })
</script>

<template>
  <section :class="['embedding-settings', { embedded }]" aria-label="Embedding 配置">
    <header><span class="eyebrow">RETRIEVAL CONNECTION</span><h2>Embedding · 语义检索</h2>
      <p class="muted">与聊天模型独立。填写 OpenAI 兼容的 API 基础 URL（系统追加 /embeddings）、模型名及实际输出维度。保存不会发送资料；建立索引与查询向量化分别征求同意，资料将发往所选 URL。</p>
      <p class="muted">同名模型的维度、地址或维度参数方式更换后，请新建配置并重新索引；旧向量不会混入新空间。</p></header>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div class="embedding-grid">
      <form @submit.prevent="save"><fieldset :disabled="busy">
        <h3>{{ editing ? '编辑 Embedding 配置' : '添加 Embedding 配置' }}</h3>
        <label>配置名称<input v-model="form.name" required maxlength="80" placeholder="我的语义检索" /></label>
        <label>API 基础 URL（公网 HTTPS）<input v-model="form.base_url" type="url" required maxlength="512" :readonly="!!editing" placeholder="https://api.example.com/v1" /></label>
        <label>模型名称<input v-model="form.model" required maxlength="200" :readonly="!!editing" placeholder="模型 ID" /></label>
        <label>输出维度（1–2000）<input v-model.number="form.dimensions" type="number" required min="1" max="2000" :readonly="!!editing" /></label>
        <label class="check"><input v-model="form.request_dimensions" type="checkbox" :disabled="!!editing" />请求包含 dimensions 参数（有些服务不支持）</label>
        <label>API Key {{ editing ? '（留空保留）' : '' }}<input v-model="form.api_key" type="password" autocomplete="new-password" :required="!editing" minlength="8" maxlength="512" /></label>
        <label v-if="editing" class="check"><input v-model="form.enabled" type="checkbox" />启用</label>
        <label class="check"><input v-model="form.is_default" type="checkbox" :disabled="!form.enabled" />设为默认 Embedding 模型</label>
        <div class="actions"><button class="button primary">保存 Embedding 配置</button><button v-if="editing" class="button secondary" type="button" @click="reset">取消</button></div>
      </fieldset></form>
      <div>
        <article v-for="config in configs" :key="config.id"><h3>{{ config.name }} <span v-if="config.is_default" class="tag green">默认</span><span v-if="!config.enabled" class="tag">停用</span></h3>
          <p class="muted">{{ config.model }} · {{ config.dimensions }} 维 · {{ config.base_url }} · {{ config.key_hint }}</p>
          <div class="actions"><button class="button secondary" :disabled="busy || !config.enabled || config.is_default" @click="makeDefault(config)">{{ config.is_default ? '当前默认' : '设为默认' }}</button><button class="button secondary" :disabled="busy" @click="edit(config)">编辑</button><button class="button danger" :disabled="busy" @click="remove(config)">删除</button></div>
        </article>
        <p v-if="!configs.length" class="muted">尚未配置；仍可使用无需 Embedding 服务的关键词检索。</p>
        <button class="button secondary" :disabled="busy" @click="run(load)">刷新 Embedding 配置</button>
      </div>
    </div>
  </section>
  <AppDialog :open="!!removeTarget" title="删除 Embedding 配置？" @close="removeTarget = null">
    <p>保存的密钥会被清除，绑定此配置的未完成任务将失效；已建立的索引不会自动删除。</p>
    <div class="actions"><button class="button secondary" @click="removeTarget = null">取消</button><button class="button danger" :disabled="busy" @click="confirmRemove">删除配置</button></div>
  </AppDialog>
  <AppDialog :open="leaveDialog" title="尚有未保存的设置" @close="settleLeave(false)">
    <p>离开会丢弃 Embedding 配置草稿及尚未保存的密钥。</p>
    <div class="actions"><button class="button secondary" @click="settleLeave(false)">留在此页</button><button class="button danger" @click="settleLeave(true)">丢弃并离开</button></div>
  </AppDialog>
</template>
<style scoped>
.embedding-settings { margin-top:40px; padding-top:28px; border-top:1px solid var(--line); }
.embedding-settings.embedded { margin-top:0; padding-top:0; border-top:0; }
article p { overflow-wrap:anywhere; }
.embedding-grid { display:grid; grid-template-columns:1fr 1.3fr; gap:24px; margin-top:20px; }
form,article { border:1px solid var(--line); background:var(--surface,white); border-radius:12px; padding:24px; margin-bottom:16px; }
fieldset { border:0; padding:0; min-width:0; display:grid; gap:16px; }label { display:grid; gap:8px; }
input { padding:10px; border:1px solid #d8deea; border-radius:8px; }.check,.actions { display:flex; gap:12px; align-items:center; flex-wrap:wrap; }
@media(max-width:850px) { .embedding-grid { grid-template-columns:1fr; } }
</style>
