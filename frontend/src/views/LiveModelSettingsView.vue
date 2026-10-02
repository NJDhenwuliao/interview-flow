<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, useId } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import EmbeddingSettings from '@/components/EmbeddingSettings.vue'
import VisionSettings from '@/components/VisionSettings.vue'
const props = defineProps<{ embedded?: boolean }>()
const emit = defineEmits<{ changed: [kind: 'chat' | 'embedding' | 'vision'] }>()
const vision = ref<InstanceType<typeof VisionSettings>>()
const embedding = ref<InstanceType<typeof EmbeddingSettings>>()
const tab = ref<'chat' | 'embedding' | 'vision'>('chat')
const tabId = useId()
const models = ref<ModelConfig[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const editing = ref<ModelConfig | null>(null)
const form = reactive({ name: '', base_url: 'https://api.deepseek.com', model: 'deepseek-chat',
  api_key: '', is_default: false, enabled: true })
const snapshot = ref(JSON.stringify(form))
const dirty = computed(() => JSON.stringify(form) !== snapshot.value)
const isBusy = computed(() => busy.value || !!embedding.value?.busy || !!vision.value?.busy)
const hasDraft = computed(() => dirty.value || !!embedding.value?.dirty || !!vision.value?.dirty)
defineExpose({ isBusy, hasDraft })
let alive = true
const message = (e: unknown) => e instanceof Error ? e.message : '操作失败，请重试'
async function load() { const result = await extractionApi.models(); if (alive) models.value = result }
function reset() { editing.value = null; Object.assign(form, { name: '', base_url: 'https://api.deepseek.com',
  model: 'deepseek-chat', api_key: '', is_default: false, enabled: true }); snapshot.value = JSON.stringify(form) }
function edit(model: ModelConfig) {
  editing.value = model
  Object.assign(form, { name: model.name, base_url: model.base_url, model: model.model,
    api_key: '', is_default: model.is_default, enabled: model.enabled })
  snapshot.value = JSON.stringify(form)
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await action() } catch (e) { if (alive) error.value = message(e) } finally { if (alive) busy.value = false }
}
function save() {
  void run(async () => {
    const body = {
      name: form.name, provider: 'openai_compatible', base_url: form.base_url, model: form.model,
      is_default: form.is_default,
      ...(form.api_key ? { api_key: form.api_key } : {}),
      ...(editing.value ? { row_version: editing.value.row_version, enabled: form.enabled } : {}),
    }
    try { await extractionApi.saveModel(body, editing.value?.id) } finally { form.api_key = '' }
    if (!alive) return
    emit('changed', 'chat')
    reset(); await load(); notice.value = '配置已保存，未发起模型调用。'
  })
}
function remove(model: ModelConfig) {
  if (confirm(`删除“${model.name}”及其已保存的密钥？未执行任务将无法继续。`)) void run(async () => {
    await extractionApi.deleteModel(model)
    if (!alive) return
    emit('changed', 'chat')
    if (editing.value?.id === model.id) reset(); await load()
  })
}
function probe(model: ModelConfig) {
  if (confirm(`连接测试会向 ${model.base_url} 发送一条简短测试消息，可能产生费用；不发送面经。是否继续？`)) void run(async () => {
    await extractionApi.probe(model.id); notice.value = '连接测试成功。'
  })
}
if (!props.embedded) onBeforeRouteLeave(to => to.path === '/login' || (!isBusy.value && (!hasDraft.value || confirm('离开将丢弃未保存的模型配置和密钥，是否继续？'))))
onMounted(() => { void run(load) })
onBeforeUnmount(() => { alive = false; form.api_key = ''; models.value = [] })
function tabKey(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const tabs = ['chat', 'embedding', 'vision'] as const
  tab.value = event.key === 'Home' ? 'chat' : event.key === 'End' ? 'vision'
    : tabs[(tabs.indexOf(tab.value) + (event.key === 'ArrowLeft' ? 2 : 1)) % 3]!
  document.getElementById(`${tabId}-${tab.value}`)?.focus()
}
</script>
<template>
  <div :class="['page', 'model-settings', { embedded }]">
    <div v-if="!embedded" class="page-title"><div><div class="eyebrow">MODEL CONNECTIONS</div><h1>模型与密钥</h1></div></div>
    <p class="settings-intro">管理你的模型连接。密钥加密保存，仅属于你的个人空间；保存配置不会产生模型费用。</p>
    <div class="model-tabs" role="tablist" aria-label="模型类型" @keydown="tabKey">
      <button :id="`${tabId}-chat`" role="tab" :aria-selected="tab === 'chat'" :aria-controls="`${tabId}-chat-panel`" :tabindex="tab === 'chat' ? 0 : -1" @click="tab = 'chat'">聊天模型</button>
      <button :id="`${tabId}-embedding`" role="tab" :aria-selected="tab === 'embedding'" :aria-controls="`${tabId}-embedding-panel`" :tabindex="tab === 'embedding' ? 0 : -1" @click="tab = 'embedding'">Embedding · 语义检索</button>
      <button :id="`${tabId}-vision`" role="tab" :aria-selected="tab === 'vision'" :aria-controls="`${tabId}-vision-panel`" :tabindex="tab === 'vision' ? 0 : -1" @click="tab = 'vision'">图片识别</button>
    </div>
    <section v-show="tab === 'chat'" :id="`${tabId}-chat-panel`" role="tabpanel" :aria-labelledby="`${tabId}-chat`">
    <p class="muted">聊天模型采用 OpenAI 兼容的 Chat Completions 接口。填写 API 基础 URL（例如 https://api.deepseek.com 或 https://api.openai.com/v1），系统会追加 /chat/completions。保存不发送资料；抽取与答案请求会发往所选地址。修改配置会使绑定旧版本的未完成任务失效。</p>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div class="model-layout">
      <section class="model-panel">
        <h2>{{ editing ? '编辑配置' : '添加模型配置' }}</h2>
        <form @submit.prevent="save">
          <fieldset :disabled="busy">
            <label class="field"><span>配置名称</span><input v-model="form.name" required maxlength="80" placeholder="工作用模型" /></label>
            <label class="field"><span>API 基础 URL（公网 HTTPS）</span><input v-model="form.base_url" type="url" required maxlength="512" placeholder="https://api.example.com/v1" /></label>
            <label class="field"><span>模型名称</span><input v-model="form.model" required maxlength="200" placeholder="模型 ID" /></label>
            <label class="field"><span>API Key {{ editing ? '（留空保留原密钥）' : '' }}</span><input v-model="form.api_key" type="password" autocomplete="new-password" :required="!editing" minlength="8" maxlength="512" placeholder="密钥不会回显，也不保存在浏览器" /></label>
            <label class="check-label"><input v-model="form.is_default" type="checkbox" />作为默认配置</label>
            <label v-if="editing" class="check-label"><input v-model="form.enabled" type="checkbox" />启用</label>
            <div class="form-actions"><button v-if="editing" type="button" class="button secondary" @click="reset">取消编辑</button><button class="button primary">{{ busy ? '处理中…' : '保存配置' }}</button></div>
          </fieldset>
        </form>
      </section>
      <section aria-label="已保存的模型">
        <div v-for="model in models" :key="model.id" class="model-panel">
          <h3>{{ model.name }} <span v-if="model.is_default" class="tag green">默认</span><span v-if="!model.enabled" class="tag">停用</span></h3>
          <p class="muted">{{ model.model }} · {{ model.base_url }} · {{ model.key_hint }}</p>
          <div class="form-actions"><button class="button secondary" :disabled="busy" @click="edit(model)">编辑</button><button class="button secondary" :disabled="busy || !model.enabled" @click="probe(model)">测试连接（可能计费）</button><button class="button danger" :disabled="busy" @click="remove(model)">删除</button></div>
        </div>
        <div v-if="!models.length" class="empty-state"><h3>尚未添加模型</h3><p>先配置密钥，再到面经资料中发起结构化抽取。</p><button class="button secondary" :disabled="busy" @click="run(load)">重新加载</button></div>
      </section>
    </div>
    </section>
    <section v-show="tab === 'vision'" :id="`${tabId}-vision-panel`" role="tabpanel" :aria-labelledby="`${tabId}-vision`">
      <VisionSettings ref="vision" @changed="emit('changed', 'vision')" />
    </section>
    <section v-show="tab === 'embedding'" :id="`${tabId}-embedding-panel`" role="tabpanel" :aria-labelledby="`${tabId}-embedding`">
      <EmbeddingSettings ref="embedding" :embedded="embedded" @changed="emit('changed', 'embedding')" />
    </section>
  </div>
</template>
<style scoped>
.model-layout { display: grid; grid-template-columns: minmax(280px, 1fr) 1.3fr; gap: 24px; margin-top: 24px; }
.model-panel { background: var(--surface, white); border: 1px solid var(--line); border-radius: 12px; padding: 24px; margin-bottom: 16px; }
.model-panel p { overflow-wrap:anywhere; }
.embedded { padding:0; }.settings-intro { color:var(--muted); font-size:13px; line-height:1.7; }
.model-tabs { display:flex; flex-wrap:wrap; gap:6px; border-bottom:1px solid var(--line); margin:20px 0; }
.model-tabs button { border:0; border-bottom:2px solid transparent; background:transparent; padding:12px 16px; color:var(--muted); font-weight:600; font-size:13px; }
.model-tabs button[aria-selected=true] { color:var(--primary); border-bottom-color:var(--primary); }
.model-tabs button:focus-visible { outline:2px solid var(--primary); outline-offset:-3px; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }.field { margin: 18px 0; }.check-label { margin: 14px 0; }
@media(max-width:850px) { .model-layout { grid-template-columns: 1fr; } }
</style>
