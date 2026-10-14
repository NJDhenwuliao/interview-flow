<script setup lang="ts">
import { ref, onBeforeUnmount, onMounted } from 'vue'
import { useRoute, RouterLink, onBeforeRouteLeave } from 'vue-router'
import { learningApi, gradeLabels, masteryLabels, type Attempt } from '@/services/learningApi'
import type { Answer } from '@/services/answerApi'
import { useLearningCommand, learningChanged, learningDate } from '@/composables/useLearning'
const aid=String(useRoute().params.attemptId)
const attempt=ref<Attempt>(), answer=ref<Answer>(), localText=ref(''), grade=ref(''), hint=ref('unknown'), assessment=ref('')
const allow=ref(false), loadError=ref('')
const { busy,error,errorCode,run }=useLearningCommand()
let active=true,generation=0,timer:ReturnType<typeof setTimeout>|undefined
async function load() {
  const g=++generation
  try { const a=await learningApi.attempt(aid);if(active&&g===generation){attempt.value=a;answer.value=undefined;loadError.value=''} }
  catch(e){ if(active&&g===generation){loadError.value=String(e);attempt.value=undefined;answer.value=undefined} }
}
async function reveal() {
  if(!attempt.value)return
  const body={row_version:attempt.value.row_version}
  const r=await run([aid,'reveal',body],key=>learningApi.write(`/attempts/${aid}/reveal`,body,key))
  if(r){attempt.value=r.attempt;answer.value=r.answer}
  else if(error.value){answer.value=undefined;await load()}
}
async function complete() {
  if(!attempt.value||!grade.value)return
  const body={ row_version:attempt.value.row_version,task_row_version:attempt.value.task_row_version,
    recall_grade:grade.value,used_hint:hint.value==='unknown'?null:hint.value==='yes',
    allow_without_reference:allow.value,self_assessment:assessment.value||null }
  const r=await run([aid,'complete',body],key=>learningApi.write(`/attempts/${aid}/complete`,body,key))
  if(r){attempt.value=r.attempt;localText.value='';answer.value=undefined;learningChanged(r.learning_revision)}
  else if (['ANSWER_UNAVAILABLE','QUESTION_UNAVAILABLE','REVIEW_CONTEXT_CHANGED','REVIEW_EXPIRED','REVIEW_NOT_ACTIVE'].includes(errorCode.value)) {
    answer.value=undefined;await load()
  }
}
async function validateContext() {
  if(active&&!busy.value&&!document.hidden&&attempt.value) {
    try {
      const latest=await learningApi.attempt(aid)
      if(active && attempt.value) {
        if(!latest.reference_available) {answer.value=undefined;attempt.value.reference_available=false;attempt.value.answer_version_id=null}
        if(latest.context_changed||latest.expired||latest.status!==attempt.value.status) {
          answer.value=undefined;attempt.value=latest
        }
      }
    } catch(e) { if(active){answer.value=undefined;attempt.value=undefined;loadError.value=String(e)} }
  }
  if(active)timer=setTimeout(validateContext,15000)
}
function dirty() { return attempt.value?.status==='active' && !!localText.value }
function leave(e:BeforeUnloadEvent){if(dirty()){e.preventDefault();e.returnValue=''}}
function cleared(){attempt.value=undefined;answer.value=undefined;localText.value=''}
onBeforeRouteLeave(to=>to.path==='/login'||!dirty()||confirm('回忆文字只在本页临时保存，离开将丢弃。继续？'))
onMounted(()=>{void load();timer=setTimeout(validateContext,15000);window.addEventListener('beforeunload',leave);window.addEventListener('interviewflow:unauthorized',cleared)})
onBeforeUnmount(()=>{active=false;generation++;clearTimeout(timer);window.removeEventListener('beforeunload',leave);window.removeEventListener('interviewflow:unauthorized',cleared)})
</script>
<template><div class="page review-page">
  <RouterLink to="/learning" class="back-link">← 学习中心</RouterLink>
  <div class="page-title"><div><div class="eyebrow">THINK FIRST · CHECK AFTER</div><h1>回忆与复习</h1><p>先组织自己的回答，再对照参考。这里不会调用模型。</p></div></div>
  <p v-if="loadError||error" class="error-text" role="alert">{{loadError||error}} <button class="button secondary" @click="load">重新读取上下文</button></p>
  <template v-if="attempt">
    <section class="review-panel"><div class="tag-row"><span class="tag">自报学习记录</span><span class="tag">题目版本已固定</span></div><h2>{{attempt.title}}</h2>
      <template v-if="attempt.status==='active' && !attempt.context_changed && !attempt.expired"><label class="field"><span>我的回忆草稿 · 临时保存在本页，不外发</span><textarea v-model="localText" rows="8" maxlength="8000" placeholder="在脑中回忆，或者写下关键点…" /></label><button class="button secondary" :disabled="busy || !attempt.reference_available" @click="reveal">{{answer?'重新查看参考答案':'查看参考答案'}}</button><p v-if="!attempt.reference_available" class="muted">当前没有有效参考答案，可以记录自报结果，不代表技术正确性已验证。</p><p v-else-if="attempt.answer_revealed_at" class="muted">本次曾展示参考答案；刷新后正文默认折叠。</p>
      <section v-if="answer" class="reference-answer"><span class="tag">AI参考答案 · 已采用版本</span><article v-for="s in answer.sections" :key="s.id"><h3>{{s.title}}</h3><pre>{{s.body}}</pre></article><p class="muted">{{answer.limitations}}</p></section>
      <form class="result-form" @submit.prevent="complete"><h3>本次能回忆多少？</h3><fieldset :disabled="busy"><div class="grade-options"><label v-for="(label,key) in gradeLabels" :key="key" :class="{selected:grade===key}"><input v-model="grade" type="radio" :value="key" required />{{label}}</label></div><label class="field"><span>形成回答前是否使用提示？</span><select v-model="hint"><option value="unknown">不确定</option><option value="no">没有</option><option value="yes">使用过</option></select></label><label class="field"><span>同时更新我的自评（可选）</span><select v-model="assessment"><option value="">保持原自评</option><option v-for="(label,key) in masteryLabels" :key="key" :value="key">{{label}}</option></select></label><label v-if="!attempt.reference_available"><input v-model="allow" type="checkbox" required /> 确认未对照有效参考，仅记录自报结果</label><p class="muted">连续明确无提示独立回忆：1、3、7、14、30天；其他情况默认1天。此规则不是记忆概率或AI评分。</p></fieldset><div class="form-actions"><RouterLink to="/learning" class="button secondary">暂不提交</RouterLink><button class="button primary" :disabled="busy||!grade||(!attempt.reference_available&&!allow)">提交复习结果</button></div></form></template>
      <div v-else-if="attempt.status==='completed'" class="saved-result"><h3>本次复习已保存</h3><p>{{gradeLabels[attempt.result?.recall_grade||'']}} · {{attempt.result?.used_hint===null?'提示情况不确定':attempt.result?.used_hint?'使用过提示':'自报未使用提示'}}</p><p v-if="attempt.result?.details.reference_shown" class="muted">曾展示参考答案，此结果不是盲测成绩。</p><p v-if="attempt.next_review">下一次：{{learningDate(attempt.next_review.due_at)}} · 间隔 {{attempt.next_review.interval_days}} 天</p><p v-else>自动续排已关闭，本轮结束。</p><RouterLink to="/learning" class="button primary">返回学习中心</RouterLink></div>
      <div v-else><p class="notice">题目或排期已变化，本次上下文不能再提交。请在学习中心确认并重新开始。</p><RouterLink to="/learning" class="button primary">处理复习计划</RouterLink></div>
    </section>
    <p class="muted">有效至 {{learningDate(attempt.expires_at)}}。本次记录只描述你的回忆过程，自评与面试AI评价分别保存。</p>
  </template><p v-else-if="!loadError" role="status">正在加载本次复习…</p>
</div></template>
<style scoped>
.review-page{max-width:1000px}.back-link{display:inline-block;margin-bottom:20px}.review-panel{background:white;border:1px solid var(--line);border-radius:16px;padding:32px;margin:26px 0}.review-panel h2{font-size:23px;line-height:1.7;overflow-wrap:anywhere}.reference-answer{background:#f5f8f4;border-radius:12px;padding:24px;margin:24px 0}.reference-answer pre{font:inherit;line-height:1.9;white-space:pre-wrap;overflow-wrap:anywhere}.result-form{border-top:1px solid var(--line);margin-top:26px;padding-top:20px}.grade-options{display:flex;flex-wrap:wrap;gap:12px}.grade-options label{padding:14px 18px;border:1px solid var(--line);border-radius:10px;cursor:pointer}.grade-options .selected{background:#edf7ef;border-color:#488b60}.grade-options input{margin-right:8px}.muted{font-size:13px;line-height:1.8}fieldset{border:0;padding:0;min-width:0}.form-actions{flex-wrap:wrap}@media(max-width:600px){.review-panel{padding:20px}.reference-answer{padding:16px}}
</style>
