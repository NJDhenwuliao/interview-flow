import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import LiveReviewView from '../LiveReviewView.vue'
import LearningNoteEditor from '@/components/LearningNoteEditor.vue'
import { learningApi, type Attempt, type LearningResponse } from '@/services/learningApi'
import { ApiError } from '@/services/liveApi'

vi.mock('@/services/learningApi', async original => {
  const actual=await original<typeof import('@/services/learningApi')>()
  return {...actual,learningApi:{attempt:vi.fn(),write:vi.fn(),note:vi.fn()}}
})
const attempt=():Attempt=>({
  id:'attempt',title:'解释事务隔离',question_id:'q',row_version:1,task_row_version:1,status:'active',
  expires_at:'2030-01-01T00:00:00Z',answer_version_id:'answer',answer_revealed_at:null,
  reference_available:true,expired:false,context_changed:false,next_review:null,
  review:{id:'task',question_id:'q',question_version_id:'v',current_question_version_id:'v',title:'解释事务隔离',
    status:'pending',row_version:1,due_at:'2026-10-03T00:00:00Z',auto_continue:true,independent_streak:0,interval_days:0,
    needs_reconfirmation:false,schedule_reason:'manual',origin:'manual'},
})
function response(a:Attempt):LearningResponse {
  return {attempt:a,learning_revision:2,receipt:{request_key:'key',primary_event_id:'event'},
    state:{question_id:'q',question_version_id:'v',row_version:1,is_favorite:false,self_assessment:'unstudied',self_assessment_stale:false,last_studied_at:null,review:a.review}}
}
async function render(component: typeof LiveReviewView|typeof LearningNoteEditor,props={}) {
  const router=createRouter({history:createMemoryHistory(),routes:[
    {path:'/learning/reviews/:attemptId',component:LiveReviewView},{path:'/learning',component:{template:'<p>center</p>'}},
  ]})
  await router.push('/learning/reviews/attempt')
  const w=mount(component,{props,global:{plugins:[router,createPinia()]}})
  await flushPromises()
  return w
}
beforeEach(()=>{
  vi.useFakeTimers()
  vi.mocked(learningApi.attempt).mockResolvedValue(attempt())
})
afterEach(()=>{vi.useRealTimers();vi.restoreAllMocks();vi.clearAllMocks()})
describe('learning recall and note editing',()=>{
  it('starts folded, persists reveal, and never treats showing an answer as completion',async()=>{
    const a=attempt()
    vi.mocked(learningApi.write).mockResolvedValue({...response({...a,row_version:2,answer_revealed_at:'2026-10-03'}),
      answer:{id:'answer',version_no:1,row_version:1,review_state:'approved',is_current:true,stale:false,references_updated:false,
        created_at:'2026-10-03',coverage:'complete',limitations:'',revision_reason:null,evidence:[],
        sections:[{id:'section',kind:'summary',title:'参考要点',body:'reference body',citations:[]}]}})
    const w=await render(LiveReviewView)
    expect(w.text()).not.toContain('reference body')
    await w.findAll('button').find(x=>x.text()==='查看参考答案')!.trigger('click');await flushPromises()
    expect(w.text()).toContain('reference body')
    expect(learningApi.write).toHaveBeenCalledTimes(1)
    expect(vi.mocked(learningApi.write).mock.calls[0]![0]).toContain('/reveal')
    expect(w.find('button[type="submit"]').exists()).toBe(false) // implicit submit is gated.
    expect(w.findAll('button').find(x=>x.text()==='提交复习结果')!.attributes('disabled')).toBeDefined()
    w.unmount()
  })
  it('keeps unknown hint null and reuses the same request after a lost reply',async()=>{
    vi.mocked(learningApi.write).mockRejectedValueOnce(new TypeError('network lost'))
      .mockResolvedValueOnce(response({...attempt(),status:'completed',result:{recall_grade:'independent',used_hint:null,
        details:{interval_days:1,reference_shown:false,reference_available:true}}}))
    const w=await render(LiveReviewView)
    await w.find('input[value="independent"]').setValue()
    await w.find('form').trigger('submit');await flushPromises()
    await w.find('form').trigger('submit');await flushPromises()
    const calls=vi.mocked(learningApi.write).mock.calls
    expect(calls[0]![2]).toBe(calls[1]![2])
    expect(calls[0]![1]).toMatchObject({used_hint:null,self_assessment:null})
    expect(w.text()).toContain('本次复习已保存')
    w.unmount()
  })
  it('clears displayed reference after withdrawal while preserving local recall text',async()=>{
    const a=attempt()
    vi.mocked(learningApi.write).mockRejectedValue(new ApiError(409,'ANSWER_UNAVAILABLE','reference withdrawn'))
    const w=await render(LiveReviewView)
    await w.find('textarea').setValue('my temporary thought')
    await w.find('input[value="partial"]').setValue()
    vi.mocked(learningApi.attempt).mockResolvedValue({...a,reference_available:false,answer_version_id:null})
    await w.find('form').trigger('submit');await flushPromises()
    expect(w.find('textarea').element.value).toBe('my temporary thought')
    expect(w.text()).toContain('本次没有对照有效参考，仅记录你的自报结果')
    w.unmount()
  })
  it('keeps a conflicted note and only advances the edit baseline on explicit reload',async()=>{
    const note={id:'n',question_id:'q',question_version_id:'v',answer_version_id:null,note_kind:'question',row_version:1,body:'original'}
    vi.mocked(learningApi.write).mockRejectedValue(new ApiError(409,'VERSION_CONFLICT','conflict'))
    vi.mocked(learningApi.note).mockResolvedValue({...note,row_version:2,body:'other tab edit'})
    const w=await render(LearningNoteEditor,{questionId:'q',questionVersionId:'v',note})
    await w.find('textarea').setValue('my draft')
    await w.find('form').trigger('submit');await flushPromises()
    expect(w.find('textarea').element.value).toBe('my draft')
    await w.findAll('button').find(x=>x.text()==='保留草稿并读取服务器版本')!.trigger('click');await flushPromises()
    expect(w.find('textarea').element.value).toBe('my draft')
    expect(w.text()).toContain('other tab edit')
    await w.find('form').trigger('submit');await flushPromises()
    expect(vi.mocked(learningApi.write).mock.calls[1]![1]).toMatchObject({row_version:2,body:'my draft'})
    w.unmount()
  })
})
