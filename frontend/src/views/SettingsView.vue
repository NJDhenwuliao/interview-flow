<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { RouterLink } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import { useAppStore } from '@/stores/app'
import { api } from '@/services/api'
const store = useAppStore()
defineProps<{ embedded?: boolean }>()
const tab = ref('models')
const busy = ref(false)
const error = ref('')
const form = reactive(
  store.data.model ? { ...store.data.model } : { name: '', model: '', baseUrl: '' },
)
const snapshot = ref(JSON.stringify(form))
const dirty = computed(() => JSON.stringify(form) !== snapshot.value)
defineExpose({ busy, dirty })
async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (form.baseUrl) {
      const url = new URL(form.baseUrl)
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password)
        throw new Error('请输入不含凭据的 HTTP 或 HTTPS 服务地址。')
    }
    await api.saveModel({ ...form })
    await store.refresh()
    snapshot.value = JSON.stringify(form)
    store.notify('配置草稿已保存，尚未连接模型')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    busy.value = false
  }
}
async function remove() {
  if (busy.value) return
  busy.value = true
  try {
    await api.saveModel(null)
    await store.refresh()
    Object.assign(form, { name: '', model: '', baseUrl: '' })
    snapshot.value = JSON.stringify(form)
    store.notify('配置草稿已移除')
  } catch (e) {
    error.value = String(e)
  } finally { busy.value = false }
}
</script>
<template>
  <div :class="['page', { 'embedded-settings': embedded }]">
    <div v-if="!embedded" class="page-title">
      <div>
        <div class="eyebrow">PREFERENCES</div>
        <h1>模型与隐私设置</h1>
        <p>管理你的模型偏好与数据边界。</p>
      </div>
    </div>
    <div class="settings-layout">
      <nav aria-label="设置分类">
        <button :class="{ active: tab === 'models' }" @click="tab = 'models'">
          <AppIcon name="Sparkles" />模型配置</button
        ><button :class="{ active: tab === 'privacy' }" @click="tab = 'privacy'">
          <AppIcon name="ShieldCheck" />隐私与数据
        </button>
      </nav>
      <section v-if="tab === 'models'" class="settings-form">
        <div class="section-title">
          <h2>模型连接</h2>
          <span class="tag orange">未接入后端</span>
        </div>
        <div class="info-strip">
          <AppIcon name="CircleHelp" /><span
            >当前仅保存配置草稿，不连接模型，也不接收或保存真实 API Key。</span
          >
        </div>
        <form @submit.prevent="save">
          <div class="form-grid">
            <label class="field full"
              ><span>配置名称 *</span
              ><input
                v-model="form.name"
                required
                maxlength="80"
                placeholder="我的学习模型" /></label
            ><label class="field full"
              ><span>模型标识 *</span
              ><input
                v-model="form.model"
                required
                maxlength="120"
                placeholder="输入提供商的模型标识" /></label
            ><label class="field full"
              ><span>服务地址（可选）</span
              ><input
                v-model="form.baseUrl"
                type="url"
                maxlength="250"
                placeholder="https://api.example.com/v1" /></label
            ><label class="field full"
              ><span>API Key</span
              ><input
                type="password"
                disabled
                placeholder="后端密钥管理接入后启用"
                autocomplete="off"
            /></label>
          </div>
          <p v-if="error" class="error-text">{{ error }}</p>
          <div class="form-actions">
            <button
              v-if="store.data.model"
              class="button secondary"
              type="button"
              :disabled="busy"
              @click="remove"
            >
              移除草稿</button
            ><button class="button primary" :disabled="busy" type="submit">
              {{ busy ? '保存中' : '保存配置草稿' }}
            </button>
          </div>
        </form>
        <div class="settings-note">
          <h3>当前可用状态</h3>
          <p>
            题库、收藏、笔记与文字面试演示可在未连接模型时使用。真实问答、自动评分与 OCR 暂不可用。
          </p>
          <RouterLink to="/interviews/new" class="button link"
            >返回面试配置<AppIcon name="ArrowRight" :size="14"
          /></RouterLink>
        </div>
      </section>
      <section v-else class="settings-form">
        <h2>隐私与数据</h2>
        <div class="privacy-row">
          <AppIcon name="ShieldCheck" :size="23" />
          <div>
            <h3>仅自己可见</h3>
            <p>当前资料、学习记录与面试回答保存在此浏览器，不上传到服务器。</p>
          </div>
          <span class="tag green">本机演示</span>
        </div>
        <div class="privacy-row">
          <AppIcon name="Link2" :size="23" />
          <div>
            <h3>外部模型</h3>
            <p>未发送任何资料或凭据到模型提供商。接入后需重新确认任务数据和密钥保护策略。</p>
          </div>
        </div>
        <div class="privacy-row">
          <AppIcon name="FolderOpen" :size="23" />
          <div>
            <h3>资料管理</h3>
            <p>可在来源详情中删除已录入的本机资料。清除浏览器站点数据也会清除本机学习记录。</p>
            <RouterLink to="/materials" class="button link"
              >管理面经资料<AppIcon name="ArrowRight" :size="14"
            /></RouterLink>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
<style scoped>
.embedded-settings { padding:0; }
</style>
