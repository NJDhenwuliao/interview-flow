<script setup lang="ts">
import { caseFields, type CaseField, type ExtractedCase, type ExtractionResult } from '@/services/extractionApi'
import { onMounted, ref } from 'vue'
import { libraryApi, type Term } from '@/services/libraryApi'
const result = defineModel<ExtractionResult>({ required: true })
defineProps<{ disabled: boolean }>()
const terms = ref<Term[]>([])
onMounted(async () => { try { terms.value = await libraryApi.terms() } catch { /* Free-text review remains usable. */ } })
const labels: Record<CaseField, string> = {
  company: '公司', role: '岗位', employment: '用工类型（internship / regular）', recruitment: '招聘类型',
  candidate_experience: '候选人实际经验', required_experience: '岗位要求经验', salary: '薪资原始表述（保留期望/招聘/offer语义）',
}
function addCase() {
  const item = Object.fromEntries(caseFields.map(k => [k, { value: null, evidence: '' }])) as Record<CaseField, { value: string | null; evidence: string }>
  result.value.cases.push({ ...item, rounds: [] } as ExtractedCase)
}
function valueChanged(field: { value: string | null; evidence: string }) {
  if (!field.value?.trim()) { field.value = null; field.evidence = '' }
}
</script>
<template>
  <fieldset :disabled="disabled" class="editor">
    <datalist id="review-company-terms"><option v-for="t in terms.filter(t => t.kind === 'company')" :key="t.id" :value="t.name" /></datalist>
    <datalist id="review-role-terms"><option v-for="t in terms.filter(t => t.kind === 'role')" :key="t.id" :value="t.name" /></datalist>
    <label class="check-label"><input v-model="result.is_interview" type="checkbox" />原文包含可整理的面经</label>
    <label class="field"><span>识别说明</span><textarea v-model="result.reason" maxlength="1000" rows="2" /></label>
    <p class="muted text-small">未知字段留空。证据必须从原文连续复制；证据存在不代表事实一定正确，请逐项核对。非面经请移除经历后拒绝。</p>
    <section v-for="(item, ci) in result.cases" :key="ci" class="review-case">
      <div class="section-heading"><h3>面试经历 {{ ci + 1 }}</h3><button type="button" class="button danger compact" @click="result.cases.splice(ci, 1)">移除经历</button></div>
      <details><summary>公司、岗位与其他分类信息</summary>
        <div v-for="key in caseFields" :key="key" class="evidence-field">
          <label class="field"><span>{{ labels[key] }}</span><input v-model="item[key].value" :list="key === 'company' ? 'review-company-terms' : key === 'role' ? 'review-role-terms' : undefined" maxlength="500" placeholder="未知则留空；公司/岗位可选已有私人标签" @change="valueChanged(item[key])" /></label>
          <label class="field"><span>原文证据</span><textarea v-model="item[key].evidence" maxlength="2000" rows="2" :disabled="disabled || !item[key].value" /></label>
        </div>
      </details>
      <section v-for="(round, ri) in item.rounds" :key="ri" class="review-round">
        <div class="section-heading"><h4>轮次 {{ ri + 1 }}</h4><button type="button" class="button danger compact" @click="item.rounds.splice(ri, 1)">移除轮次</button></div>
        <div class="evidence-field">
          <label class="field"><span>轮次名称</span><input v-model="round.label.value" maxlength="500" @change="valueChanged(round.label)" /></label>
          <label class="field"><span>名称证据</span><textarea v-model="round.label.evidence" maxlength="2000" rows="2" :disabled="disabled || !round.label.value" /></label>
          <label class="field"><span>面试时间原文（不确定则留空）</span><input v-model="round.interview_date.value" maxlength="500" @change="valueChanged(round.interview_date)" /></label>
          <label class="field"><span>时间证据</span><textarea v-model="round.interview_date.evidence" maxlength="2000" rows="2" :disabled="disabled || !round.interview_date.value" /></label>
        </div>
        <article v-for="(question, qi) in round.questions" :key="qi" class="review-question">
          <label class="field"><span>问题 {{ qi + 1 }}</span><textarea v-model="question.text" maxlength="2000" rows="3" /></label>
          <label class="field"><span>问题在原文中的连续证据</span><textarea v-model="question.evidence" maxlength="3000" rows="3" /></label>
          <div class="evidence-field">
            <label class="field"><span>提问来源</span><select v-model="question.origin"><option value="directly_asked">真实被问</option><option value="author_suggestion">作者推荐</option><option value="hearsay">转述</option><option value="uncertain">不确定</option></select></label>
            <label class="field"><span>题型</span><select v-model="question.kind"><option value="concept">概念原理</option><option value="scenario">场景题</option><option value="coding">编程算法</option><option value="system_design">系统设计</option><option value="behavioral">行为问题</option></select></label>
          </div>
          <button class="button danger compact" type="button" @click="round.questions.splice(qi, 1)">移除问题</button>
        </article>
        <button class="button secondary" type="button" :disabled="round.questions.length >= 50" @click="round.questions.push({ text: '', evidence: '', kind: 'concept', origin: 'uncertain' })">添加问题</button>
      </section>
      <button class="button secondary" type="button" :disabled="item.rounds.length >= 10" @click="item.rounds.push({ label: { value: null, evidence: '' }, interview_date: { value: null, evidence: '' }, questions: [] })">添加轮次</button>
    </section>
    <button class="button secondary" type="button" :disabled="!result.is_interview || result.cases.length >= 5" @click="addCase">添加面试经历</button>
  </fieldset>
</template>
<style scoped>
.editor { border: 0; padding: 0; margin: 0; min-width: 0; }.field { margin: 12px 0; }
.review-case { border-top: 2px solid var(--line); margin: 24px 0; padding-top: 12px; }.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.evidence-field { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }.review-round { margin: 18px 0; padding: 16px; border: 1px solid var(--line); border-radius: 10px; }
.review-question { padding: 14px; margin: 16px 0; background: var(--soft); border-radius: 8px; }summary { cursor: pointer; padding: 12px 0; color: var(--primary); }
@media(max-width:650px) { .evidence-field { grid-template-columns: 1fr; }.review-round { padding: 8px; } }
</style>
