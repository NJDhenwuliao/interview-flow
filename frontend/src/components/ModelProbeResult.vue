<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, CircleAlert, LoaderCircle } from 'lucide-vue-next'
import AppDialog from './AppDialog.vue'
const props = defineProps<{ result: { state: 'running' | 'success' | 'error'; message: string } | null }>()
const emit = defineEmits<{ close: [] }>()
const title = computed(() => props.result?.state === 'running' ? '正在测试连接' : props.result?.state === 'success' ? '连接测试成功' : '连接测试失败')
</script>
<template>
  <AppDialog :open="!!result" :title="title" @close="emit('close')">
    <div v-if="result" class="probe-result" :class="result.state" role="status" aria-live="polite">
      <LoaderCircle v-if="result.state === 'running'" class="spinner" :size="38" />
      <CheckCircle2 v-else-if="result.state === 'success'" :size="38" />
      <CircleAlert v-else :size="38" />
      <p>{{ result.message }}</p>
    </div>
    <button class="button primary" @click="emit('close')">{{ result?.state === 'running' ? '收起进度' : '知道了' }}</button>
  </AppDialog>
</template>
<style scoped>
.probe-result{display:flex;align-items:center;gap:18px;padding:22px;border-radius:12px;background:#f1f6f4;margin-bottom:20px;color:#087f70}.probe-result svg{flex-shrink:0}.probe-result p{margin:0;line-height:1.8;overflow-wrap:anywhere}.probe-result.error{background:#fff2ed;color:#a23c27}.probe-result.running{color:#456479}
@media(prefers-reduced-motion:no-preference){.spinner{animation:spin 1s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}}
</style>
