<script setup lang="ts">
import { RouterLink, useRoute } from 'vue-router'
import AppIcon from '@/components/AppIcon.vue'
const route = useRoute()
</script>
<template><div class="page"><div class="empty-state"><AppIcon name="Layers" :size="36" /><h1>{{ route.meta.title }}尚未接入</h1><p>当前真实环境支持账号和文本面经管理。这里不会展示演示题库或伪造 AI 结果。</p><RouterLink class="button primary" to="/materials">前往我的面经</RouterLink></div></div></template>
