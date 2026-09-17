<script setup lang="ts">
import { RouterLink } from 'vue-router'
</script>
<template>
  <div class="empty-state">
    <span class="eyebrow">404</span>
    <h1>这个页面不存在</h1>
    <RouterLink to="/explore" class="button primary">返回题库学习</RouterLink>
  </div>
</template>
