import {flushPromises,mount} from '@vue/test-utils'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import {expect,it,vi} from 'vitest'
import LiveLearningView from '../LiveLearningView.vue'
import {learningApi} from '@/services/learningApi'
vi.mock('@/services/learningApi',async original=>({...await original<typeof import('@/services/learningApi')>(),learningApi:{overview:vi.fn().mockResolvedValue({}),reviews:vi.fn(),selection:vi.fn()}}))
vi.mock('@/services/libraryApi',async original=>({...await original<typeof import('@/services/libraryApi')>(),libraryApi:{terms:vi.fn().mockResolvedValue([])}}))
it('selects a page and all filtered questions without one-by-one clicks',async()=>{
  vi.mocked(learningApi.reviews).mockResolvedValue({items:[{id:'r1',question_id:'q1',title:'one'},{id:'r2',question_id:'q2',title:'two'}] as never,has_more:true})
  vi.mocked(learningApi.selection).mockResolvedValue({ids:['q1','q2','q3'],has_more:false})
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:LiveLearningView}]})
  await router.push('/')
  const w=mount(LiveLearningView,{global:{plugins:[createPinia(),router]}});await flushPromises()
  await w.findAll('button').find(b=>b.text()==='全选本页')!.trigger('click')
  expect(w.text()).toContain('已选 2 道')
  await w.findAll('button').find(b=>b.text()==='全选筛选结果')!.trigger('click');await flushPromises()
  expect(w.text()).toContain('已选 3 道')
  expect(learningApi.selection).toHaveBeenCalledWith(expect.any(Object),'reviews','due')
  await w.findAll('button').find(b=>b.text()==='清空选择')!.trigger('click')
  expect(w.text()).toContain('已选 0 道')
  w.unmount()
})
