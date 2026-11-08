<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { useModelProbe } from '@/composables/useModelProbe'
import AppDialog from '@/components/AppDialog.vue'
import ModelProbeResult from './ModelProbeResult.vue'
import { syncDefaultDraft } from '@/composables/syncDefaultDraft'
const { probe: probeModel, remaining: probeCooldown, result: probeResult } = useModelProbe()
const props = defineProps<{ purpose: 'chat' | 'answer' }>()
const emit = defineEmits<{ changed: [] }>()
const models = ref<ModelConfig[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const editing = ref<ModelConfig | null>(null)
const confirmKind = ref<'delete' | 'probe' | null>(null)
const confirmTarget = ref<ModelConfig | null>(null)
const form = reactive({ name: '', base_url: 'https://api.deepseek.com', model: 'deepseek-chat',
  api_key: '', is_default: props.purpose === 'answer', enabled: true })
const snapshot = ref(JSON.stringify(form))
const dirty = computed(() => JSON.stringify(form) !== snapshot.value)
defineExpose({ busy, dirty })
let alive = true
const message = (e: unknown) => e instanceof Error ? e.message : '操作失败，请重试'
async function load() {
  const result = await (props.purpose === 'answer' ? extractionApi.answerModels() : extractionApi.models())
  if (alive) { models.value = result; syncDefaultDraft(editing, form, snapshot, result) }
}
function makeDefault(model: ModelConfig) {
  void run(async () => {
    await extractionApi.setDefault(model)
    if (!alive) return
    emit('changed'); notice.value = `已将“${model.name}”设为默认模型。`
    await load()
  })
}
function reset() { editing.value = null; Object.assign(form, { name: '', base_url: 'https://api.deepseek.com',
  model: 'deepseek-chat', api_key: '', is_default: props.purpose === 'answer', enabled: true }); snapshot.value = JSON.stringify(form) }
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
      purpose: props.purpose, name: form.name, provider: 'openai_compatible', base_url: form.base_url, model: form.model,
      is_default: form.is_default,
      ...(form.api_key ? { api_key: form.api_key } : {}),
      ...(editing.value ? { row_version: editing.value.row_version, enabled: form.enabled } : {}),
    }
    try { await extractionApi.saveModel(body, editing.value?.id) } finally { form.api_key = '' }
    if (!alive) return
    emit('changed')
    reset(); await load(); notice.value = '配置已保存，未发起模型调用。'
  })
}
function remove(model: ModelConfig) {
  confirmKind.value = 'delete'; confirmTarget.value = model
}
function probe(model: ModelConfig) {
  if (busy.value || probeCooldown.value) return
  confirmKind.value = 'probe'; confirmTarget.value = model
}
function confirmAction() {
  const model = confirmTarget.value, kind = confirmKind.value
  confirmKind.value = null; confirmTarget.value = null
  if (!model || !kind) return
  if (kind === 'delete') void run(async () => {
    await extractionApi.deleteModel(model)
    if (!alive) return
    emit('changed')
    if (editing.value?.id === model.id) reset(); await load()
  })
  else void run(async () => {
    await probeModel(model.id); if (alive) notice.value = '连接测试成功。'
  })
}
onMounted(() => { void run(load) })
onBeforeUnmount(() => { alive = false; form.api_key = ''; models.value = [] })
</script>
<template>
<div>
    <p v-if="purpose === 'answer'" class="answer-intro">为参考答案单独设置模型与默认项。之后在任何题目中生成答案，都会自动使用这里的默认模型。</p>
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
            <label class="check-label"><input v-model="form.is_default" type="checkbox" />{{ purpose === 'answer' ? '作为默认参考答案模型' : '作为默认聊天模型' }}</label>
            <label v-if="editing" class="check-label"><input v-model="form.enabled" type="checkbox" />启用</label>
            <div class="form-actions"><button v-if="editing" type="button" class="button secondary" @click="reset">取消编辑</button><button class="button primary">{{ busy ? '处理中…' : '保存配置' }}</button></div>
          </fieldset>
        </form>
      </section>
      <section aria-label="已保存的模型">
        <button class="button secondary" :disabled="busy" @click="run(load)">刷新配置</button>
        <div v-for="model in models" :key="model.id" class="model-panel">
          <h3>{{ model.name }} <span v-if="model.is_default" class="tag green">默认</span><span v-if="!model.enabled" class="tag">停用</span></h3>
          <p class="muted">{{ model.model }} · {{ model.base_url }} · {{ model.key_hint }}</p>
          <div class="form-actions"><button class="button secondary" :disabled="busy || !model.enabled || model.is_default" @click="makeDefault(model)">{{ model.is_default ? '当前默认' : '设为默认' }}</button><button class="button secondary" :disabled="busy" @click="edit(model)">编辑</button><button class="button secondary" :disabled="busy || !model.enabled || probeCooldown > 0" @click="probe(model)">{{ probeCooldown ? `等待 ${probeCooldown} 秒后测试` : '测试连接（可能计费）' }}</button><button class="button danger" :disabled="busy" @click="remove(model)">删除</button></div>
        </div>
        <div v-if="!models.length" class="empty-state"><h3>尚未添加模型</h3><p>{{ purpose === 'answer' ? '添加一个默认模型，回到题目即可生成答案。' : '先配置密钥，再到面经资料中发起结构化抽取。' }}</p><button class="button secondary" :disabled="busy" @click="run(load)">重新加载</button></div>
      </section>
    </div>

</div>
<AppDialog :open="!!confirmKind" :title="confirmKind === 'delete' ? '删除模型配置？' : '测试模型连接？'" @close="confirmKind = null">
  <p v-if="confirmKind === 'delete'">将删除“{{ confirmTarget?.name }}”及其已保存的密钥。绑定此配置的未执行任务将无法继续。</p>
  <p v-else>连接测试会向 {{ confirmTarget?.base_url }} 发送一条简短测试消息，可能产生费用，不会发送面经。</p>
  <p class="form-actions"><button class="button secondary" @click="confirmKind = null">返回</button><button :class="['button', confirmKind === 'delete' ? 'danger' : 'primary']" @click="confirmAction">{{ confirmKind === 'delete' ? '确认删除' : '开始测试' }}</button></p>
</AppDialog>
<ModelProbeResult :result="probeResult" @close="probeResult = null" />
</template>
<style scoped>
.model-layout { display: grid; grid-template-columns: minmax(280px, 1fr) 1.3fr; gap: 24px; margin-top: 24px; }
.model-panel { background: var(--surface, white); border: 1px solid var(--line); border-radius: 12px; padding: 24px; margin-bottom: 16px; }
.model-panel p { overflow-wrap:anywhere; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }.field { margin: 18px 0; }.check-label { margin: 14px 0; }
@media(max-width:850px) { .model-layout { grid-template-columns: 1fr; } }
.answer-intro{padding:16px 18px;border-radius:12px;background:#edf6f0;color:#39735b;line-height:1.8}
</style>
