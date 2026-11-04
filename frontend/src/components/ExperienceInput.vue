<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
const props = defineProps<{ modelValue: number | null; label: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: number | null]; edited: [] }>()
const id = useId()
const unit = ref<'year' | 'month'>('year')
const text = ref('')
const input = ref<HTMLInputElement>()
const error = ref('')
const factor = computed(() => unit.value === 'year' ? 12 : 1)
function display() { text.value = props.modelValue === null ? '' : String(Number((props.modelValue / factor.value).toFixed(8))) }
watch(() => props.modelValue, () => {
  if (text.value === '' && props.modelValue === null) return
  if (props.modelValue !== null && Math.abs(Number(text.value) * factor.value - props.modelValue) < 0.000001) return
  display()
}, { immediate: true })
function update(event: Event) {
  text.value = (event.target as HTMLInputElement).value
  const months = Number(text.value) * factor.value
  error.value = input.value?.validity.badInput ? '请输入有效的经验时长。' : !text.value ? '' :
    !Number.isFinite(months) || months < 0 || months > 600 ? '请输入 0–50 年或 0–600 月。' :
    Math.abs(months - Math.round(months)) > 0.000001 ? '请填写可换算为整月的时长，例如 1.5 年。' : ''
  input.value?.setCustomValidity(error.value)
  if (!error.value) emit('update:modelValue', text.value === '' ? null : Math.round(months))
  emit('edited')
}
function switchUnit(event: Event) {
  const element = event.target as HTMLSelectElement
  if (error.value) { element.value = unit.value; input.value?.reportValidity(); return }
  unit.value = element.value as 'year' | 'month'
  display()
}
</script>
<template>
  <div class="field experience-field">
    <label :for="id">{{ label }}</label>
    <div class="duration-input">
      <input :id="id" ref="input" :value="text" type="number" min="0" :max="unit === 'year' ? 50 : 600" step="any" placeholder="未知留空" :aria-invalid="!!error" :aria-describedby="`${id}-hint`" @input="update" />
      <select :value="unit" :aria-label="`${label}单位`" @change="switchUnit"><option value="year">年</option><option value="month">月</option></select>
    </div>
    <small :id="`${id}-hint`" :class="{ 'error-text': error }">{{ error || (modelValue === null ? '留空表示未知，0 表示无经验' : unit === 'year' ? `相当于 ${modelValue} 个月` : `相当于 ${Number((modelValue / 12).toFixed(2))} 年`) }}</small>
  </div>
</template>
<style scoped>
.experience-field{display:grid;gap:9px}.experience-field>label{font-size:13px;font-weight:600}.duration-input{display:flex;border:1px solid var(--line);border-radius:9px;background:white;overflow:hidden}.duration-input:focus-within{border-color:var(--primary);box-shadow:0 0 0 3px #39756712}.duration-input input{min-width:0;width:100%;border:0;border-radius:0;box-shadow:none;background:transparent}.duration-input select{flex:0 0 78px;width:78px;border:0;border-left:1px solid var(--line);border-radius:0;background:#f5f8f6;box-shadow:none}.experience-field small{font-size:11px;color:var(--muted)}
</style>
