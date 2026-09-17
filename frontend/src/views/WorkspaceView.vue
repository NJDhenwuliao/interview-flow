<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { useAppStore } from '@/stores/app'
import AppIcon from '@/components/AppIcon.vue'
const store = useAppStore()
const active = computed(() => store.data.sessions.find((s) => s.status === '进行中'))
const review = computed(() =>
  store.data.questions.filter((q) => store.study(q.id).mastery === '待复习'),
)
const mastered = computed(
  () => Object.values(store.data.study).filter((s) => s.mastery === '基本掌握').length,
)
</script>
<template>
  <div class="page dashboard-page">
    <div class="page-title">
      <div>
        <div class="eyebrow">YOUR WORKSPACE</div>
        <h1>今天，从一个好问题开始</h1>
        <p>林同学，继续把知识变成可以清楚表达的答案。</p>
      </div>
      <span class="tag green"><AppIcon name="Target" :size="13" />Agent 开发工程师</span>
    </div>
    <section class="continue-section">
      <div>
        <span class="eyebrow">{{ active ? '进行中的面试' : '继续积累' }}</span>
        <h2>{{ active ? active.role : 'RAG 评测：从检索命中到有据可依' }}</h2>
        <p>
          {{
            active
              ? `${active.company || '不限公司'} · 已完成 ${active.turns.length} / ${active.questionIds.length} 道题`
              : '检索得对，还要回答得有依据。'
          }}
        </p>
      </div>
      <RouterLink
        :to="active ? `/interviews/${active.id}` : '/explore/questions/Q-101'"
        class="button primary"
        >{{ active ? '继续面试' : '继续学习' }}<AppIcon name="ArrowRight" :size="15"
      /></RouterLink>
    </section>
    <div class="stats-band">
      <div>
        <span>可学习题目</span><strong>{{ store.data.questions.length }}<small>道</small></strong>
      </div>
      <div>
        <span>我的收藏</span><strong>{{ store.favoriteCount }}<small>道</small></strong>
      </div>
      <div>
        <span>自评基本掌握</span><strong>{{ mastered }}<small>道</small></strong>
      </div>
      <div>
        <span>面试练习</span><strong>{{ store.data.sessions.length }}<small>次</small></strong>
      </div>
    </div>
    <div class="workspace-columns">
      <section>
        <div class="section-title">
          <h2>待复习</h2>
          <RouterLink to="/learning">查看全部<AppIcon name="ChevronRight" :size="13" /></RouterLink>
        </div>
        <RouterLink
          v-for="q in review"
          :key="q.id"
          :to="`/explore/questions/${q.id}`"
          class="task-row"
          ><span class="task-icon"><AppIcon name="BookOpen" /></span>
          <div>
            <h3>{{ q.title }}</h3>
            <small>{{ q.topic }} · 来自学习自评</small>
          </div>
          <AppIcon name="ArrowRight" :size="16"
        /></RouterLink>
        <p v-if="!review.length" class="muted">暂时没有待复习题目。</p>
      </section>
      <section>
        <div class="section-title">
          <h2>最近面试</h2>
          <RouterLink to="/interviews"
            >查看全部<AppIcon name="ChevronRight" :size="13"
          /></RouterLink>
        </div>
        <RouterLink
          v-for="s in store.data.sessions.slice(0, 3)"
          :key="s.id"
          :to="`/interviews/${s.id}`"
          class="task-row"
          ><span class="task-icon blue"><AppIcon name="UsersRound" /></span>
          <div>
            <h3>{{ s.role }}</h3>
            <small>{{ s.createdAt.slice(0, 10) }} · {{ s.status }}</small>
          </div>
          <AppIcon name="ChevronRight" :size="16"
        /></RouterLink>
        <div v-if="!store.data.sessions.length" class="small-empty">
          <AppIcon name="UsersRound" :size="30" />
          <h3>还没有面试记录</h3>
          <RouterLink to="/interviews/new" class="button secondary">开始第一场练习</RouterLink>
        </div>
      </section>
    </div>
    <section class="workspace-bottom">
      <AppIcon name="FolderOpen" :size="23" />
      <div>
        <h3>我的面经资料</h3>
        <p>
          {{ store.data.sources.filter((s) => s.status === '待审核').length }} 份待审核 ·
          {{ store.data.sources.filter((s) => s.status === '已入库').length }} 份已入库
        </p>
      </div>
      <RouterLink to="/materials" class="button secondary"
        >管理资料<AppIcon name="ArrowRight" :size="14"
      /></RouterLink>
    </section>
  </div>
</template>
