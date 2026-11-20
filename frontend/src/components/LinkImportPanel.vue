<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { linkImportApi, linkError, linkStatus, platformName, type LinkImport } from '@/services/linkImportApi'
import AppDialog from './AppDialog.vue'
const props = withDefaults(defineProps<{ formVisible?: boolean; historyVisible?: boolean }>(), { formVisible: true, historyVisible: true })
const emit = defineEmits<{ accepted: [id: string]; saved: []; manual: [] }>()
const share = ref('')
const authorized = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const jobs = ref<LinkImport[]>([])
const online = ref(true)
const page = ref(1)
const more = ref(false)
const confirmation = ref<LinkImport | null>(null)
const dirty = computed(() => !!share.value.trim())
let alive = true
let refreshing = false
let timer: ReturnType<typeof setInterval> | undefined
let attempt: { input: string; key: string } | null = null
let savedSignature: string | null = null
function report(e: unknown) { if (alive) error.value = e instanceof Error ? e.message : '请求未完成，请原样重试' }
async function refresh() {
  if (!alive || refreshing) return
  refreshing = true
  try {
    const result = await linkImportApi.list(page.value)
    if (!alive) return
    jobs.value = result.items; online.value = result.worker_online; more.value = result.has_more
    const signature = result.items.map(j => j.document_id || '').join(',')
    if (savedSignature !== null && signature !== savedSignature) emit('saved')
    savedSignature = signature
  } catch (e) { report(e) } finally { refreshing = false }
}
async function submit() {
  if (busy.value || !share.value.trim() || !authorized.value) return
  busy.value = true; error.value = ''
  if (attempt?.input !== share.value) attempt = { input: share.value, key: crypto.randomUUID() }
  try {
    const result = await linkImportApi.create(share.value, attempt.key)
    if (!alive) return
    share.value = ''; authorized.value = false; attempt = null
    notice.value = '已登记，获取与识别会在后台继续。可在“链接导入进度”中查看。'
    emit('accepted', result.id)
    if (props.historyVisible) await refresh()
  } catch (e) { report(e) } finally { if (alive) busy.value = false }
}
async function action(job: LinkImport, kind: 'connect' | 'retry' | 'cancel' | 'disconnect') {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try {
    await linkImportApi.action(job, kind)
    if (!alive) return
    confirmation.value = null
    notice.value = kind === 'connect' ? '专用浏览器将在本机打开，请完成登录并打开原帖；窗口中不要输入其他应用的凭据。' : kind === 'disconnect' ? '已安排清除该平台的专用登录状态。已导入资料保留。' : '操作已保存。'
    await refresh()
  } catch (e) { report(e) } finally { if (alive) busy.value = false }
}
async function turn(next: number) { page.value = next; await refresh() }
onMounted(() => {
  if (props.historyVisible) { void refresh(); timer = setInterval(() => { if (!document.hidden) void refresh() }, 5000) }
})
onBeforeUnmount(() => { alive = false; if (timer) clearInterval(timer) })
defineExpose({ busy, dirty, refresh })
</script>

