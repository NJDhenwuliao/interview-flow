<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, RouterLink, useRoute } from 'vue-router'
import { mockInterviewApi as api, type MockSession, type MockReport } from '@/services/mockInterviewApi'
import { ApiError } from '@/services/liveApi'
import { mockFailure } from '@/services/mockInterviewFeedback'
import AnswerMarkdown from '@/components/AnswerMarkdown.vue'
import MockLearningDrawer from '@/components/MockLearningDrawer.vue'
import PracticeDrawer from '@/components/PracticeDrawer.vue'
import { practiceApi, type PracticeSource } from '@/services/practiceApi'
import { useBrowserSpeech } from '@/composables/useBrowserSpeech'
const VoiceInterviewPanel=defineAsyncComponent(()=>import('@/components/VoiceInterviewPanel.vue'))

const sid=String(useRoute().params.id),s=ref<MockSession|null>(null),report=ref<MockReport|null>(null)
const body=ref(''),saved=ref(''),draftVersion=ref(0),draftQuestion=ref<string|null>(null)
const error=ref(''),notice=ref(''),busy=ref(false),connected=ref(false),progress=ref(''),conversation=ref<HTMLElement>()
const retryingReview=ref('')
const followBottom=ref(true),hasNew=ref(false),clock=ref(Date.now()),explainRoot=ref(''),learningOpen=ref(false)
const learningTitle=computed(()=>report.value?.reviews.find(r=>r.root_id===explainRoot.value)?.question||'本场面试话题')
const practiceId=ref(''), practiceDrawer=ref<InstanceType<typeof PracticeDrawer>>()
const choosingPractice=ref(false), practiceError=ref(''), practiceNotice=ref(''), morePractice=ref(false)
const practiceCards=computed(()=>report.value?.practice_suggestions||[])
const visiblePractice=computed(()=>morePractice.value?practiceCards.value:practiceCards.value.slice(0,1))
async function choosePractice(target:PracticeSource,action:'open'|'save'|'dismiss'){
  if(choosingPractice.value)return
  if(practiceId.value&&practiceDrawer.value&&(!await practiceDrawer.value.flush()||practiceDrawer.value.busy))return
  choosingPractice.value=true;practiceError.value='';practiceNotice.value=''
  try{
    const item=await practiceApi.choose(sid,target,action)
    if(!alive)return
    if(action==='open'){learningOpen.value=false;practiceId.value=item.id}
    else {
      practiceNotice.value=action==='save'?'已保存到学习中心的专项补练。':'已移除这条建议，原面试记录仍保留。'
      await refresh()
    }
  }catch(e){practiceError.value=e instanceof ApiError?e.message:'暂时未能打开或保存这条练习，请再试一次。'}
  finally{choosingPractice.value=false}
}
function closePractice(){practiceId.value='';void refresh()}
const dirty=computed(()=>body.value!==saved.value),ended=computed(()=>s.value?.status==='ended')
const voiceMode=computed(()=>s.value?.interaction_mode==='voice'&&!ended.value)
const ready=computed(()=>s.value?.status==='waiting_user'&&!busy.value)
const voiceDisabled=computed(()=>!ready.value||Array.from(body.value).length>=8000)
const voice=useBrowserSpeech(voiceDisabled,text=>{body.value=(body.value+(body.value?' ':'')+text).slice(0,8000);changed()})
const elapsed=computed(()=>Math.floor((s.value?.elapsed_seconds||0)+(s.value?.status==='waiting_user'&&s.value.waiting_since?Math.min(600,Math.max(0,(clock.value-new Date(s.value.waiting_since).getTime())/1000)):0)))
const status=computed(()=>({preparing:'正在准备面试',generating:'面试官正在组织下一问',waiting_user:'轮到你回答',paused:'面试已暂停',needs_attention:'需要处理后继续',ended:'面试已结束',cancelled:'已取消'} as Record<string,string>)[s.value?.status||'']||'正在读取…')
const failure=computed(()=>mockFailure(s.value?.error_code))
const generating=computed(()=>['generating','preparing'].includes(s.value?.status||''))
let alive=true,source:EventSource|null=null,cursor=0,refreshing=false,saveTask:Promise<void>|null=null
let timer:ReturnType<typeof setInterval>|undefined,autosave:ReturnType<typeof setTimeout>|undefined
let pending:{signature:string;key:string}|null=null
async function scroll(){await nextTick();if(followBottom.value){conversation.value?.scrollTo({top:conversation.value.scrollHeight,behavior:'smooth'});hasNew.value=false}else hasNew.value=true}
function trackScroll(){const el=conversation.value;if(el)followBottom.value=el.scrollHeight-el.scrollTop-el.clientHeight<100}
function bottom(){followBottom.value=true;void scroll()}
function apply(value:MockSession){
  const old=s.value;s.value=value
  if(pending?.signature.startsWith('send:')) {
    const accepted=value.messages.find(m=>m.submission_key===pending?.key)
    if(accepted){if(body.value===accepted.body)body.value=saved.value='';pending=null;notice.value='已从服务器确认回答提交成功。'}
  }
  if(draftQuestion.value!==value.current_question_id){
    // A next-question transition must never erase text typed while AI was responding.
    const retained=dirty.value?body.value:''
    draftQuestion.value=value.current_question_id;draftVersion.value=value.draft.row_version
    saved.value=value.draft.question_id===value.current_question_id?value.draft.body:''
    body.value=retained||saved.value
    if(retained){notice.value='已保留你在生成期间写下的草稿。';changed()}
    voice.cancel()
  }else if(!dirty.value){draftVersion.value=value.draft.row_version;saved.value=body.value=value.draft.body}
  cursor=Math.max(cursor,value.event_cursor)
  progress.value=['generating','preparing'].includes(value.status)?value.progress||'':''
  void scroll()
}
async function refresh(){if(refreshing||!alive)return;refreshing=true;try{const value=await api.detail(sid);if(!alive)return;apply(value);if(value.status==='ended'){const r=await api.report(sid);if(alive)report.value=r}}catch(e){if(alive){error.value=e instanceof Error?e.message:'读取状态失败';if(e instanceof ApiError&&[401,404,410].includes(e.status)){s.value=null;report.value=null;body.value=saved.value=progress.value='';source?.close();clearInterval(timer)}}}finally{refreshing=false}}
function connect(){source?.close();source=new EventSource(`/api/v1/mock-interviews/${sid}/stream?after_seq=${cursor}`)
  source.onopen=()=>{connected.value=true}
  source.onerror=()=>{connected.value=false}
  source.onmessage=event=>{if(!alive)return;try{const e=JSON.parse(event.data);const seq=Number(event.lastEventId);if(seq<=cursor)return;cursor=seq;if(e.kind==='speech_progress'&&e.job_id===s.value?.current_job_id&&generating.value){progress.value=e.data.text;void scroll()}else void refresh()}catch{/* reconnect/refresh retains authoritative state */}}
}
function changed(){clearTimeout(autosave);autosave=setTimeout(()=>void saveDraft(),800)}
async function saveDraft(){if(saveTask){await saveTask;return}if(!alive||!dirty.value||!s.value||!draftQuestion.value||ended.value)return
  const text=body.value,question=draftQuestion.value,version=draftVersion.value
  saveTask=(async()=>{try{const value=await api.draft(sid,{body:text,question_id:question,row_version:version});if(alive&&draftQuestion.value===question){saved.value=text;draftVersion.value=value.row_version}}catch(e){if(alive)error.value=e instanceof Error?e.message:'草稿尚未确认保存'}finally{saveTask=null}})();await saveTask
}
async function send(intent='answer'){if(!ready.value||!body.value.trim()||voice.active.value||!s.value?.current_question_id)return
  busy.value=true;error.value='';const text=body.value,request={row_version:s.value.row_version,current_question_id:s.value.current_question_id,body:text,intent};const signature='send:'+JSON.stringify(request)
  if(pending?.signature!==signature)pending={signature,key:crypto.randomUUID()}
  try{clearTimeout(autosave);if(saveTask)await saveTask;const value=await api.send(sid,request,pending.key);if(!alive)return;body.value=saved.value='';pending=null;apply(value);notice.value='回答已保存。'}catch(e){error.value=e instanceof Error?e.message:'发送尚未确认，请重试；不会重复提交同一回答。'}finally{busy.value=false}
}
async function action(kind:string){if(!s.value||busy.value)return
  if(kind==='retry'&&!s.value.can_retry){await refresh();return}
  if(kind==='finish'&&!confirm('结束这场面试并开始复盘？已完成的回答会保留。'))return
  if(kind==='retry'&&!confirm('重新请求模型？上次请求可能已计费，本次重试可能再次产生费用。'))return
  busy.value=true;error.value='';try{await saveDraft();const signature=kind+':'+s.value.row_version;if(pending?.signature!==signature)pending={signature,key:crypto.randomUUID()};const value=await api.action(sid,kind,s.value.row_version,pending.key);pending=null;if(alive)apply(value);if(kind==='finish')await refresh()}catch(e){error.value=e instanceof Error?e.message:'操作未完成';if(e instanceof ApiError&&e.status===409)await refresh()}finally{busy.value=false}
}
function keydown(e:KeyboardEvent){if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();void send()}}
async function retryReview(root:string){if(retryingReview.value||!confirm('重新生成该话题评价？可能产生费用，其他已完成评价保留。'))return;retryingReview.value=root;error.value='';try{await api.retryReview(sid,root,crypto.randomUUID());notice.value='该话题已重新排队，其他评价会保留。';await refresh()}catch(e){error.value=e instanceof Error?e.message:'重试失败';await refresh()}finally{retryingReview.value=''}}
onBeforeRouteLeave(async to=>{
  if(to.path==='/login')return true;
  if(practiceDrawer.value?.busy)return false
  const savedPractice=await practiceDrawer.value?.flush()
  await saveDraft();return (!dirty.value&&savedPractice!==false)||confirm('部分草稿尚未保存，确定离开？')
})
function unload(e:BeforeUnloadEvent){if(dirty.value){e.preventDefault();e.returnValue=''}}
onMounted(async()=>{window.addEventListener('beforeunload',unload);await refresh();if(!alive)return;connect();timer=setInterval(()=>{clock.value=Date.now();if(!document.hidden&&!(ended.value&&report.value?.status==='ready'))void refresh()},5000)})
onBeforeUnmount(()=>{alive=false;source?.close();clearInterval(timer);clearTimeout(autosave);window.removeEventListener('beforeunload',unload)})
watch(()=>s.value?.status,value=>{if(value!=='waiting_user')voice.cancel()})
</script>
<template>
  <div class="mock-session"><header class="session-heading"><div><RouterLink to="/mock-interviews" class="muted">← 我的模拟面试</RouterLink><h1>{{s?.role||'模拟面试'}}</h1><span class="tag">{{status}}</span><span v-if="!ended" class="session-time">{{Math.floor(elapsed/60)}}:{{String(elapsed%60).padStart(2,'0')}} / {{s?.minutes||30}}分钟</span></div>
    <div v-if="s&&!ended&&!voiceMode" class="session-controls"><button class="button secondary" :disabled="busy" @click="action(s.status==='paused'?'resume':'pause')">{{s.status==='paused'?'继续面试':'暂停'}}</button><button class="button secondary" :disabled="busy" @click="action('finish')">结束并复盘</button></div></header>
    <p v-if="error" role="alert" class="error-text">{{error}}</p><p v-if="notice" role="status" class="session-notice">{{notice}}</p>
    <VoiceInterviewPanel v-if="voiceMode&&s" :session-id="sid" :session-status="s.status" @changed="refresh" />
    <div v-if="s?.status==='needs_attention'&&!voiceMode" class="recovery" role="status"><p>{{failure}} 回答已保存。</p><button v-if="s.can_retry" class="button primary" :disabled="busy" @click="action('retry')">重试本次生成</button><p v-else class="muted">{{s.retry_blocked_reason||'当前无法重试，可以结束面试并保留回答。'}}</p></div>
    <div ref="conversation" class="mock-conversation" aria-label="面试对话" @scroll="trackScroll">
      <article v-for="m in s?.messages" :key="m.id" :class="['mock-message',m.role]"><small>{{m.role==='assistant'?'面试官':'我'}}</small><div class="message-text">{{m.body}}</div></article>
      <article v-if="progress&&generating" class="mock-message assistant provisional"><small>面试官 · {{s?.job_status==='saved'?'正在保存':'正在生成'}}</small><div class="message-text">{{progress}}<span class="typing-cursor">▍</span></div></article>
      <p v-else-if="generating&&!voiceMode" class="waiting-text">{{s?.job_status==='saved'?'回答已生成，正在保存…':s?.job_status==='queued'?'等待面试官回应…':status}}<span class="typing-dots">…</span></p>
    </div><button v-if="hasNew" class="button secondary new-message" @click="bottom">回到最新消息 ↓</button>
    <section v-if="s&&!ended&&!voiceMode" class="mock-composer"><textarea v-model="body" :disabled="s.status==='paused'" maxlength="8000" rows="5" aria-label="面试回答" placeholder="输入回答，Enter发送，Shift+Enter换行。也可以要求澄清题意或说明不会。" @input="changed" @keydown="keydown" />
      <p v-if="voice.interim.value" class="muted">{{voice.interim.value}}</p><p v-if="voice.error.value" class="error-text">{{voice.error.value}}</p>
      <div class="composer-actions"><span class="muted">{{connected?'已连接':'正在恢复连接，回答会保留'}} · {{dirty?'草稿待保存':'草稿已保存'}}</span><div><button v-if="voice.supported" class="button secondary" :disabled="!ready" @click="voice.active.value?voice.stop():voice.start()">{{voice.active.value?'结束语音':'语音输入'}}</button><button class="button primary" :disabled="!ready||!body.trim()||voice.active.value" @click="send()">{{busy?'正在发送…':'发送回答'}}</button></div></div>
    </section>
    <section v-if="ended" class="mock-report"><h2>面试复盘 <span v-if="report?.score!=null" class="report-score">{{report.score}} / 10</span></h2><p class="muted">{{report?.limitations||'正在整理本场回答…'}}</p><p v-if="report&&!report.reviews.length">本场尚无完整回答，暂不评分。可以重新开始一场面试。</p>
      <p v-if="practiceNotice" class="session-notice" role="status">{{practiceNotice}} <RouterLink to="/learning/practice">我的专项补练</RouterLink></p>
      <p v-if="practiceError" class="error-text" role="alert">{{practiceError}}</p>
      <section v-if="practiceCards.length" class="practice-recommendations" aria-label="推荐补练">
        <div class="practice-eyebrow">面试后练一练 <span>约 3 分钟 / 题</span></div>
        <article v-for="card in visiblePractice" :key="card.review_id+card.criterion">
          <h3>{{card.title}}</h3>
          <p>{{card.goal}}</p>
          <div class="practice-citation"><small>当时的问题</small><p>{{card.question}}</p><small>你当时说</small><blockquote>{{card.quote}}</blockquote></div>
          <p>{{card.observation}}</p>
          <details class="practice-source"><summary>看完整问答</summary>
            <div v-for="m in s?.messages.filter(x=>x.root_id===card.root_id)" :key="m.id"><small>{{m.role==='user'?'你的回答':'面试官'}}</small><p>{{m.body}}</p></div>
          </details>
          <div class="practice-links">
            <button class="button primary" :disabled="choosingPractice" @click="choosePractice(card,'open')">{{card.practiced?'查看补练':'练这一点'}}</button>
            <button v-if="!card.saved&&!card.practiced" class="button secondary" :disabled="choosingPractice" @click="choosePractice(card,'save')">稍后练</button>
            <span v-else-if="card.saved" class="muted">已加入稍后练</span>
            <button class="practice-text-button" :disabled="choosingPractice" @click="choosePractice(card,'dismiss')">我说过了 / 不适用</button>
          </div>
        </article>
        <button v-if="practiceCards.length>1" class="practice-text-button" :aria-expanded="morePractice" @click="morePractice=!morePractice">{{morePractice?'收起其他建议':`再看 ${practiceCards.length-1} 条建议`}}</button>
      </section>
      <div v-if="report" class="competency-list"><span v-for="c in report.competencies" :key="c.name" :class="['tag',{green:c.covered}]">{{c.name}} · {{c.covered?'已考察':'未覆盖'}}</span></div>
      <article v-for="r in report?.reviews" :key="r.root_id" class="review-card"><h3>{{r.question}}</h3><template v-if="r.result"><strong class="review-score">{{r.result.score}} / 10</strong><p>{{r.result.rationale}}</p><div class="dimension-list"><span v-for="d in r.result.dimensions" :key="d.name" :title="d.reason">{{d.name}} {{d.score}}分</span></div>
          <details><summary>查看本场回答依据</summary><blockquote v-for="(e,i) in r.result.evidence" :key="i">{{e.quote}}</blockquote></details>
          <div v-if="r.result.shortcomings.length"><h4>可以怎样改进</h4><div v-for="(item,i) in r.result.shortcomings" :key="i" class="shortcoming"><strong>{{item.issue}}</strong><p>{{item.why}}</p><p>{{item.improvement}}</p></div></div>
          <details v-if="r.result.improved_answer" :open="s?.interaction_mode!=='text'"><summary>改进后的面试答案</summary><AnswerMarkdown :source="r.result.improved_answer" /></details><details v-if="r.result.explanation"><summary>知识讲解</summary><AnswerMarkdown :source="r.result.explanation" /></details>
          <p v-if="r.sources.length" class="muted">参考题库：<RouterLink v-for="q in r.sources" :key="q.id" :to="'/explore/questions/'+q.id">{{q.title}} </RouterLink></p>
          <div class="practice-links">
            <button class="button secondary" :disabled="!!practiceId" @click="explainRoot=r.root_id;learningOpen=true">继续学习这个话题</button>
            <button v-if="report?.practice_available" class="button secondary" :disabled="choosingPractice" @click="choosePractice({root_id:r.root_id,review_id:r.job_id,criterion:'original'},'open')">用原题再答一次</button>
          </div>
        </template><template v-else><p>{{['failed','outcome_unknown','invalidated'].includes(r.status)?mockFailure(r.error_code)+' 本场回答仍保留。':r.status==='queued'?'评价已排队，等待处理…':'正在生成评价与改进建议…'}}</p><button v-if="r.can_retry" class="button secondary" :disabled="!!retryingReview" @click="retryReview(r.root_id)">{{retryingReview===r.root_id?'正在提交…':'重试该话题评价'}}</button><p v-else-if="r.retry_blocked_reason" class="muted">{{r.retry_blocked_reason}}</p></template></article>
    </section>
    <MockLearningDrawer v-if="ended&&explainRoot" :session-id="sid" :root-id="explainRoot" :title="learningTitle" :open="learningOpen" :cursor="s?.event_cursor||0" @close="learningOpen=false" />
    <PracticeDrawer v-if="practiceId" :key="practiceId" ref="practiceDrawer" :target-id="practiceId" @close="closePractice" />
  </div>
