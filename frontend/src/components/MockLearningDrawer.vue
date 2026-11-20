<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import AnswerMarkdown from '@/components/AnswerMarkdown.vue'
import { mockInterviewApi as api } from '@/services/mockInterviewApi'
import { mockFailure } from '@/services/mockInterviewFeedback'

const props=defineProps<{sessionId:string;rootId:string;title:string;open:boolean;cursor:number}>()
const emit=defineEmits<{close:[]}>()
type Entry={question:string;body:string;status:string;error:string;job?:string}
type Topic={draft:string;entries:Entry[];sending:boolean;key:string;signature:string;error:string}
const topics=reactive<Record<string,Topic>>({})
const current=computed(()=>topics[props.rootId])
const panel=ref<HTMLElement>(),scrollBox=ref<HTMLElement>(),composer=ref<HTMLTextAreaElement>()
const width=ref(560),viewport=ref(window.innerWidth),follow=ref(true)
const maxWidth=computed(()=>Math.max(360,viewport.value-40))
const jobs=new Map<string,Entry>(),timers=new Set<ReturnType<typeof setTimeout>>()
let source:EventSource|null=null,alive=true,cursor=props.cursor,stopResize:(()=>void)|undefined,opener:HTMLElement|null=null
const working=computed(()=>current.value?.sending||current.value?.entries.some(e=>['queued','running','saved'].includes(e.status)))
function topic(id:string){return topics[id]??(topics[id]={draft:'',entries:[],sending:false,key:'',signature:'',error:''})}
watch(()=>props.rootId,id=>{if(id)topic(id)},{immediate:true})
watch(()=>props.open,async open=>{if(open){opener=document.activeElement as HTMLElement;await nextTick();composer.value?.focus()}else opener?.focus()},{immediate:true})
async function scroll(){await nextTick();if(follow.value&&props.open)scrollBox.value?.scrollTo({top:scrollBox.value.scrollHeight})}
function track(){const el=scrollBox.value;if(el)follow.value=el.scrollHeight-el.scrollTop-el.clientHeight<100}
function resized(){viewport.value=window.innerWidth;width.value=Math.min(maxWidth.value,Math.max(360,width.value))}
function resize(e:PointerEvent){if(viewport.value<760)return;e.preventDefault();stopResize?.()
  const start=e.clientX,original=width.value,oldCursor=document.body.style.cursor,oldSelect=document.body.style.userSelect
  const move=(v:PointerEvent)=>{width.value=Math.max(360,Math.min(maxWidth.value,original+start-v.clientX))}
  const stop=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',stop);window.removeEventListener('pointercancel',stop);document.body.style.cursor=oldCursor;document.body.style.userSelect=oldSelect;stopResize=undefined;try{localStorage.setItem('mock-learning-width',String(width.value))}catch{/* optional preference */}}
  stopResize=stop;document.body.style.cursor='ew-resize';document.body.style.userSelect='none'
  window.addEventListener('pointermove',move);window.addEventListener('pointerup',stop);window.addEventListener('pointercancel',stop)
}
function schedule(entry:Entry){const timer=setTimeout(()=>{timers.delete(timer);void poll(entry)},1600);timers.add(timer)}
async function poll(entry:Entry){if(!alive||!entry.job)return
  try{const value=await api.explanation(props.sessionId,entry.job);if(!alive)return
    entry.status=value.status
    if(value.result){entry.body=value.result.body;jobs.delete(entry.job)}
    else if(['failed','outcome_unknown','invalidated','cancelled'].includes(value.status)){entry.body='';entry.error=mockFailure(value.error_code);jobs.delete(entry.job)}
    else{if(value.progress)entry.body=value.progress;schedule(entry)}
    await scroll()
  }catch{if(alive){entry.error='暂时无法同步状态，正在恢复连接；不会重新调用模型。';schedule(entry)}}
}
async function send(){const root=props.rootId,state=topic(root),question=state.draft.trim();if(!question||working.value)return
  if(state.signature!==question){state.signature=question;state.key=crypto.randomUUID()}
  state.sending=true;state.error=''
  try{const response=await api.explain(props.sessionId,root,question,state.key);if(!alive)return
    const entry=reactive<Entry>({question,body:'',status:'queued',error:'',job:response.id})
    state.entries.push(entry);jobs.set(response.id,entry);state.draft='';state.key='';state.signature='';follow.value=true
    await poll(entry)
  }catch(e){state.error=e instanceof Error?e.message:'提交未确认，请重试；同一问题不会重复创建任务。'}finally{state.sending=false}
}
function keydown(e:KeyboardEvent){if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();void send()}}
function escape(e:KeyboardEvent){if(props.open&&e.key==='Escape'){e.preventDefault();emit('close')}}
function connect(){source=new EventSource(`/api/v1/mock-interviews/${encodeURIComponent(props.sessionId)}/stream?after_seq=${cursor}`)
  source.onmessage=e=>{if(!alive)return;try{const data=JSON.parse(e.data);cursor=Math.max(cursor,Number(e.lastEventId)||0)
    const entry=jobs.get(data.job_id)
    if(entry&&data.kind==='learning_progress'&&typeof data.data?.text==='string'){entry.body=data.data.text;entry.status='running';entry.error='';void scroll()}
  }catch{/* authoritative polling recovers from malformed or missed events */}}
}
onMounted(()=>{try{const saved=Number(localStorage.getItem('mock-learning-width'));if(saved>=360&&saved<=maxWidth.value)width.value=saved}catch{/* optional preference */}resized();connect();window.addEventListener('resize',resized);window.addEventListener('keydown',escape)})
onBeforeUnmount(()=>{alive=false;source?.close();stopResize?.();for(const timer of timers)clearTimeout(timer);window.removeEventListener('resize',resized);window.removeEventListener('keydown',escape)})
</script>
<template>
  <Teleport to="body"><aside v-show="open" ref="panel" class="mock-learning-drawer" aria-label="继续学习" role="complementary" :style="{width:width+'px'}">
    <div role="separator" tabindex="0" aria-label="调整继续学习宽度" aria-orientation="vertical" :aria-valuenow="width" :aria-valuemin="360" :aria-valuemax="maxWidth" class="drawer-resize" @pointerdown="resize" @keydown.left.prevent="width=Math.min(maxWidth,width+40)" @keydown.right.prevent="width=Math.max(360,width-40)" />
    <header><div><h2>继续学习</h2><p :title="title">{{title}}</p></div><button type="button" class="button secondary" aria-label="关闭继续学习" @click="emit('close')">关闭</button></header>
    <div ref="scrollBox" class="drawer-content" @scroll="track"><p v-if="!current?.entries.length" class="muted">围绕这个话题继续问，复盘内容就在左边。生成过程中可以关闭抽屉，任务会继续。</p>
      <article v-for="(entry,i) in current?.entries" :key="i"><p class="learning-question">{{entry.question}}</p>
        <AnswerMarkdown v-if="entry.body" :source="entry.body" />
        <p v-if="entry.error" role="status" class="error-text">{{entry.error}}</p>
        <p v-if="['queued','running','saved'].includes(entry.status)" class="muted">{{entry.status==='queued'?'正在准备讲解…':entry.status==='saved'?'正在保存完整讲解…':'正在讲解…'}}</p>
      </article>
    </div>
    <form v-if="current" class="drawer-composer" @submit.prevent="send"><p v-if="current.error" role="alert" class="error-text">{{current.error}}</p><textarea ref="composer" v-model="current.draft" rows="3" maxlength="1200" aria-label="继续学习的问题" placeholder="继续问细节、例子或原理，Enter发送，Shift+Enter换行" @keydown="keydown" /><div><small class="muted">{{working?'正在生成，可先阅读左侧复盘':'结合本话题与个人背景回答，可能产生模型费用'}}</small><button class="button primary" :disabled="!!working||!current.draft.trim()">{{working?'正在讲解…':'发送'}}</button></div></form>
  </aside></Teleport>