<template>
  <section class="link-import">
    <form v-if="formVisible" @submit.prevent="submit">
      <label class="field"><span>帖子链接或整段分享文案</span><textarea v-model="share" rows="4" maxlength="6000" :disabled="busy" placeholder="粘贴牛客、小红书、抖音的文字或图文帖链接…" /></label>
      <p class="muted">自动获取正文与原图，使用默认模型识别和整理，完成后核对入库。必要材料会发送给你配置的模型供应商，可能产生费用。视频导入将在后续阶段提供。</p>
      <label class="authorization"><input v-model="authorized" type="checkbox" :disabled="busy" />我有权将这篇帖子用于个人学习和录入</label>
      <div class="form-actions"><button class="button primary" type="submit" :disabled="busy || !share.trim() || !authorized">{{ busy ? '正在登记…' : '导入链接' }}</button></div>
    </form>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p v-if="notice" class="success-text" role="status">{{ notice }}</p>
    <template v-if="historyVisible">
      <div class="history-title"><h2>链接导入进度</h2><button class="button secondary" :disabled="busy" @click="refresh">刷新进度</button></div>
      <p v-if="!online" class="worker-note" role="status">链接获取服务尚未连接。请启动独立的 link_worker；已登记任务会保留，不必重新提交。</p>
      <p v-if="!jobs.length" class="muted">尚无链接导入任务。支持牛客、小红书、抖音单篇文字或图文帖。</p>
      <article v-for="job in jobs" :key="job.id" class="link-job" :class="{ attention: ['failed', 'waiting_login'].includes(job.status) }">
        <div class="job-heading"><strong>{{ job.title || `${platformName[job.platform]}帖子` }}</strong><span class="tag">{{ linkStatus(job) }}</span></div>
        <a :href="job.canonical_url" target="_blank" rel="noopener noreferrer" class="source-link">{{ platformName[job.platform] }}原帖 ↗</a>
        <p v-if="linkError(job.error_code)" class="muted">{{ linkError(job.error_code) }}</p>
        <div class="job-actions">
          <button v-if="job.error_code === 'LINK_PLATFORM_DENIED'" class="button primary" @click="emit('manual')">改用文字 / 图片录入</button>
          <template v-else-if="['waiting_login', 'failed'].includes(job.status)">
            <button class="button primary" :disabled="busy || job.clear_requested" @click="action(job, 'connect')">连接平台并继续</button>
            <button class="button secondary" :disabled="busy || job.clear_requested" @click="action(job, 'retry')">重试获取</button>
          </template>
          <button v-if="['queued', 'acquiring', 'waiting_login', 'failed'].includes(job.status)" class="button secondary" :disabled="busy" @click="action(job, 'cancel')">取消获取</button>
          <RouterLink v-if="job.document_id" class="button secondary" :to="{ path: '/materials', query: { source: job.document_id } }">查看资料与原图</RouterLink>
          <RouterLink v-if="job.review_job_id" class="button primary" :to="{ path: '/extractions', query: { job: job.review_job_id } }">查看整理与核对</RouterLink>
          <RouterLink v-if="job.image_import_id" class="button secondary" :to="{ path: '/materials', query: { imageImport: job.image_import_id } }">图片识别详情</RouterLink>
          <button class="clear-login" :disabled="busy || job.clear_requested" @click="confirmation = job">清除{{ platformName[job.platform] }}登录状态</button>
        </div>
      </article>
      <div v-if="page > 1 || more" class="form-actions"><button class="button secondary" :disabled="page <= 1 || busy" @click="turn(page - 1)">上一页</button><span>第 {{ page }} 页</span><button class="button secondary" :disabled="!more || busy" @click="turn(page + 1)">下一页</button></div>
    </template>
    <AppDialog :open="!!confirmation" title="清除本机平台登录状态？" @close="confirmation = null">
      <p>这会关闭并清除 InterviewFlow 为该平台保存的专用登录状态，并取消尚未完成的获取任务。已导入资料和你的日常浏览器不受影响。</p>
      <div class="form-actions"><button class="button secondary" :disabled="busy" @click="confirmation = null">保留登录</button><button class="button danger" :disabled="busy" @click="confirmation && action(confirmation, 'disconnect')">确认清除</button></div>
    </AppDialog>
  </section>
</template>

<style scoped>
.link-import{margin:16px 0 24px}.history-title,.job-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.history-title h2{font-size:16px}.link-job{padding:16px;margin:10px 0;border:1px solid var(--line);border-radius:10px;background:var(--surface,#fff)}.link-job.attention{border-color:#d9b67b}.job-heading strong{overflow-wrap:anywhere}.job-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}.source-link{display:inline-block;font-size:13px;margin-top:8px;color:var(--primary)}.clear-login{border:0;background:none;color:var(--muted);font-size:12px;margin-left:auto;cursor:pointer}.authorization{display:flex;gap:8px;align-items:center;margin-top:16px}.worker-note{padding:12px;background:var(--soft);border-radius:8px}.success-text{color:var(--primary)}@media(max-width:640px){.job-heading{align-items:flex-start;flex-direction:column}.clear-login{margin-left:0}}
</style>
