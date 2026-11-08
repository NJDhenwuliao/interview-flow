import {mount,flushPromises} from '@vue/test-utils'
import {afterEach,expect,it,vi} from 'vitest'
import BatchAnswerDialog from '../BatchAnswerDialog.vue'
import {answerApi} from '@/services/answerApi'
vi.mock('@/services/answerApi',async original=>({...await original<typeof import('@/services/answerApi')>(),answerApi:{generateBatch:vi.fn(),job:vi.fn()}}))
afterEach(()=>vi.clearAllMocks())
it('requires an explicit batch action, warns about cost, and retains key after an unknown submission',async()=>{
  const questions=Array.from({length:6},(_,i)=>({id:String(i),title:'题目'+i,question_version_id:'v'+i,row_version:1,version_no:1,question_kind:'concept' as const,topic_labels:[],created_at:''}))
  const w=mount(BatchAnswerDialog,{props:{questions},global:{stubs:{RouterLink:true}}})
  expect(w.text()).toContain('Token 消耗和费用')
  expect(answerApi.generateBatch).not.toHaveBeenCalled()
  vi.mocked(answerApi.generateBatch).mockRejectedValueOnce(new Error('response lost')).mockResolvedValue({items:questions.map(q=>({question_id:q.id,status:'rejected',message:'今日预算已用完'}))})
  const submit=()=>w.findAll('button').find(b=>b.text().startsWith('开始生成'))!
  await submit().trigger('click');await flushPromises()
  const key=vi.mocked(answerApi.generateBatch).mock.calls[0]![1]
  await submit().trigger('click');await flushPromises()
  expect(vi.mocked(answerApi.generateBatch).mock.calls[1]![1]).toBe(key)
  expect(w.text()).toContain('今日预算已用完')
  w.unmount()
})
