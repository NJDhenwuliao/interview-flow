import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Drawer from '../MockLearningDrawer.vue'
import { mockInterviewApi as api } from '@/services/mockInterviewApi'
vi.mock('@/services/mockInterviewApi',()=>({mockInterviewApi:{explain:vi.fn(),explanation:vi.fn()}}))
let events:{onmessage?:((event:{data:string;lastEventId:string})=>void)}
beforeEach(()=>{
  vi.useFakeTimers();localStorage.clear();HTMLElement.prototype.scrollTo=vi.fn()
  vi.stubGlobal('EventSource',class {onmessage?: (event:{data:string;lastEventId:string})=>void;constructor(){events=this}close(){} })
  vi.mocked(api.explain).mockResolvedValue({id:'job'})
  vi.mocked(api.explanation).mockResolvedValue({status:'running',error_code:null,result:null,progress:'已经开始解释'})
})
afterEach(()=>{vi.useRealTimers();vi.unstubAllGlobals();vi.resetAllMocks()})
function render(){return mount(Drawer,{props:{sessionId:'s',rootId:'r',title:'缓存问题',open:true,cursor:20},global:{stubs:{Teleport:true,AnswerMarkdown:{props:['source'],template:'<div class="markdown">{{source}}</div>'}}}})}
it('streams the active job in a right drawer and preserves it when closed',async()=>{
  const w=render();await w.get('textarea').setValue('详细解释缓存');await w.get('form').trigger('submit');await flushPromises()
  expect(api.explain).toHaveBeenCalledWith('s','r','详细解释缓存',expect.any(String))
  expect(w.text()).toContain('已经开始解释')
  events.onmessage?.({lastEventId:'21',data:JSON.stringify({kind:'learning_progress',job_id:'other',data:{text:'不属于此任务'}})})
  expect(w.text()).not.toContain('不属于此任务')
  events.onmessage?.({lastEventId:'22',data:JSON.stringify({kind:'learning_progress',job_id:'job',data:{text:'实时追加的解释'}})})
  await flushPromises();expect(w.text()).toContain('实时追加的解释')
  await w.setProps({open:false});expect(w.get('aside').isVisible()).toBe(false)
  vi.mocked(api.explanation).mockResolvedValue({status:'succeeded',error_code:null,result:{body:'完整讲解'}})
  await vi.advanceTimersByTimeAsync(1600);await flushPromises();await w.setProps({open:true})
  expect(w.text()).toContain('完整讲解');expect(api.explain).toHaveBeenCalledTimes(1);w.unmount()
})
it('resizes by keyboard and retains independent topic drafts',async()=>{
  const w=render();await w.get('textarea').setValue('尚未发送的草稿')
  const before=Number(w.get('[role=separator]').attributes('aria-valuenow'))
  await w.get('[role=separator]').trigger('keydown',{key:'ArrowLeft'})
  expect(Number(w.get('[role=separator]').attributes('aria-valuenow'))).toBeGreaterThan(before)
  await w.setProps({rootId:'other',title:'另一个话题'});expect(w.get('textarea').element.value).toBe('')
  await w.get('textarea').setValue('另一段草稿');await w.setProps({rootId:'r'})
  expect(w.get('textarea').element.value).toBe('尚未发送的草稿')
  await w.get('[aria-label="关闭继续学习"]').trigger('click');expect(w.emitted('close')).toHaveLength(1);w.unmount()
})
it('clears provisional output after a failed generation and keeps the user question',async()=>{
  const w=render();await w.get('textarea').setValue('解释原理');await w.get('form').trigger('submit');await flushPromises()
  vi.mocked(api.explanation).mockResolvedValue({status:'outcome_unknown',error_code:'MODEL_OUTCOME_UNKNOWN',result:null})
  await vi.advanceTimersByTimeAsync(1600);await flushPromises()
  expect(w.text()).not.toContain('已经开始解释');expect(w.text()).toContain('未能确认结果');expect(w.text()).toContain('解释原理')
  expect(api.explain).toHaveBeenCalledTimes(1);w.unmount()
})
