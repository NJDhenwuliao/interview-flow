<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
const emit = defineEmits<{ changed: [] }>()
const models = ref<ModelConfig[]>([])
const editing = ref<ModelConfig | null>(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const defaults = () => ({ name: '', base_url: '', model: '', api_key: '', is_default: false, enabled: true, json_mode: true })
const form = reactive(defaults())
const snapshot = ref(JSON.stringify(form))
const dirty = computed(() => JSON.stringify(form) !== snapshot.value)
defineExpose({ busy, dirty })
let alive = true
async function load() { const rows = await extractionApi.visionModels(); if (alive) models.value = rows }
function reset() { editing.value = null; Object.assign(form, defaults()); snapshot.value = JSON.stringify(form) }
function edit(m: ModelConfig) {
  editing.value = m
  Object.assign(form, { name: m.name, base_url: m.base_url, model: m.model, api_key: '',
    enabled: m.enabled, is_default: m.is_default, json_mode: m.json_mode ?? true })
  snapshot.value = JSON.stringify(form)
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await action() } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '请求未完成，请重试' }
  finally { if (alive) busy.value = false }
}
function save() {
  void run(async () => {
    const body = { purpose: 'vision', provider: 'openai_compatible', name: form.name, base_url: form.base_url,
      model: form.model, json_mode: form.json_mode, is_default: form.is_default,
      ...(form.api_key ? { api_key: form.api_key } : {}),
      ...(editing.value ? { enabled: form.enabled, row_version: editing.value.row_version } : {}) }
    try { await extractionApi.saveModel(body, editing.value?.id) } finally { form.api_key = '' }
    if (!alive) return
    reset(); emit('changed'); await load(); notice.value = '图片识别配置已保存，未调用模型。'
  })
}
function remove(m: ModelConfig) {
  if (confirm(`删除“${m.name}”？绑定该配置的未完成图片任务将失效。`)) void run(async () => {
    await extractionApi.deleteModel(m)
    if (!alive) return
    if (editing.value?.id === m.id) reset()
    emit('changed'); await load()
  })
}
function probe(m: ModelConfig) {
  if (confirm(`向 ${m.base_url} 发送系统生成的测试色块，可能计费，不发送面经。继续吗？`)) void run(async () => {
    await extractionApi.probe(m.id); if (alive) notice.value = '模型正确识别了测试图片。'
  })
}
onMounted(() => void run(load))
onBeforeUnmount(() => { alive = false; form.api_key = ''; models.value = [] })
</script>
<template>
  <p class="muted">选择支持图片输入的 OpenAI 兼容 Chat Completions 模型。图片识别负责忠实转录，聊天模型负责后续抽取。保存配置不会发送图片。</p>
  <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
  <div class="vision-layout">
    <form class="vision-card" @submit.prevent="save"><h2>{{ editing ? '编辑图片识别配置' : '添加图片识别配置' }}</h2>
      <fieldset :disabled="busy">
        <label class="field"><span>配置名称</span><input v-model="form.name" required maxlength="80" placeholder="我的截图识别模型" /></label>
        <label class="field"><span>API 基础 URL（公网 HTTPS）</span><input v-model="form.base_url" type="url" required maxlength="512" placeholder="https://api.example.com/v1" /><small class="muted">填写基础地址，例如 https://api.siliconflow.cn/v1；不要包含 /chat/completions，系统会自动追加。</small></label>
        <label class="field"><span>视觉模型名称</span><input v-model="form.model" required maxlength="200" placeholder="支持图片的模型 ID" /></label>
        <label class="field"><span>API Key {{ editing ? '（留空保留）' : '' }}</span><input v-model="form.api_key" type="password" autocomplete="new-password" :required="!editing" minlength="8" maxlength="512" /></label>
        <label class="check-label"><input v-model="form.json_mode" type="checkbox" />供应商支持 JSON 输出参数</label>
        <small class="muted">取消后仅通过提示词要求 JSON，仍执行相同结构校验；不会自动重试。模型需要返回包含 text（文字）、warnings（文字数组）和 schema_version（1）的 JSON 对象。连接测试通过不代表正式转录格式已通过校验。</small>
        <label class="check-label"><input v-model="form.is_default" type="checkbox" />默认图片识别配置</label>
        <label v-if="editing" class="check-label"><input v-model="form.enabled" type="checkbox" />启用</label>
        <div class="form-actions"><button v-if="editing" type="button" class="button secondary" @click="reset">取消编辑</button><button class="button primary">保存配置</button></div>
      </fieldset>
    </form>
    <section aria-label="已保存的图片识别模型">
      <div v-for="m in models" :key="m.id" class="vision-card"><h3>{{ m.name }} <span v-if="m.is_default" class="tag green">默认</span><span v-if="!m.enabled" class="tag">停用</span></h3>
        <p class="muted">{{ m.model }} · {{ m.base_url }} · {{ m.key_hint }}</p>
        <div class="form-actions"><button class="button secondary" :disabled="busy" @click="edit(m)">编辑</button><button class="button secondary" :disabled="busy || !m.enabled" @click="probe(m)">测试图片识别（可能计费）</button><button class="button danger" :disabled="busy" @click="remove(m)">删除</button></div>
      </div><p v-if="!models.length" class="empty-state">尚未配置图片识别模型。</p>
    </section>
  </div>
</template>
<style scoped>
.vision-layout{display:grid;grid-template-columns:minmax(280px,1fr) 1.3fr;gap:24px;margin-top:24px}.vision-card{border:1px solid var(--line);border-radius:12px;padding:24px;margin-bottom:16px}.vision-card p{overflow-wrap:anywhere}fieldset{border:0;padding:0;min-width:0}.field{margin:18px 0}.check-label{margin:14px 0}@media(max-width:850px){.vision-layout{grid-template-columns:1fr}}
</style>
