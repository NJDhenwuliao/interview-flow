<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
import AnswerPanel from '@/components/AnswerPanel.vue'
import AssistantPanel from '@/components/AssistantPanel.vue'
import { useAppStore } from '@/stores/app'
const store = useAppStore()
const route = useRoute()
const question = computed(() => store.data.questions.find((q) => q.id === route.params.id))
const sources = computed(() =>
  store.data.sources.filter(
    (s) => s.status === '已入库' && s.questionIds.includes(String(route.params.id)),
  ),
)
const assistantOpen = ref(false)
const selection = ref('')
const answerOpen = ref(true)
function ask(text: string) {
  selection.value = text
  assistantOpen.value = true
}
watch(
  () => route.params.id,
  () => {
    assistantOpen.value = false
    answerOpen.value = true
  },
)
</script>
<template>
  <div v-if="question" :class="['reader-page', { 'assistant-visible': assistantOpen }]">
    <div class="reader-toolbar">
      <RouterLink :to="{ path: '/explore', query: route.query }" class="button link"
        ><AppIcon name="ArrowLeft" :size="15" />返回题库</RouterLink
      ><span class="tag green">{{ question.topic }} / {{ question.tags[0] }}</span>
      <div class="reader-toolbar-actions">
        <button class="button secondary compact" @click="ask(question.title)">
          <AppIcon name="Sparkles" :size="14" />AI 深入追问</button
        ><button
          :class="['icon-button', { 'is-favorite': store.study(question.id).favorite }]"
          title="收藏题目"
          aria-label="收藏当前题目"
          @click="store.toggleFavorite(question.id)"
        >
          <AppIcon name="Bookmark" :size="17" />
        </button>
      </div>
    </div>
    <div class="reader-layout">
      <aside class="question-outline">
        <div class="outline-header">
          题库与考点列表 <span>{{ store.data.questions.length }}</span>
        </div>
        <RouterLink
          v-for="q in store.data.questions"
          :key="q.id"
          :to="{ path: `/explore/questions/${q.id}`, query: route.query }"
          :class="['outline-item', { active: question.id === q.id }]"
          ><div>
            <span>{{ q.id }}</span
            ><span>{{ q.topic }}</span>
          </div>
          <h3>{{ q.title }}</h3>
          <small>{{ q.tags.join(' · ') }}</small></RouterLink
        >
      </aside>
      <div class="reader-main">
        <section class="reader-question">
          <div class="tag-row">
            <span class="question-id">{{ question.id }}</span
            ><span class="tag green">{{ question.topic }}</span
            ><span class="tag orange">{{ question.difficulty }}</span
            ><span class="muted text-small">{{ sources.length }} 场关联面经</span>
          </div>
          <h1>{{ question.title }}</h1>
          <p>{{ question.points.join(' · ') }}</p>
          <div class="reader-question-actions">
            <button class="button subtle compact" @click="answerOpen = !answerOpen">
              <AppIcon :name="answerOpen ? 'ChevronUp' : 'ChevronDown'" :size="14" />{{
                answerOpen ? '收起参考答案' : '展开参考答案'
              }}</button
            ><RouterLink
              :to="{ path: '/interviews/new', query: { question: question.id } }"
              class="button primary compact"
              ><AppIcon name="Play" :size="13" />发起练习</RouterLink
            >
          </div>
        </section>
        <AnswerPanel
          v-if="answerOpen"
          :key="question.id"
          :question="question"
          :sources="sources"
          @ask="ask"
        />
        <section class="follow-up">
          <span class="eyebrow">NEXT QUESTION</span>
          <h3>进一步思考</h3>
          <p>{{ question.followUp }}</p>
          <button class="button link" @click="ask(question.followUp)">
            和 AI 讨论这个问题<AppIcon name="ArrowRight" :size="14" />
          </button>
        </section>
      </div>
      <AssistantPanel
        v-if="assistantOpen"
        :key="question.id"
        :question="question"
        :selection="selection"
        @close="assistantOpen = false"
      />
    </div>
  </div>
  <div v-else class="empty-state">
    <AppIcon name="FileText" :size="32" />
    <h2>题目不存在</h2>
    <RouterLink to="/explore" class="button primary">返回题库</RouterLink>
  </div>
</template>
