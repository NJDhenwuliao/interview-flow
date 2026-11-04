<script setup lang="ts">
import { ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
const date = defineModel<string | null>({ default: null })
const valid = defineModel<boolean>('valid', { default: true })
const days = ref('0'), custom = ref(2)
function update() {
  const count = days.value === 'custom' ? custom.value : Number(days.value)
  valid.value = Number.isInteger(count) && (count === 0 && days.value === '0' || count >= 1 && count <= 365)
  if (!valid.value || count === 0) { date.value = null; return }
  const timezone = useAuthStore().user?.timezone || 'Asia/Shanghai'
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: timezone, year:'numeric', month:'2-digit', day:'2-digit' }).formatToParts(new Date())
  const part = (kind:string) => parts.find(p => p.type===kind)!.value
  const day = new Date(Date.UTC(Number(part('year')), Number(part('month'))-1, Number(part('day'))+count))
  date.value = day.toISOString().slice(0,10)
}
</script>
<template>
  <div class="review-delay">
    <label class="field"><span>何时复习</span><select v-model="days" @change="update"><option value="0">立即</option><option value="1">一天后</option><option value="3">三天后</option><option value="7">一周后</option><option value="30">一个月后</option><option value="custom">指定天数后</option></select></label>
    <label v-if="days==='custom'" class="field"><span>多少天后</span><input v-model.number="custom" type="number" min="1" max="365" step="1" required @input="update" /></label>
  </div>
</template>
<style scoped>.review-delay{display:flex;gap:14px;flex-wrap:wrap}.field{flex:1;min-width:140px}</style>
