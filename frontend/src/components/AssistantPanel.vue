<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { api, isMock } from '@/services/api'
import type { ChatMessage, Question } from '@/types/domain'
const props = defineProps<{ question: Question; selection: string }>()
const emit = defineEmits<{ close: [] }>()
const messages = ref<ChatMessage[]>([])
const input = ref('')
const busy = ref(false)
const error = ref('')
const conversation = ref<HTMLElement>()
let controller: AbortController | undefined
async function send() {
  const message = input.value.trim()
  if (!message || busy.value) return
  input.value = ''
  error.value = ''
  busy.value = true
  messages.value.push({ role: 'user', text: message })
  controller = new AbortController()
  const signal = controller.signal
  try {
    const text = await api.ask(
      { questionId: props.question.id, selection: props.selection, message },
      signal,
    )
    messages.value.push({ role: 'assistant', text })
  } catch (e) {
    if (!(e instanceof DOMException && e.name === 'AbortError')) {
      error.value = e instanceof Error ? e.message : '回答失败'
      input.value = message
    } else error.value = '已停止生成'
  } finally {
    busy.value = false
    await nextTick()
    conversation.value?.scrollTo({ top: conversation.value.scrollHeight, behavior: 'smooth' })
  }
}
watch(
  () => props.question.id,
  () => {
    controller?.abort()
    messages.value = []
    input.value = ''
    error.value = ''
  },
)
watch(
  () => props.selection,
  (selection) => {
    input.value = selection ? `请解释「${selection.slice(0, 160)}」` : ''
  },
  { immediate: true },
)
onBeforeUnmount(() => controller?.abort())
</script>
<template>
  <aside class="assistant-panel" aria-label="AI 选词问答">
    <header class="assistant-head">
      <span class="assistant-symbol"><AppIcon name="Sparkles" :size="17" /></span>
      <div>
        <strong>AI 学习助手</strong
        ><small>{{ isMock ? '预设演示 · 未连接模型' : '当前模型' }}</small>
      </div>
      <button
        class="icon-button"
        aria-label="关闭 AI 问答"
        title="关闭 AI 问答"
        @click="emit('close')"
      >
        <AppIcon name="PanelRightClose" />
      </button>
    </header>
    <div class="assistant-context">
      <span class="mini-heading"
        >当前上下文 <span>{{ question.id }}</span></span
      >
      <p>{{ selection || question.title }}</p>
    </div>
    <div ref="conversation" class="conversation" aria-live="polite">
      <div v-if="!messages.length" class="assistant-empty">
        <span class="assistant-spark"><AppIcon name="Sparkles" :size="25" /></span>
        <h3>{{ question.topic }} · 深入理解</h3>
        <p>{{ question.followUp }}</p>
      </div>
      <div
        v-for="(message, index) in messages"
        :key="index"
        :class="['chat-message', message.role]"
      >
        <div v-if="message.role === 'assistant'" class="chat-label">
          <AppIcon name="Sparkles" :size="13" />学习助手
        </div>
        <p>{{ message.text }}</p>
      </div>
      <div v-if="busy" class="chat-loading" role="status">
        <AppIcon name="LoaderCircle" class="spin" :size="15" />正在整理回答…
      </div>
      <p v-if="error" class="error-text">{{ error }}</p>
    </div>
    <form class="assistant-compose" @submit.prevent="send">
      <textarea
        v-model="input"
        aria-label="向 AI 提问"
        placeholder="继续追问这个知识点…"
        rows="3"
        maxlength="2000"
      />
      <div>
        <span><AppIcon name="Link2" :size="13" />已关联当前题目</span
        ><button
          v-if="busy"
          type="button"
          class="button secondary compact"
          @click="controller?.abort()"
        >
          <AppIcon name="Square" :size="12" />停止</button
        ><button v-else class="button primary compact" :disabled="!input.trim()" type="submit">
          <AppIcon name="Send" :size="14" />发送
        </button>
      </div>
    </form>
  </aside>
</template>
