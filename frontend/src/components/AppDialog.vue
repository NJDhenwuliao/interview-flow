<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch, useId } from 'vue'
import AppIcon from './AppIcon.vue'
const props = defineProps<{ open: boolean; title: string; wide?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
const headingId = useId()
function sync() {
  if (props.open && !dialog.value?.open) dialog.value?.showModal()
  else if (!props.open) dialog.value?.close()
}
watch(() => props.open, sync)
onMounted(sync)
onBeforeUnmount(() => dialog.value?.close())
</script>
<template>
  <dialog
    ref="dialog"
    :class="['app-dialog', { wide }]"
    :aria-labelledby="headingId"
    @cancel.prevent="emit('close')"
    @click="(e) => e.target === dialog && emit('close')"
  >
    <header class="dialog-head">
      <h2 :id="headingId">{{ title }}</h2>
      <button class="icon-button" aria-label="关闭对话框" title="关闭" @click="emit('close')">
        <AppIcon name="X" />
      </button>
    </header>
    <div class="dialog-body"><slot /></div>
  </dialog>
</template>
