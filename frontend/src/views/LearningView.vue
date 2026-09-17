<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { useAppStore } from '@/stores/app'
import AppIcon from '@/components/AppIcon.vue'
import { topics } from '@/data/fixtures'
const store = useAppStore()
const tab = ref('review')
const rows = computed(() =>
  store.data.questions.filter((q) =>
    tab.value === 'favorites'
      ? store.study(q.id).favorite
      : tab.value === 'notes'
        ? !!store.study(q.id).note
        : store.study(q.id).mastery === '待复习',
  ),
)
const evidence = computed(() =>
  topics.map((topic) => ({
    topic,
    total: store.data.questions.filter((q) => q.topic === topic).length,
    mastered: store.data.questions.filter(
      (q) => q.topic === topic && store.study(q.id).mastery === '基本掌握',
    ).length,
    turns: store.data.sessions
      .flatMap((s) => s.turns)
      .filter((t) => store.data.questions.find((q) => q.id === t.questionId)?.topic === topic)
      .length,
  })),
)
</script>
<template>
  <div class="page">
    <div class="page-title">
      <div>
        <div class="eyebrow">LEARNING JOURNAL</div>
        <h1>让每次练习，都有迹可循</h1>
        <p>学习自评与面试记录分开保存，掌握情况由你持续校准。</p>
      </div>
      <RouterLink to="/explore" class="button primary"
        >继续学习<AppIcon name="ArrowRight" :size="15"
      /></RouterLink>
    </div>
    <div class="learning-overview">
      <h2>知识点积累</h2>
      <div class="knowledge-grid">
        <div v-for="item in evidence" :key="item.topic" class="knowledge-item">
          <div>
            <strong>{{ item.topic }}</strong
            ><span>{{ item.mastered }}/{{ item.total }}</span>
          </div>
          <div class="bar-track">
            <i :style="{ width: (item.mastered / item.total) * 100 + '%' }" />
          </div>
          <small>自评基本掌握 · {{ item.turns }} 条练习回答</small>
        </div>
      </div>
    </div>
    <div class="content-tabs">
      <button :class="{ active: tab === 'review' }" @click="tab = 'review'">
        待复习 <span>{{ store.reviewCount }}</span></button
      ><button :class="{ active: tab === 'favorites' }" @click="tab = 'favorites'">
        我的收藏 <span>{{ store.favoriteCount }}</span></button
      ><button :class="{ active: tab === 'notes' }" @click="tab = 'notes'">学习笔记</button>
    </div>
    <div class="learning-list">
      <article v-for="q in rows" :key="q.id" class="learning-row">
        <div>
          <span class="tag green">{{ q.topic }}</span
          ><RouterLink :to="`/explore/questions/${q.id}`"
            ><h3>{{ q.title }}</h3></RouterLink
          >
          <p v-if="tab === 'notes'" class="note-preview">{{ store.study(q.id).note }}</p>
          <small v-else>{{ store.study(q.id).mastery }} · 学习自评</small>
        </div>
        <RouterLink :to="`/explore/questions/${q.id}`" class="button secondary"
          >{{ tab === 'notes' ? '查看笔记' : '开始复习' }}<AppIcon name="ArrowRight" :size="14"
        /></RouterLink>
      </article>
      <div v-if="!rows.length" class="empty-state">
        <AppIcon name="Bookmark" :size="30" />
        <h2>这里还没有记录</h2>
        <RouterLink to="/explore" class="button secondary">前往题库</RouterLink>
      </div>
    </div>
  </div>
</template>
