<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import AppIcon from './AppIcon.vue'
import AppDialog from './AppDialog.vue'
import { useAppStore } from '@/stores/app'
import type { Mastery, Question, SourceDocument } from '@/types/domain'
const props = defineProps<{ question: Question; sources: SourceDocument[]; compact?: boolean }>()
const emit = defineEmits<{ ask: [text: string] }>()
const store = useAppStore()
const content = ref<HTMLElement>()
const selected = ref('')
const popup = ref({ x: 0, y: 0 })
const reference = ref(false)
const noteOpen = ref(false)
const note = ref('')
const source = computed(() => props.sources[0])
const expanded = ref(!props.compact)
function captureSelection() {
  const selection = window.getSelection()
  if (
    !selection ||
    selection.isCollapsed ||
    !content.value?.contains(selection.anchorNode) ||
    !content.value?.contains(selection.focusNode)
  ) {
    selected.value = ''
    return
  }
  selected.value = selection.toString().trim().slice(0, 600)
  const rect = selection.getRangeAt(0).getBoundingClientRect()
  popup.value = {
    x: Math.max(12, Math.min(rect.left, innerWidth - 155)),
    y: Math.max(70, Math.min(rect.top - 42, innerHeight - 90)),
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(`${props.question.title}\n\n${props.question.summary}`)
    store.notify('答案已复制')
  } catch {
    store.notify('剪贴板不可用，请选中文本复制')
  }
}
async function mastery(event: Event) {
  try {
    await store.updateStudy(props.question.id, {
      mastery: (event.target as HTMLSelectElement).value as Mastery,
    })
    store.notify('学习自评已保存')
  } catch (e) {
    store.notify(String(e))
  }
}
async function saveNote() {
  try {
    await store.updateStudy(props.question.id, { note: note.value })
    noteOpen.value = false
    store.notify('笔记已保存')
  } catch (e) {
    store.notify(String(e))
  }
}
</script>
<template>
  <div ref="content" class="answer-panel" @mouseup="captureSelection" @keyup="captureSelection">
    <div class="answer-heading">
      <span
        ><AppIcon name="BookOpen" /> <strong>AI 参考答案</strong><span class="tag">v1.2</span
        ><span class="tag orange">待人工复核</span></span
      ><button class="icon-button" title="复制参考答案" aria-label="复制参考答案" @click="copy">
        <AppIcon name="Copy" :size="15" />
      </button>
    </div>
    <div class="answer-summary">
      <div class="mini-heading">简洁口述版 <span>约 60 秒</span></div>
      <p>{{ question.summary }}</p>
    </div>
    <div class="answer-points">
      <h4><AppIcon name="Target" :size="15" />核心考察要点</h4>
      <div class="tag-row">
        <span v-for="point in question.points" :key="point" class="tag">{{ point }}</span>
      </div>
    </div>
    <template v-if="expanded">
      <div class="answer-sections">
        <section v-for="(section, i) in question.sections" :key="section.title">
          <h4>
            <span class="step-number">0{{ i + 1 }}</span
            >{{ section.title }}
          </h4>
          <p>{{ section.body }}</p>
        </section>
      </div>
      <div v-if="question.code" class="code-block">
        <div>
          <span><AppIcon name="Code2" :size="14" />检索指标示例</span><span>Python</span>
        </div>
        <pre><code>{{ question.code }}</code></pre>
      </div>
      <div class="pitfall">
        <AppIcon name="ShieldCheck" :size="17" />
        <div>
          <h4>面试常见误区</h4>
          <p>{{ question.pitfall }}</p>
        </div>
      </div>
      <div class="reference-section">
        <h4><AppIcon name="FileText" :size="15" />技术依据与参考材料</h4>
        <button class="reference-link" @click="reference = true">
          <AppIcon name="FileText" :size="14" />[1] {{ question.topic }} 学习核验记录
          <span>演示资料</span><AppIcon name="ChevronRight" :size="14" />
        </button>
      </div>
      <div v-if="source" class="source-excerpt">
        <div>
          <span
            ><AppIcon name="Link2" :size="14" />关联面经 ·
            {{ sources.length }} 场样本中的代表记录</span
          ><span>{{ source.date }}</span>
        </div>
        <strong>{{ source.id }} · {{ source.title }}</strong>
        <p>“面试围绕项目实践展开，随后讨论了{{ question.title.replace('？', '') }}。”</p>
        <RouterLink :to="{ path: '/materials', query: { source: source.id } }"
          >查看原始记录 <AppIcon name="ArrowRight" :size="13"
        /></RouterLink>
      </div>
    </template>
    <div v-else class="answer-more">
      <button class="button link" @click="expanded = true">
        展开深入解析<AppIcon name="ChevronDown" :size="14" /></button
      ><RouterLink :to="`/explore/questions/${question.id}`" class="button link"
        >专注阅读<AppIcon name="ArrowRight" :size="14"
      /></RouterLink>
    </div>
    <div class="answer-footer">
      <div>
        <button
          class="button link"
          @click="
            note = store.study(question.id).note;
            noteOpen = true
          "
        >
          <AppIcon name="FileText" :size="14" />{{
            store.study(question.id).note ? '编辑笔记' : '添加笔记'
          }}</button
        ><button class="button link" @click="emit('ask', question.title)">
          <AppIcon name="MessageSquareText" :size="14" />深入追问
        </button>
      </div>
      <label class="mastery-select"
        >学习自评<select
          :value="store.study(question.id).mastery"
          aria-label="学习自评"
          @change="mastery"
        >
          <option>未学习</option>
          <option>待复习</option>
          <option>基本掌握</option>
        </select></label
      >
    </div>
  </div>
  <Teleport to="body"
    ><button
      v-if="selected"
      class="selection-popover"
      :style="{ left: popup.x + 'px', top: popup.y + 'px' }"
      @mousedown.prevent
      @click="
        emit('ask', selected);
        selected = ''
      "
    >
      <AppIcon name="Sparkles" :size="15" />提问 AI
    </button></Teleport
  >
  <AppDialog :open="reference" title="参考材料 · 演示资料" @close="reference = false"
    ><div class="reference-document">
      <span class="tag green">{{ question.topic }} · 内部学习记录</span>
      <h2>{{ question.title }}</h2>
      <p>{{ question.summary }}</p>
      <h3>核验范围</h3>
      <p>{{ question.sections[0]?.body }}</p>
      <div class="info-strip">
        <AppIcon name="CircleHelp" />此材料为演示内容，尚未经过独立资料核验，不作为官方技术文档。
      </div>
    </div></AppDialog
  >
  <AppDialog :open="noteOpen" title="我的学习笔记" @close="noteOpen = false"
    ><form @submit.prevent="saveNote">
      <label class="field"
        ><span>{{ question.title }}</span
        ><textarea
          v-model="note"
          rows="7"
          maxlength="5000"
          placeholder="记录你的理解、工程案例和待确认的问题…"
        />
      </label>
      <div class="form-actions">
        <button class="button secondary" type="button" @click="noteOpen = false">取消</button
        ><button class="button primary" type="submit">保存笔记</button>
      </div>
    </form></AppDialog
  >
</template>
