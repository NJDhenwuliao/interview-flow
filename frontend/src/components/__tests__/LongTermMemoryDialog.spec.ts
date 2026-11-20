import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRouter, createMemoryHistory } from 'vue-router'
import LongTermMemoryDialog from '../LongTermMemoryDialog.vue'
import { longTermMemoryApi as api } from '@/services/longTermMemoryApi'
vi.mock('@/services/longTermMemoryApi',()=>({longTermMemoryApi:{list:vi.fn(),detail:vi.fn(),save:vi.fn(),remove:vi.fn(),settings:vi.fn(),saveSettings:vi.fn(),clear:vi.fn(),jobs:vi.fn()}}))
const item={id:'memory',kind:'preference' as const,topic:'示例语言',content:'优先Java',state:'active' as const,pinned:false,locked:true,origin:'manual' as const,row_version:1,updated_at:'2026-11-08T10:00:00Z'}
beforeEach(()=>{vi.mocked(api.settings).mockResolvedValue({revision:1,use_profile:true,use_memory:true,auto_record:true});vi.mocked(api.jobs).mockResolvedValue({items:[]});vi.mocked(api.list).mockResolvedValue({items:[item],next_cursor:null});vi.mocked(api.detail).mockResolvedValue({...item,evidence:[],history:[]})})
afterEach(()=>vi.resetAllMocks())
async function render(){const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:{template:'<div />'}}]});await router.push('/');const w=mount(LongTermMemoryDialog,{global:{plugins:[router]}});await flushPromises();return w}
describe('long term memory management',()=>{
 it('shows stored memories and opens evidence without navigating the page',async()=>{const w=await render();await w.get('.memory-select').trigger('click');await flushPromises();expect(w.text()).toContain('由你手动填写');expect(api.detail).toHaveBeenCalledWith('memory');w.unmount()})
 it('saves explicit manual memory with lock and retains form on failure',async()=>{const w=await render();await w.findAll('button').find(b=>b.text()==='新增记忆')!.trigger('click');await w.get('.memory-editor input[maxlength="120"]').setValue('代码语言');await w.get('.memory-editor textarea').setValue('使用Java示例');vi.mocked(api.save).mockRejectedValue(new Error('版本冲突'));await w.get('.memory-editor form').trigger('submit');await flushPromises();expect(api.save).toHaveBeenCalledWith(expect.any(String),expect.objectContaining({topic:'代码语言',content:'使用Java示例',locked:true}),undefined);expect(w.get('textarea').element.value).toBe('使用Java示例');expect(w.get('[role=alert]').text()).toContain('版本冲突');w.unmount()})
 it('changes persistent automatic-memory settings directly',async()=>{const w=await render();vi.mocked(api.saveSettings).mockResolvedValue({revision:2,use_profile:true,use_memory:true,auto_record:false});const checks=w.findAll('.memory-options input');await checks[2]!.setValue(false);await flushPromises();expect(api.saveSettings).toHaveBeenCalledWith({revision:1,use_profile:true,use_memory:true,auto_record:false});w.unmount()})
})
