<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
const models = ref<ModelConfig[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const editing = ref<ModelConfig | null>(null)
const form = reactive({ name: '', api_key: '', is_default: false, enabled: true })
const message = (e: unknown) => e instanceof Error ? e.message : '操作失败，请重试'
async function load() { models.value = await extractionApi.models() }
function reset() { editing.value = null; Object.assign(form, { name: '', api_key: '', is_default: false, enabled: true }) }
function edit(model: ModelConfig) {
  editing.value = model
  Object.assign(form, { name: model.name, api_key: '', is_default: model.is_default, enabled: model.enabled })
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await action() } catch (e) { error.value = message(e) } finally { busy.value = false }
}
function save() {
  void run(async () => {
    const body = {
      name: form.name, provider: 'deepseek', model: 'deepseek-chat', is_default: form.is_default,
      ...(form.api_key ? { api_key: form.api_key } : {}),
      ...(editing.value ? { row_version: editing.value.row_version, enabled: form.enabled } : {}),
    }
    try { await extractionApi.saveModel(body, editing.value?.id) } finally { form.api_key = '' }
    reset(); await load(); notice.value = '配置已保存，未发起模型调用。'
  })
}
function remove(model: ModelConfig) {
  if (confirm(`删除“${model.name}”及其已保存的密钥？未执行任务将无法继续。`)) void run(async () => {
    await extractionApi.deleteModel(model); if (editing.value?.id === model.id) reset(); await load()
  })
}
function probe(model: ModelConfig) {
  if (confirm('连接测试会向 DeepSeek 发送一条简短测试消息，可能产生费用；不发送面经。是否继续？')) void run(async () => {
    await extractionApi.probe(model.id); notice.value = '连接测试成功。'
  })
}
onBeforeRouteLeave(() => !form.api_key || confirm('离开后尚未保存的密钥将被清空，是否继续？'))
onMounted(() => { void run(load) })
</script>
<template>
  <div class="page">
    <div class="page-title"><div><div class="eyebrow">MODEL CONNECTIONS</div><h1>模型与密钥</h1><p>密钥加密保存，仅属于你的个人空间。保存配置不会产生模型费用。</p></div></div>
    <p class="muted">本轮支持 DeepSeek / deepseek-chat，使用固定官方地址。暂不开放自定义 URL。修改配置会使绑定旧配置版本的未完成任务失效。</p>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <div class="model-layout">
      <section class="model-panel">
        <h2>{{ editing ? '编辑配置' : '添加模型配置' }}</h2>
        <form @submit.prevent="save">
          <fieldset :disabled="busy">
            <label class="field"><span>配置名称</span><input v-model="form.name" required maxlength="80" placeholder="我的 DeepSeek" /></label>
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
          <p class="muted">{{ model.model }} · {{ model.key_hint }}</p>
          <div class="form-actions"><button class="button secondary" :disabled="busy" @click="edit(model)">编辑</button><button class="button secondary" :disabled="busy || !model.enabled" @click="probe(model)">测试连接（可能计费）</button><button class="button danger" :disabled="busy" @click="remove(model)">删除</button></div>
        </div>
        <div v-if="!models.length" class="empty-state"><h3>尚未添加模型</h3><p>先配置密钥，再到面经资料中发起结构化抽取。</p><button class="button secondary" :disabled="busy" @click="run(load)">重新加载</button></div>
      </section>
    </div>
  </div>
</template>
<style scoped>
.model-layout { display: grid; grid-template-columns: minmax(280px, 1fr) 1.3fr; gap: 24px; margin-top: 24px; }
.model-panel { background: var(--surface, white); border: 1px solid var(--line); border-radius: 12px; padding: 24px; margin-bottom: 16px; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }.field { margin: 18px 0; }.check-label { margin: 14px 0; }
@media(max-width:850px) { .model-layout { grid-template-columns: 1fr; } }
</style>
