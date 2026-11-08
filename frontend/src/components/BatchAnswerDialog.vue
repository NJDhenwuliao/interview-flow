<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import AppDialog from './AppDialog.vue'
import { answerApi, answerJobLabels, type AnswerJob } from '@/services/answerApi'
import type { LibraryQuestion } from '@/services/libraryApi'
const props = defineProps<{ questions: LibraryQuestion[] }>()
const emit = defineEmits<{ close: [] }>()
const busy = ref(false), error = ref(''), submitted = ref(false)
const results = ref<{ question_id:string; job_id?:string; status:string; message?:string }[]>([])
const jobs = ref<Record<string, AnswerJob>>({})
const key = crypto.randomUUID()
const items = props.questions.map(q=>({question_id:q.id,question_version_id:q.question_version_id}))
const pending = computed(()=>results.value.some(r=>r.job_id && (!jobs.value[r.job_id] || ['queued','running'].includes(jobs.value[r.job_id]!.status))))
let alive = true, timer:ReturnType<typeof setTimeout>|undefined
onBeforeUnmount(()=>{alive=false;clearTimeout(timer)})
async function submit() {
  if(busy.value||submitted.value)return
  busy.value=true;error.value=''
  try { const result=await answerApi.generateBatch(items,key);if(alive){results.value=result.items;submitted.value=true;void refresh()} }
  catch(e){if(alive)error.value=e instanceof Error?e.message:'提交结果未确认；重试会使用同一请求标识'}
  finally{if(alive)busy.value=false}
}
async function refresh() {
  try {
    const current=results.value.filter(r=>r.job_id && (!jobs.value[r.job_id]||['queued','running'].includes(jobs.value[r.job_id]!.status)))
    if(!current.length)return
    const response=await answerApi.jobsStatus(current.map(r=>r.job_id!))
    if(!alive)return
    response.items.forEach(job=>{jobs.value[job.id]=job})
    const visible=new Set(response.items.map(job=>job.id))
    current.forEach(item=>{if(item.job_id&&!visible.has(item.job_id)){item.message='任务不可访问';item.job_id=undefined;item.status='unavailable'}})
  } catch { if(alive)error.value='任务已保存，状态暂时读取失败；不会重新生成。' }
  finally {if(alive && pending.value)timer=setTimeout(refresh,document.hidden?10000:3000)}
}
const titleFor=(id:string)=>props.questions.find(q=>q.id===id)?.title||'题目'
</script>
<template>
  <AppDialog :open="true" title="批量生成参考答案" @close="!busy && emit('close')">
    <template v-if="!submitted">
      <p>将为所选 {{questions.length}} 道题分别生成通用参考答案，使用设置中的模型；答案未经资料核验。</p>
      <p class="muted">每题会发送题干，以及至多3份来源中的公司、岗位、招聘类型和岗位经验要求，用于调整学习讲解深度。</p>
      <p :class="questions.length>=5?'cost-warning':'muted'">{{questions.length>=5?'所选题目较多，请留意 Token 消耗和费用。':''}}每题单独调用模型，输出预算每题最多 16384 tokens（含模型可能计入的推理消耗），合计最多 {{questions.length*16384}} 输出 tokens，另计输入；这不是实际消耗或报价。</p>
      <p class="muted">每批最多20题；后台按并发上限处理，离开后任务继续。已有活动任务的题目会提示，不重复生成。账户每日最多30次提交。</p>
      <div class="form-actions"><button class="button secondary" :disabled="busy" @click="emit('close')">取消</button><button class="button primary" :disabled="busy||!questions.length||questions.length>20" @click="submit">{{busy?'正在提交…':'开始生成 '+questions.length+' 道答案'}}</button></div>
    </template>
    <template v-else>
      <p role="status">已登记 {{results.filter(r=>r.job_id).length}} 个后台任务。{{pending?'正在处理，可以关闭此窗口。':'本批处理状态已更新。'}}</p>
      <ul class="batch-results"><li v-for="r in results" :key="r.question_id"><RouterLink :to="'/explore/questions/'+r.question_id">{{titleFor(r.question_id)}}</RouterLink><span>{{r.job_id?(jobs[r.job_id]?answerJobLabels[jobs[r.job_id]!.status]:'已登记'):r.message}}</span></li></ul>
      <button class="button secondary" @click="emit('close')">关闭</button>
    </template>
    <p v-if="error" class="error-text" role="alert">{{error}}</p>
  </AppDialog>
</template>
<style scoped>
p{line-height:1.8}.muted{font-size:13px;color:var(--muted)}.cost-warning{background:#fff6df;padding:14px;border-radius:9px;color:#8b631d}.batch-results{padding:0;list-style:none;max-height:360px;overflow:auto}.batch-results li{padding:12px 0;border-bottom:1px solid var(--line);display:flex;gap:16px;justify-content:space-between}.batch-results a{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.batch-results span{font-size:12px;flex-shrink:0}
</style>
