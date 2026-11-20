<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppDialog from './AppDialog.vue'
import { emptyProfile, profileApi, type PersonalData, type ResumeJob } from '@/services/profileApi'
import { imageApi } from '@/services/imageApi'
import { useModelSettings } from '@/composables/useModelSettings'
const emit = defineEmits<{ close: [] }>()
const data = ref(emptyProfile()), version = ref(0), baseline = ref(''), ready = ref(false)
const busy = ref(false), error = ref(''), notice = ref(''), job = ref<ResumeJob | null>(null)
const files = ref<File[]>([]), selection = ref<HTMLInputElement>()
const settings = useModelSettings(), router = useRouter()
const dirty = computed(() => ready.value && JSON.stringify(data.value) !== baseline.value)
const running = computed(() => !!job.value && ['queued','running'].includes(job.value.status))
const fields: { key: keyof Omit<PersonalData,'age'|'work_months'>; label:string; max:number; placeholder:string }[] = [
  {key:'education',label:'教育背景',max:600,placeholder:'学历、专业、相关课程（可选）'},
  {key:'technical_stack',label:'个人技术栈（保留原文）',max:4000,placeholder:'直接粘贴简历中的技术栈原文，保留了解、熟悉、掌握等程度，以及具体使用范围和细节；无需归纳'},
  {key:'work_experience',label:'工作经历',max:2200,placeholder:'时间、岗位、职责与实际成果'},
  {key:'internships',label:'实习经历',max:2200,placeholder:'实习岗位、使用技术、具体贡献'},
  {key:'projects',label:'项目经历',max:3000,placeholder:'项目背景、你的职责、技术方案、遇到的问题与实际成果'},
  {key:'open_source',label:'开源经历',max:2200,placeholder:'开源项目、贡献方式、提交/维护内容，不必有开源经历才能训练'},
  {key:'learning_goals',label:'求职方向与学习目标',max:1000,placeholder:'目标岗位、希望加强的知识；本次岗位要求仍在创建训练时填写'},
]
function numberField(field:'age'|'work_months', event:Event) {
  const value=(event.target as HTMLInputElement).value
  data.value[field]=value===''?null:Number(value)
}
let alive = true, timer: ReturnType<typeof setTimeout> | undefined
let requestKey = '', uploaded: string[] = [], uploadKeys: string[] = []
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value=true; error.value=''; notice.value=''
  try { await fn() } catch(e) { if(alive)error.value=e instanceof Error?e.message:'操作未完成' }
  finally { if(alive)busy.value=false }
}
async function load() {
  const result=await profileApi.get()
  if(!alive)return
  data.value={...emptyProfile(),...result.data};version.value=result.row_version
  baseline.value=JSON.stringify(data.value);ready.value=true
  if(result.latest_resume_id)void poll(result.latest_resume_id)
}
function save() { void run(async()=>{
  const result=await profileApi.save(data.value,version.value)
  if(!alive)return
  version.value=result.row_version;baseline.value=JSON.stringify(data.value);notice.value='个人信息已保存，创建新的训练时会使用这份背景。'
}) }
function pick(e:Event) {
  const chosen=Array.from((e.target as HTMLInputElement).files||[])
  if(chosen.length>4 || chosen.some(f=>!['image/png','image/jpeg','image/webp'].includes(f.type)||f.size>10*1024*1024)) {
    error.value='最多4张PNG/JPEG/WebP，每张最多10 MiB。';return
  }
  files.value=chosen;uploaded=[];requestKey=crypto.randomUUID();uploadKeys=chosen.map(()=>crypto.randomUUID())
}
function extract() { void run(async()=>{
  if(!files.value.length)return
  for(let i=uploaded.length;i<files.value.length;i++) {
    const item=await imageApi.upload(files.value[i]!,uploadKeys[i]!)
    uploaded.push(item.id)
    if(!alive)return
  }
  const result=await profileApi.extract(uploaded,requestKey)
  if(alive){await poll(result.id);notice.value='已创建后台提取任务，关闭窗口后仍继续。结果需核对后保存。'}
}) }
async function poll(id:string) {
  clearTimeout(timer)
  try { const result=await profileApi.job(id);if(!alive)return;job.value=result }
  catch(e){if(alive)error.value=e instanceof Error?e.message:'状态暂时无法读取；不会重复提取'}
  if(alive && (!job.value || ['queued','running'].includes(job.value.status)))timer=setTimeout(()=>void poll(id),2500)
}
function apply() {
  if(!job.value?.proposal || !confirm('将识别出的非空内容填入对应草稿字段？已有同名字段会被替换，保存前仍可编辑。'))return
  const incoming=job.value.proposal.data
  for(const field of fields) if(incoming[field.key]?.trim())data.value[field.key]=incoming[field.key]
  if(incoming.age!=null)data.value.age=incoming.age
  if(incoming.work_months!=null)data.value.work_months=incoming.work_months
  notice.value='识别结果已填入草稿，请逐项核对后点击保存。'
}
function close() {if(!busy.value&&(!dirty.value||confirm('个人信息尚未保存，关闭将丢弃草稿。继续？'))){emit('close');return true}return false}
defineExpose({requestClose:close})
const removeGuard=router.beforeEach(to=>to.path==='/login'||(!busy.value&&(!dirty.value||confirm('个人信息尚未保存，离开会丢弃草稿。继续？'))))
const removeAfter=router.afterEach((_to,_from,failure)=>{if(!failure)emit('close')})
function unload(e:BeforeUnloadEvent){if(dirty.value||busy.value){e.preventDefault();e.returnValue=''}}
onMounted(()=>{window.addEventListener('beforeunload',unload);void run(load)})
onBeforeUnmount(()=>{alive=false;clearTimeout(timer);removeGuard();removeAfter();window.removeEventListener('beforeunload',unload);files.value=[];uploaded=[]})
</script>
<template>
  <AppDialog open wide title="个人信息" @close="close">
    <p class="muted">资料仅自己可见。学习助手、参考答案和面试会按场景使用相关背景，让讲解与提问更适合你；年龄不参与技术评分，也不发送给评分模型。可在“长期记忆”中设置是否使用个人背景，以及是否允许模型在后台整理新对话（可能计费）。</p>
    <p v-if="error" class="error-text" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
    <section class="resume-import"><h3>从简历图片填写</h3>
      <p>上传后使用已配置的图片识别模型读取，再由聊天模型整理。最多4张、每张10 MiB；简历图片和识别文字会发送给对应供应商，最多4次识别+1次整理，可能产生费用。</p>
      <div class="actions"><input ref="selection" type="file" accept="image/png,image/jpeg,image/webp" multiple :disabled="busy||running" @change="pick" />
        <button class="button primary" :disabled="busy||running||!files.length" @click="extract">{{busy?'正在处理…':'识别并整理简历'}}</button><button class="button secondary" @click="settings">模型设置</button></div>
      <p v-if="job" role="status">{{job.status==='succeeded'?'提取完成 · 请核对':job.status==='failed'?'提取失败：'+job.error_code:job.status==='invalidated'?'图片或模型配置已变化，请重新创建任务':job.status==='cancelled'?'已取消':job.stage==='extract'?'正在整理个人信息…':`正在识别图片 ${job.recognized_count}/${job.image_count}…`}}</p>
      <button v-if="running&&job" class="button secondary" :disabled="busy" @click="run(async()=>{await profileApi.cancel(job!.id);await poll(job!.id)})">取消任务</button>
      <template v-if="job?.proposal"><ul class="resume-warnings"><li v-for="warning in job.proposal.warnings" :key="warning">{{warning}}</li></ul>
        <details><summary>查看提取草稿（尚未保存）</summary><dl><template v-for="field in fields" :key="field.key"><dt>{{field.label}}</dt><dd>{{job.proposal.data[field.key]||'未识别'}}</dd></template></dl></details>
        <button class="button secondary" :disabled="busy" @click="apply">填入下方草稿并核对</button></template>
      <p v-if="job&&['failed','invalidated'].includes(job.status)" class="muted">不会自动重试。重新选择图片并主动创建新任务才会再次调用模型。</p>
    </section>
    <form class="profile-form" @submit.prevent="save"><fieldset :disabled="busy||!ready">
      <div class="two-columns"><label>年龄（可选）<input :value="data.age" type="number" min="14" max="100" @input="numberField('age',$event)" /></label>
        <label>正式工作经验（月，可选）<input :value="data.work_months" type="number" min="0" max="720" @input="numberField('work_months',$event)" /><small class="muted">实习经历单独填写，不重复计入。</small></label></div>
      <label v-for="field in fields" :key="field.key">{{field.label}}<textarea v-model="data[field.key]" :maxlength="field.max" :rows="field.key==='projects'?5:3" :placeholder="field.placeholder" /></label>
      <div class="actions"><button class="button primary" :disabled="busy||!dirty">保存个人信息</button><button type="button" class="button secondary" @click="close">关闭</button>
        <button type="button" class="button secondary" @click="data=emptyProfile()">清空草稿</button></div>
    </fieldset></form>
  </AppDialog>
</template>
<style scoped>
.profile-form fieldset{border:0;padding:0;display:grid;gap:18px}.profile-form label{display:grid;gap:8px;font-size:14px}.profile-form input,.profile-form textarea{width:100%;border:1px solid #d6e2da;padding:10px;border-radius:8px;resize:vertical;font:inherit}.two-columns{display:grid;grid-template-columns:1fr 1fr;gap:20px}.actions{display:flex;gap:12px;flex-wrap:wrap;align-items:center}.resume-import{padding:20px;border:1px solid #d3e8db;border-radius:12px;background:#f5faf7;margin:20px 0}.resume-import h3{margin-top:0}.resume-import p{font-size:13px;line-height:1.8}.resume-import input{max-width:100%}.resume-import dl{font-size:13px}.resume-import dd{white-space:pre-wrap;line-height:1.8;margin:8px 0 16px}.resume-import summary{cursor:pointer}.muted{font-size:13px;line-height:1.8}.notice{color:#147455}.resume-warnings{color:#8b6225;font-size:13px;line-height:1.8}@media(max-width:650px){.two-columns{grid-template-columns:1fr}}
</style>
