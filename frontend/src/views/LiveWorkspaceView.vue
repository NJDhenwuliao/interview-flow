<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { liveApi, type SourcePage } from '@/services/liveApi'
import { useAuthStore } from '@/stores/auth'
const auth = useAuthStore()
const data = ref<SourcePage | null>(null)
const error = ref('')
async function load() {
  error.value = ''
  try { data.value = await liveApi.sources(1, '') } catch (e) { error.value = e instanceof Error ? e.message : '加载失败' }
}
onMounted(load)
</script>
<template><div class="page dashboard-page">
  <div class="page-title"><div><div class="eyebrow">YOUR WORKSPACE</div><h1>{{ auth.user?.display_name }}，欢迎回来</h1><p>先留住真实的面试经历，再逐步整理成可复用的知识。</p></div><span class="tag green">个人空间 · 仅自己可见</span></div>
  <section class="continue-section"><div><span class="eyebrow">START WITH A REAL EXPERIENCE</span><h2>从原文，到有据可查的问题</h2><p>保存文本原文 → 人工审核题目 → 添加技术参考资料 → 预览证据并生成参考答案。抽取、Embedding 与答案生成分别确认外发和费用。</p></div><RouterLink class="button primary" to="/materials?import=1">录入面经</RouterLink></section>
  <p v-if="error" class="error-text" role="alert">{{ error }} <button class="button secondary" @click="load">重新加载</button></p>
  <p v-else-if="!data" role="status">正在加载资料…</p>
  <template v-else><div class="stats-band"><div><span>已保存资料</span><strong>{{ data.total }}<small>份</small></strong></div><div><span>存储方式</span><strong style="font-size:22px">个人资料库</strong></div></div>
    <div class="section-title"><h2>最近录入</h2><RouterLink to="/materials">查看全部</RouterLink></div>
    <div v-if="!data.items.length" class="empty-state"><h2>还没有面经资料</h2><p>添加第一篇获准使用的材料，开始积累。</p></div>
    <RouterLink v-for="source in data.items.slice(0,5)" :key="source.id" class="reference-link" :to="`/materials?source=${source.id}`">{{ source.title }}<small>版本 {{ source.version_no }}</small></RouterLink>
  </template>
</div></template>
