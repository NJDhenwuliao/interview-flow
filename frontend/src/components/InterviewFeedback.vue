<script setup lang="ts">
import { dimensions, type Assessment, type TrainingEvaluation } from '@/services/interviewApi'
import AnswerMarkdown from './AnswerMarkdown.vue'
defineProps<{ assessments: Assessment[]; body?: string | null; evaluation?: TrainingEvaluation }>()
const basisLabels: Record<string,string> = { model_knowledge: '依据模型知识', reference: '参考资料辅助', answer_text: '依据你的回答' }
</script>
<template>
  <section v-if="evaluation?.score_scale === 10 && evaluation.overall_score != null" class="overall-feedback" :class="{ 'needs-practice': evaluation.overall_score < 8 }" aria-label="综合评价">
    <div class="overall-heading"><div><small>本次回答 · 综合评价</small><h3>{{ evaluation.overall_score }}<span> / 10</span></h3></div><span class="tag" :class="evaluation.overall_score >= 8 ? 'green' : 'orange'">{{ evaluation.overall_score >= 8 ? '核心内容已掌握，继续巩固' : '还有提升空间，下面一起改进' }}</span></div>
    <p>{{ evaluation.overall_rationale }}</p><small class="muted">综合分由AI结合准确性、核心覆盖与解释深度判断；分项分数供定位问题，不是机械平均。AI判断未经人工校准。</small>
  </section>
  <div class="assessment-grid"><article v-for="a in assessments" :key="a.id" class="assessment" :id="'assessment-'+a.id"><div class="score-title"><strong>{{ dimensions[a.dimension] || a.dimension }}</strong><span class="tag" :class="{ green: a.score !== null }">{{ a.state === 'scored' ? `${a.score} / ${a.score_scale || evaluation?.score_scale || 4}` : a.state === 'not_applicable' ? '不适用' : '暂无法判断' }}</span></div><p>{{ a.rationale }}</p><div class="basis-row"><small v-if="a.basis && basisLabels[a.basis]" class="basis-label">{{ basisLabels[a.basis] }}</small><small class="muted">不确定性：{{ a.uncertainty === 'low' ? '较低' : a.uncertainty === 'medium' ? '中等' : a.uncertainty === 'high' ? '较高' : '未知' }}</small></div>
    <details v-if="a.answer_evidence?.length || a.references?.length"><summary>查看回答证据与技术依据</summary><div v-for="(e, i) in a.answer_evidence" :key="i"><blockquote v-if="e.kind === 'quote'">{{ e.quote }}</blockquote><p v-else class="muted">遗漏判断基于本次完整回答，不是回答引文。</p></div><div v-for="r in a.references" :key="r.label" class="reference"><strong>{{ r.label }} · 固定参考版本</strong><pre>{{ r.body }}</pre></div></details>
  </article></div>
  <section v-if="evaluation?.shortcomings?.length" class="coaching-feedback" aria-label="具体不足与改进">
    <h3>这次回答可以怎样改进</h3><article v-for="(gap, i) in evaluation.shortcomings" :key="i" class="coaching-gap">
      <h4>{{ i+1 }}. {{ gap.issue }}</h4><p><strong>为什么需要改进：</strong>{{ gap.why }}</p><p><strong>具体改法：</strong>{{ gap.improvement }}</p>
    </article>
  </section>
  <section v-if="evaluation?.improved_answer" class="improved-answer" aria-label="改进后的面试答案">
    <h3>改进后的面试答案</h3><p class="muted">结合本题与当前回答的改进示例，可以对照理解后用自己的话再答一次。</p>
    <AnswerMarkdown :source="evaluation.improved_answer" />
  </section>
</template>
<style scoped>
.overall-feedback{padding:22px 24px;border:1px solid #bcdcc9;background:#eff8f2;border-radius:12px;margin:22px 0 16px}.overall-feedback.needs-practice{background:#fffbf1;border-color:#ead9af}.overall-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}.overall-heading small{color:#537363}.overall-heading h3{font-size:34px;margin:6px 0;color:#1e6b4d}.overall-heading h3 span{font-size:16px;color:#718476;font-weight:400}.overall-feedback p{line-height:1.85;white-space:pre-wrap}.basis-row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.basis-label{color:#3e775f;background:#e9f2ec;padding:3px 7px;border-radius:4px}.coaching-feedback,.improved-answer{padding:22px 24px;border:1px solid #dce8df;border-radius:12px;margin:20px 0;background:#fff}.coaching-feedback>h3,.improved-answer>h3{font-size:18px;margin:0 0 14px;color:#245f47}.coaching-gap{border-top:1px solid #e8ede9;padding-top:12px;margin-top:16px}.coaching-gap h4{font-size:15px;margin:4px 0 10px}.coaching-gap p{line-height:1.85;white-space:pre-wrap;overflow-wrap:anywhere}.improved-answer{background:#f7fbf8}.improved-answer>.muted{font-size:13px;margin-bottom:16px}
.assessment-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:18px 0}.assessment{padding:18px;background:#f7f9f7;border-radius:10px;border:1px solid #e7eee9}.score-title{display:flex;align-items:center;justify-content:space-between;gap:12px}.assessment p{line-height:1.8;overflow-wrap:anywhere}.assessment details{margin-top:16px}.assessment summary{cursor:pointer;font-size:13px;color:#397c58}.assessment blockquote{margin:12px 0;padding:10px;border-left:3px solid #8dbba0;white-space:pre-wrap;overflow-wrap:anywhere}.reference{margin-top:16px}.reference pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;font-size:13px;line-height:1.8}@media(max-width:600px){.assessment-grid{grid-template-columns:1fr}}
</style>