</template>
<style scoped>
.practice-recommendations{padding:22px;border:1px solid #cfe4d7;border-radius:16px;background:#f5faf7;margin:20px 0}.practice-recommendations>article+article{border-top:1px solid #cfe4d7;margin-top:18px;padding-top:10px}.practice-eyebrow{color:#285d48;font-weight:650;font-size:13px}.practice-eyebrow span{font-weight:400;margin-left:10px}.practice-recommendations h3{margin:10px 0 6px;font-size:20px}.practice-recommendations p{margin:6px 0;overflow-wrap:anywhere;white-space:pre-wrap}.practice-citation{border-left:3px solid #bad6c5;padding:6px 14px;margin:12px 0}.practice-citation small,.practice-source small{color:var(--muted)}.practice-citation blockquote{margin:4px 0;white-space:pre-wrap;overflow-wrap:anywhere}.practice-links{display:flex;flex-wrap:wrap;align-items:center;gap:9px;margin:12px 0 0}.practice-text-button{background:transparent;border:0;cursor:pointer;text-decoration:underline;color:#2b674f;font:inherit;padding:6px 2px;font-size:13px}.practice-source summary{cursor:pointer;font-size:13px;color:#285d48}.practice-source div{margin:10px 0;padding-left:12px;border-left:2px solid #cfe4d7}
.mock-session{max-width:1000px;margin:auto}.session-heading{display:flex;justify-content:space-between;gap:16px;align-items:center;margin-bottom:22px}.session-heading h1{font-size:26px;margin:12px 0}.session-time{font-size:12px;color:var(--muted);margin-left:12px}.session-controls{display:flex;gap:10px}.mock-conversation{max-height:60vh;min-height:220px;overflow-y:auto;padding:8px 8px 18px;scrollbar-gutter:stable}.mock-message{max-width:90%;margin:16px 0;padding:20px 24px;border-radius:16px;border:1px solid var(--line);background:white}.mock-message.user{margin-left:auto;background:#edf5ef;border-color:#d1e4d7}.mock-message small{display:block;font-size:11px;color:var(--muted);margin-bottom:10px}.message-text{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.9;font-size:15px}.provisional{opacity:.85}.mock-composer{padding:18px;background:white;border:1px solid var(--line);border-radius:14px;margin-top:16px}.mock-composer textarea,.explanation-form textarea{width:100%;resize:vertical;min-height:100px;padding:12px;border:1px solid var(--line);border-radius:9px;font:inherit;line-height:1.8}.composer-actions{display:flex;justify-content:space-between;gap:12px;align-items:center;margin-top:12px}.composer-actions>div{display:flex;gap:10px}.muted{font-size:12px;line-height:1.8}.session-notice{color:#176647;font-size:13px}.waiting-text{color:var(--muted);padding:18px}.typing-cursor,.typing-dots{animation:blink 1.2s infinite}.recovery{padding:18px;border:1px solid #e8cf96;border-radius:12px;background:#fff9ed}.mock-report{margin-top:34px}.report-score{color:var(--primary);font-size:26px;margin-left:15px}.competency-list,.dimension-list{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0}.review-card{padding:26px;border:1px solid var(--line);border-radius:15px;background:white;margin:20px 0;line-height:1.8}.review-score{color:var(--primary);font-size:22px}.dimension-list{font-size:12px;color:var(--muted)}.review-card summary{cursor:pointer;font-weight:600;padding:10px 0}.review-card blockquote{border-left:3px solid #cddfd2;margin:12px 0;padding:10px 16px;background:var(--soft);white-space:pre-wrap}.shortcoming{padding:12px 16px;border-radius:10px;background:#faf8f0;margin:10px 0}.shortcoming p{margin:7px 0}.explanation-form{display:grid;gap:14px;padding:24px;border:1px solid var(--line);border-radius:14px}.new-message{display:block;margin:0 auto}@keyframes blink{50%{opacity:.2}}@media(max-width:650px){.session-heading{align-items:start;flex-direction:column}.mock-message{max-width:100%;padding:16px}.composer-actions{align-items:start;flex-direction:column}.review-card{padding:18px}}
</style>
