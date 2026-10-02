<script setup lang="ts">
import { dimensions, type Assessment } from '@/services/interviewApi'
defineProps<{ assessments: Assessment[]; body?: string | null }>()
</script>
<template>
  <div class="assessment-grid"><article v-for="a in assessments" :key="a.id" class="assessment" :id="'assessment-'+a.id"><div class="score-title"><strong>{{ dimensions[a.dimension] || a.dimension }}</strong><span class="tag" :class="{ green: a.score !== null }">{{ a.state === 'scored' ? `${a.score} / 4` : a.state === 'not_applicable' ? '不适用' : '证据不足' }}</span></div><p>{{ a.rationale }}</p><small class="muted">不确定性：{{ a.uncertainty === 'low' ? '较低' : a.uncertainty === 'medium' ? '中等' : a.uncertainty === 'high' ? '较高' : '未知' }}</small>
    <details v-if="a.answer_evidence?.length || a.references?.length"><summary>查看回答证据与技术依据</summary><div v-for="(e, i) in a.answer_evidence" :key="i"><blockquote v-if="e.kind === 'quote'">{{ e.quote }}</blockquote><p v-else class="muted">遗漏判断基于本次完整回答，不是回答引文。</p></div><div v-for="r in a.references" :key="r.label" class="reference"><strong>{{ r.label }} · 固定参考版本</strong><pre>{{ r.body }}</pre></div></details>
  </article></div>
</template>
<style scoped>
.assessment-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:18px 0}.assessment{padding:18px;background:#f7f9f7;border-radius:10px;border:1px solid #e7eee9}.score-title{display:flex;align-items:center;justify-content:space-between;gap:12px}.assessment p{line-height:1.8;overflow-wrap:anywhere}.assessment details{margin-top:16px}.assessment summary{cursor:pointer;font-size:13px;color:#397c58}.assessment blockquote{margin:12px 0;padding:10px;border-left:3px solid #8dbba0;white-space:pre-wrap;overflow-wrap:anywhere}.reference{margin-top:16px}.reference pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;font-size:13px;line-height:1.8}@media(max-width:600px){.assessment-grid{grid-template-columns:1fr}}
</style>