</template>
<style scoped>
.mock-learning-drawer{position:fixed;right:18px;top:80px;bottom:18px;max-width:calc(100vw - 36px);z-index:50;background:white;border:1px solid var(--line);border-radius:16px;box-shadow:0 16px 60px #173d3024;display:flex;flex-direction:column;color:var(--ink,#263b35)}.drawer-resize{position:absolute;left:0;top:0;bottom:0;width:9px;cursor:ew-resize;touch-action:none;z-index:2}.drawer-resize:hover,.drawer-resize:focus-visible{background:#8bb9a655}.mock-learning-drawer header{display:flex;gap:16px;justify-content:space-between;align-items:start;padding:20px 22px 16px;border-bottom:1px solid var(--line)}header>div{min-width:0}header h2{font-size:19px;margin:0 0 8px}header p{margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:var(--muted)}.drawer-content{flex:1;min-height:0;overflow:auto;padding:8px 24px;scrollbar-gutter:stable}.drawer-content article{padding:16px 0;border-bottom:1px solid var(--line)}.learning-question{background:#eef6f1;border-radius:10px;padding:12px 14px;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.8}.drawer-composer{padding:16px 22px;border-top:1px solid var(--line)}textarea{width:100%;min-height:80px;max-height:35vh;resize:vertical;border:1px solid var(--line);border-radius:10px;padding:12px;font:inherit;line-height:1.7}.drawer-composer>div{display:flex;gap:12px;align-items:center;justify-content:space-between;margin-top:10px}.muted{font-size:12px;color:var(--muted);line-height:1.8}.error-text{font-size:13px;color:#9b442b;line-height:1.8}@media(max-width:759px){.mock-learning-drawer{inset:0!important;width:100%!important;max-width:100%;border-radius:0;height:100dvh}.drawer-resize{display:none}.drawer-composer{padding-bottom:max(16px,env(safe-area-inset-bottom))}}
</style>
