<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import AppDialog from '@/components/AppDialog.vue'
import { useAppStore } from '@/stores/app'
import { api } from '@/services/api'
import type { SourceDocument } from '@/types/domain'
const store = useAppStore()
const route = useRoute()
const router = useRouter()
const importOpen = ref(false)
const current = ref<SourceDocument | null>(null)
const deleting = ref(false)
const search = ref('')
const status = ref('')
const page = ref(1)
const busy = ref(false)
const error = ref('')
const preview = ref('')
const importMode = ref('text')
const blank = () => ({
  title: '',
  text: '',
  company: '',
  role: 'Agent 开发工程师',
  experience: '',
  date: '',
  internship: 'unknown',
  questionIds: [] as string[],
})
const form = reactive(blank())
const approved = ref(false)
function readRoute() {
  if (route.query.import === '1') {
    importOpen.value = true
    current.value = null
  } else {
    importOpen.value = false
    const source = store.data.sources.find((s) => s.id === route.query.source)
    current.value = source ? { ...source, questionIds: [...source.questionIds] } : null
  }
  error.value = ''
}
watch(() => route.query, readRoute, { immediate: true })
watch([search, status], () => (page.value = 1))
const filtered = computed(() =>
  store.data.sources.filter(
    (s) =>
      (!status.value || s.status === status.value) &&
      `${s.title} ${s.company} ${s.text}`.includes(search.value.trim()),
  ),
)
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / 10)))
const visible = computed(() =>
  filtered.value.slice(
    (Math.min(page.value, pages.value) - 1) * 10,
    Math.min(page.value, pages.value) * 10,
  ),
)
function close() {
  if (busy.value) return
  void router.replace({ query: {} })
  current.value = null
  importOpen.value = false
  Object.assign(form, blank())
  approved.value = false
  if (preview.value) URL.revokeObjectURL(preview.value)
  preview.value = ''
}
function selectImage(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  if (
    !['image/png', 'image/jpeg', 'image/webp'].includes(file.type) ||
    file.size > 5 * 1024 * 1024
  ) {
    error.value = '请选择 5 MB 以内的 PNG、JPEG 或 WebP 图片。'
    return
  }
  if (preview.value) URL.revokeObjectURL(preview.value)
  preview.value = URL.createObjectURL(file)
  error.value = ''
}
async function submit() {
  if (!form.title.trim() || !form.text.trim() || !approved.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const source = await api.createSource({
      title: form.title.trim(),
      text: form.text.trim(),
      company: form.company.trim(),
      role: form.role,
      experience: form.experience,
      date: form.date,
      internship: form.internship === 'unknown' ? null : form.internship === 'yes',
      questionIds: [],
      status: '待审核',
      kind: '本机录入',
    })
    await store.refresh()
    importOpen.value = false
    Object.assign(form, blank())
    approved.value = false
    if (preview.value) URL.revokeObjectURL(preview.value)
    preview.value = ''
    await router.replace({ query: { source: source.id } })
    store.notify('已保存至本机，等待人工确认')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    busy.value = false
  }
}
async function confirmSource() {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const source = { ...current.value, status: '已入库' as const }
    await api.updateSource(source)
    await store.refresh()
    current.value = source
    store.notify('资料已确认入库')
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
async function remove() {
  if (!current.value || busy.value) return
  busy.value = true
  try {
    await api.deleteSource(current.value.id)
    await store.refresh()
    deleting.value = false
    busy.value = false
    close()
    store.notify('本机资料已删除，标准题保留')
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
onBeforeUnmount(() => {
  if (preview.value) URL.revokeObjectURL(preview.value)
})
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <div class="eyebrow">SOURCE LIBRARY</div>
        <h1>面经资料</h1>
        <p>保留每个问题的来处，也保留真实的面试语境。</p>
      </div>
      <button class="button primary" @click="router.replace({ query: { import: '1' } })">
        <AppIcon name="Plus" />导入面经
      </button>
    </div>
    <div class="material-tools">
      <label class="search-input"
        ><AppIcon name="Search" :size="16" /><input
          v-model="search"
          aria-label="搜索资料"
          placeholder="搜索标题、公司或正文…" /></label
      ><select v-model="status" aria-label="资料处理状态">
        <option value="">全部状态</option>
        <option>待审核</option>
        <option>已入库</option></select
      ><span class="muted text-small">{{ filtered.length }} 份资料</span>
    </div>
    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>标题 / 来源</th>
            <th>公司与岗位</th>
            <th>面试日期</th>
            <th>状态</th>
            <th>可见范围</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="source in visible" :key="source.id">
            <td>
              <button
                class="document-title"
                @click="router.replace({ query: { source: source.id } })"
              >
                <AppIcon name="FileText" :size="18" /><span
                  >{{ source.title
                  }}<small
                    >{{ source.id.startsWith('LOCAL') ? '本机录入' : source.id }} ·
                    {{ source.kind }}</small
                  ></span
                >
              </button>
            </td>
            <td>
              {{ source.company || '未提供' }}<small>{{ source.role }}</small>
            </td>
            <td>{{ source.date || '未提供' }}</td>
            <td>
              <span class="tag" :class="source.status === '已入库' ? 'green' : 'orange'">{{
                source.status
              }}</span>
            </td>
            <td>
              <span class="muted text-small"><AppIcon name="ShieldCheck" :size="13" />仅自己</span>
            </td>
            <td>
              <button
                class="icon-button"
                :aria-label="`查看 ${source.title}`"
                @click="router.replace({ query: { source: source.id } })"
              >
                <AppIcon name="ChevronRight" :size="15" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-if="!visible.length" class="empty-state">
        <AppIcon name="FolderOpen" :size="30" />
        <h2>暂无匹配资料</h2>
      </div>
    </div>
    <div class="pagination">
      <span>共 {{ filtered.length }} 份 · 第 {{ Math.min(page, pages) }} / {{ pages }} 页</span>
      <div>
        <button class="icon-button" aria-label="资料上一页" :disabled="page <= 1" @click="page--">
          <AppIcon name="ChevronLeft" /></button
        ><button
          class="icon-button"
          aria-label="资料下一页"
          :disabled="page >= pages"
          @click="page++"
        >
          <AppIcon name="ChevronRight" />
        </button>
      </div>
    </div>
    <AppDialog :open="importOpen" title="导入面经" wide @close="close"
      ><form @submit.prevent="submit">
        <div class="content-tabs small">
          <button
            type="button"
            :class="{ active: importMode === 'text' }"
            @click="importMode = 'text'"
          >
            粘贴文本</button
          ><button
            type="button"
            :class="{ active: importMode === 'image' }"
            @click="importMode = 'image'"
          >
            图片预览
          </button>
        </div>
        <div v-if="importMode === 'image'" class="image-upload">
          <label
            ><AppIcon name="Upload" :size="25" /><span>选择面经截图</span
            ><small>PNG / JPEG / WebP · 最大 5 MB</small
            ><input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              @change="selectImage" /></label
          ><img v-if="preview" :src="preview" alt="所选面经截图预览" />
          <p class="muted text-small">
            OCR 接口未接入。图片仅作临时预览，不上传或保存；正文由下方录入。
          </p>
        </div>
        <div class="form-grid">
          <label class="field full"
            ><span>面经标题 *</span
            ><input
              v-model="form.title"
              required
              maxlength="120"
              placeholder="例如：某公司 Agent 开发工程师一面复盘" /></label
          ><label class="field full"
            ><span>面经正文 *</span
            ><textarea
              v-model="form.text"
              required
              rows="7"
              maxlength="20000"
              placeholder="记录面试问题、流程与需要保留的上下文…"
            /></label
          ><label class="field"
            ><span>公司（可选）</span
            ><input v-model="form.company" maxlength="80" placeholder="未提供" /></label
          ><label class="field"
            ><span>面试日期（可选）</span><input v-model="form.date" type="date" /></label
          ><label class="field"
            ><span>岗位</span
            ><select v-model="form.role">
              <option>Agent 开发工程师</option>
              <option>后端开发工程师</option>
            </select></label
          ><label class="field"
            ><span>岗位要求经验</span
            ><select v-model="form.experience">
              <option value="">未提供</option>
              <option>1-3 年</option>
              <option>3-5 年</option>
              <option>5 年以上</option>
            </select></label
          ><label class="field"
            ><span>实习属性</span
            ><select v-model="form.internship">
              <option value="unknown">未知</option>
              <option value="yes">实习</option>
              <option value="no">非实习</option>
            </select></label
          >
          <div class="field">
            <span>可见范围</span>
            <p class="muted text-small">
              <AppIcon name="ShieldCheck" :size="14" />仅自己 · 本机存储
            </p>
          </div>
        </div>
        <label class="check-label consent"
          ><input
            v-model="approved"
            type="checkbox"
            required
          />我有权使用这些内容，并同意将正文保存在当前设备。</label
        >
        <p v-if="error" class="error-text">{{ error }}</p>
        <div class="form-actions">
          <button class="button secondary" type="button" :disabled="busy" @click="close">
            取消</button
          ><button class="button primary" type="submit" :disabled="busy || !approved">
            <AppIcon v-if="busy" name="LoaderCircle" class="spin" :size="15" />{{
              busy ? '保存中' : '保存并审核'
            }}
          </button>
        </div>
      </form></AppDialog
    >
    <AppDialog
      :open="!!current && !deleting"
      :title="current?.status === '待审核' ? '审核面经资料' : '来源详情'"
      wide
      @close="close"
      ><template v-if="current"
        ><div class="source-detail">
          <div class="tag-row">
            <span class="tag green">{{ current.kind }}</span
            ><span class="tag">仅自己</span><span class="tag orange">{{ current.status }}</span>
          </div>
          <h2>{{ current.title }}</h2>
          <p class="muted text-small">
            {{ current.company || '公司未提供' }} · {{ current.role }} ·
            {{ current.date || '日期未提供' }}
          </p>
          <p class="source-original">{{ current.text }}</p>
          <div v-if="current.status === '待审核'" class="review-fields">
            <h3>关联现有标准题</h3>
            <p class="muted text-small">自动抽取未接入。以下为人工确认，不会自动生成新题。</p>
            <label v-for="q in store.data.questions" :key="q.id" class="check-label"
              ><input v-model="current.questionIds" type="checkbox" :value="q.id" />{{
                q.title
              }}</label
            >
          </div>
          <div v-else>
            <h3>关联问题 · {{ current.questionIds.length }}</h3>
            <RouterLink
              v-for="id in current.questionIds"
              :key="id"
              :to="`/explore/questions/${id}`"
              class="reference-link"
              >{{ id }} · {{ store.data.questions.find((q) => q.id === id)?.title
              }}<AppIcon name="ArrowRight" :size="14"
            /></RouterLink>
          </div>
          <p v-if="error" class="error-text">{{ error }}</p>
          <div class="form-actions">
            <button class="button danger" :disabled="busy" @click="deleting = true">
              <AppIcon name="Trash2" :size="14" />删除资料</button
            ><button
              v-if="current.status === '待审核'"
              class="button primary"
              :disabled="busy"
              @click="confirmSource"
            >
              {{ busy ? '保存中' : '确认入库' }}
            </button>
          </div>
        </div></template
      ></AppDialog
    >
    <AppDialog :open="deleting" title="删除这份资料？" @close="deleting = false"
      ><p>将删除当前本机资料及其来源关联。标准题本身仍会保留。此操作无法撤销。</p>
      <p v-if="error" class="error-text">{{ error }}</p>
      <div class="form-actions">
        <button class="button secondary" :disabled="busy" @click="deleting = false">取消</button
        ><button class="button danger" :disabled="busy" @click="remove">确认删除</button>
      </div></AppDialog
    >
  </div>
</template>
