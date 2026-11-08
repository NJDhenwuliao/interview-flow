<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { useModelProbe } from '@/composables/useModelProbe'
import AppDialog from '@/components/AppDialog.vue'
import ModelProbeResult from './ModelProbeResult.vue'
import { syncDefaultDraft } from '@/composables/syncDefaultDraft'
const { probe: probeModel, remaining: probeCooldown, result: probeResult } = useModelProbe()
const emit = defineEmits<{ changed: [] }>()
const models = ref<ModelConfig[]>([])
const editing = ref<ModelConfig | null>(null)
const confirmKind = ref<'delete' | 'probe' | null>(null)
const confirmTarget = ref<ModelConfig | null>(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const defaults = () => ({ name: '', base_url: '', model: '', api_key: '', is_default: false, enabled: true, json_mode: true,
  ocr_prompt: 'OCR:', recognition_mode: 'openai_ocr' as NonNullable<ModelConfig['recognition_mode']> })
const form = reactive(defaults())
const chatProtocol = computed(() => ['multimodal', 'openai_ocr'].includes(form.recognition_mode))
const modeLabels = { multimodal: '多模态 · JSON 转录', openai_ocr: '通用 OCR', paddleocr: '通用文字识别 /ocr', mistral_ocr: '文档识别 /ocr' }
const snapshot = ref(JSON.stringify(form))
const dirty = computed(() => JSON.stringify(form) !== snapshot.value)
defineExpose({ busy, dirty })
let alive = true
async function load() {
  const rows = await extractionApi.visionModels()
  if (alive) { models.value = rows; syncDefaultDraft(editing, form, snapshot, rows) }
}
function makeDefault(model: ModelConfig) {
  void run(async () => {
    await extractionApi.setDefault(model)
    if (!alive) return
    emit('changed'); notice.value = `已将“${model.name}”设为默认图片识别模型。`
    await load()
  })
}
function reset() { editing.value = null; Object.assign(form, defaults()); snapshot.value = JSON.stringify(form) }
function edit(m: ModelConfig) {
  editing.value = m
  Object.assign(form, { name: m.name, base_url: m.base_url, model: m.model, api_key: '',
    enabled: m.enabled, is_default: m.is_default, json_mode: m.json_mode ?? true,
    ocr_prompt: m.ocr_prompt ?? 'OCR:', recognition_mode: m.recognition_mode ?? 'multimodal' })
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
      recognition_mode: form.recognition_mode, model: form.model, json_mode: form.json_mode, is_default: form.is_default,
      ocr_prompt: form.ocr_prompt,
      ...(form.api_key ? { api_key: form.api_key } : {}),
      ...(editing.value ? { enabled: form.enabled, row_version: editing.value.row_version } : {}) }
    try { await extractionApi.saveModel(body, editing.value?.id) } finally { form.api_key = '' }
    if (!alive) return
    reset(); emit('changed'); await load(); notice.value = '图片识别配置已保存，未调用模型。'
  })
}
function remove(m: ModelConfig) {
  confirmKind.value = 'delete'; confirmTarget.value = m
}
function probe(m: ModelConfig) {
  if (busy.value || probeCooldown.value) return
  confirmKind.value = 'probe'; confirmTarget.value = m
}
function confirmAction() {
  const model = confirmTarget.value, kind = confirmKind.value
  confirmKind.value = null; confirmTarget.value = null
  if (!model || !kind) return
  if (kind === 'delete') void run(async () => {
    await extractionApi.deleteModel(model)
    if (!alive) return
    if (editing.value?.id === model.id) reset()
    emit('changed'); await load()
  })
  else void run(async () => {
    await probeModel(model.id); if (alive) notice.value = '模型正确识别了测试图片。'
  })
}
onMounted(() => void run(load))
onBeforeUnmount(() => { alive = false; form.api_key = ''; models.value = [] })
</script>
<template>
  <div class="recognition-intro"><strong>选择模型能力，自由连接供应商</strong><p>填写供应商的 API 地址、完整模型 ID 和 Key。OCR 先转录文字，再由聊天模型整理成题目；保存配置不会调用模型。</p></div>
  <p class="muted probe-help">测试会发送一张含「OCR TEST 123」的系统图片，走与正式识别相同的接口和解析流程，不发送面经。每次只请求一次，可能计费；通过不代表长图质量已验收。</p>
  <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
  <div class="vision-layout">
    <form class="vision-card" @submit.prevent="save"><h2>{{ editing ? '编辑图片识别配置' : '添加图片识别配置' }}</h2>
      <fieldset :disabled="busy">
        <label class="field"><span>识别方式</span><select v-model="form.recognition_mode"><option value="openai_ocr">通用 OCR · OpenAI 兼容接口</option><option value="multimodal">多模态识别 · JSON 转录</option><optgroup label="其他兼容协议"><option value="paddleocr">通用文字识别 · PaddleOCR /ocr 协议</option><option value="mistral_ocr">文档识别 · Mistral /ocr 协议</option></optgroup></select></label>
        <label class="field"><span>配置名称</span><input v-model="form.name" required maxlength="80" placeholder="我的截图识别模型" /></label>
        <label class="field"><span>API 基础 URL（公网 HTTPS）</span><input v-model="form.base_url" type="url" required maxlength="512" placeholder="https://api.example.com/v1" /><small class="muted">填写基础地址，系统追加 {{ chatProtocol ? '/chat/completions' : '/ocr' }}；使用 Bearer API Key 验证。兼容所选协议的供应商均可使用。</small></label>
        <label class="field"><span>{{ form.recognition_mode === 'multimodal' ? '视觉模型名称' : 'OCR 模型名称' }}</span><input v-model="form.model" required maxlength="200" placeholder="复制供应商控制台的完整模型 ID，保留组织名等前缀" /></label>
        <label class="field"><span>API Key {{ editing ? '（留空保留）' : '' }}</span><input v-model="form.api_key" type="password" autocomplete="new-password" :required="!editing" minlength="8" maxlength="512" /></label>
        <template v-if="form.recognition_mode === 'openai_ocr'">
          <label class="field"><span>识别指令</span><textarea v-model="form.ocr_prompt" required maxlength="1000" rows="2" placeholder="OCR:" /><small class="muted">默认 OCR:。可按模型文档修改，只作为图片识别指令发送。</small></label>
          <p class="ocr-help">适用于通过图片对话接口提供服务的 OCR / OCR-VL 模型。每张图片完整发送一次，接收纯文本或 Markdown，不要求模型生成 JSON。返回内容仍需核对。</p>
        </template>
        <label v-if="form.recognition_mode === 'multimodal'" class="check-label"><input v-model="form.json_mode" type="checkbox" />供应商支持 JSON 输出参数</label>
        <small v-if="form.recognition_mode === 'multimodal'" class="muted">取消后仅通过提示词要求 JSON，仍执行相同结构校验；不会自动重试。模型需要返回包含 text（文字）、warnings（文字数组）和 schema_version（1）的 JSON 对象。连接测试通过不代表正式转录格式已通过校验。</small>
        <p v-if="!chatProtocol" class="ocr-help">仅在供应商文档明确提供对应 /ocr 协议时选择。通过 Chat Completions 提供服务的 OCR 模型请选择“通用 OCR”。通用文字识别协议的实际模型由服务部署决定，此处模型名称用于记录。</p>
        <label class="check-label"><input v-model="form.is_default" type="checkbox" />默认图片识别配置</label>
        <label v-if="editing" class="check-label"><input v-model="form.enabled" type="checkbox" />启用</label>
        <div class="form-actions"><button v-if="editing" type="button" class="button secondary" @click="reset">取消编辑</button><button class="button primary">保存配置</button></div>
      </fieldset>
    </form>
    <section aria-label="已保存的图片识别模型">
      <button class="button secondary" :disabled="busy" @click="run(load)">刷新配置</button>
      <div v-for="m in models" :key="m.id" class="vision-card"><h3>{{ m.name }} <span v-if="m.is_default" class="tag green">默认</span><span v-if="!m.enabled" class="tag">停用</span></h3>
        <span class="tag">{{ modeLabels[m.recognition_mode || 'multimodal'] }}</span><p class="muted">{{ m.model }} · {{ m.base_url }} · {{ m.key_hint }}</p>
        <div class="form-actions"><button class="button secondary" :disabled="busy || !m.enabled || m.is_default" @click="makeDefault(m)">{{ m.is_default ? '当前默认' : '设为默认' }}</button><button class="button secondary" :disabled="busy" @click="edit(m)">编辑</button><button class="button secondary" :disabled="busy || !m.enabled || probeCooldown > 0" @click="probe(m)">{{ probeCooldown ? `等待 ${probeCooldown} 秒后测试` : '测试图片识别（可能计费）' }}</button><button class="button danger" :disabled="busy" @click="remove(m)">删除</button></div>
      </div><p v-if="!models.length" class="empty-state">尚未配置图片识别模型。</p>
    </section>
  </div>
  <AppDialog :open="!!confirmKind" :title="confirmKind === 'delete' ? '删除图片识别配置？' : '测试图片识别？'" @close="confirmKind = null">
    <p v-if="confirmKind === 'delete'">将删除“{{ confirmTarget?.name }}”。绑定该配置的未完成图片任务将失效。</p>
    <p v-else>将向 {{ confirmTarget?.base_url }} 发送一张系统生成的测试图片，可能产生费用，不会发送面经。</p>
    <div class="form-actions"><button class="button secondary" @click="confirmKind = null">返回</button><button :class="['button', confirmKind === 'delete' ? 'danger' : 'primary']" @click="confirmAction">{{ confirmKind === 'delete' ? '确认删除' : '开始测试' }}</button></div>
  </AppDialog>
  <ModelProbeResult :result="probeResult" @close="probeResult = null" />
</template>
<style scoped>
.recognition-intro{padding:18px 20px;background:var(--soft);border:1px solid var(--line);border-radius:12px;line-height:1.8}.recognition-intro p{margin:6px 0 0;color:var(--muted);font-size:13px}.probe-help{margin-top:14px;font-size:12px;line-height:1.8}.ocr-help{padding:14px;background:var(--soft);border-radius:10px;font-size:12px;line-height:1.8;color:var(--muted)}.vision-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:24px;margin-top:24px}.vision-card{min-width:0;border:1px solid var(--line);border-radius:12px;padding:24px;margin-bottom:16px}.vision-card p{overflow-wrap:anywhere}fieldset{border:0;padding:0;min-width:0}.field{margin:18px 0}.field input,.field select,.field textarea{min-width:0;width:100%}.check-label{margin:14px 0}@media(max-width:850px){.vision-layout{grid-template-columns:minmax(0,1fr)}}@media(max-width:500px){.vision-card{padding:16px}}
</style>
