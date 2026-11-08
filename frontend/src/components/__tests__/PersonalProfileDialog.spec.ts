import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PersonalProfileDialog from '../PersonalProfileDialog.vue'
import AccountMenu from '../AccountMenu.vue'
import { emptyProfile, profileApi } from '@/services/profileApi'
import { imageApi } from '@/services/imageApi'
vi.mock('@/services/profileApi',async original=>({...await original<typeof import('@/services/profileApi')>(), profileApi:{get:vi.fn(),save:vi.fn(),extract:vi.fn(),job:vi.fn(),cancel:vi.fn()}}))
vi.mock('@/services/imageApi',()=>({imageApi:{upload:vi.fn()}}))
const originalShow=HTMLDialogElement.prototype.showModal,originalClose=HTMLDialogElement.prototype.close
beforeEach(()=>{
  HTMLDialogElement.prototype.showModal=function(){this.open=true}
  HTMLDialogElement.prototype.close=function(){this.open=false}
  vi.mocked(profileApi.get).mockResolvedValue({data:emptyProfile(),row_version:0})
})
afterEach(()=>{HTMLDialogElement.prototype.showModal=originalShow;HTMLDialogElement.prototype.close=originalClose;document.body.innerHTML='';vi.clearAllMocks();vi.unstubAllGlobals()})
async function render(){
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:{template:'<p>test</p>'}}]});await router.push('/')
  const w=mount(PersonalProfileDialog,{attachTo:document.body,global:{plugins:[router]}});await flushPromises();return w
}
describe('personal learning profile',()=>{
  it('offers a peer menu entry and saves projects/open-source as explicit profile edits',async()=>{
    const menu=mount(AccountMenu,{props:{displayName:'用户',detail:'个人空间',canProfile:true}})
    await menu.find('button').trigger('click')
    const entry=menu.findAll('[role=menuitem]').find(b=>b.text().includes('个人信息'))!
    await entry.trigger('click');expect(menu.emitted('profile')).toHaveLength(1);menu.unmount()
    const w=await render()
    const labels=Array.from(document.querySelectorAll('.profile-form label'))
    const projects=labels.find(l=>l.textContent?.startsWith('项目经历'))!.querySelector('textarea')!
    projects.value='真实项目职责';projects.dispatchEvent(new Event('input',{bubbles:true}))
    const open=labels.find(l=>l.textContent?.startsWith('开源经历'))!.querySelector('textarea')!
    open.value='真实开源贡献';open.dispatchEvent(new Event('input',{bubbles:true}))
    vi.mocked(profileApi.save).mockResolvedValue({data:{...emptyProfile(),projects:projects.value,open_source:open.value},row_version:1})
    document.querySelector('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));await flushPromises()
    expect(profileApi.save).toHaveBeenCalledWith(expect.objectContaining({projects:'真实项目职责',open_source:'真实开源贡献'}),0)
    w.unmount()
  })
  it('keeps resume extraction as a reviewable draft instead of auto-saving',async()=>{
    const w=await render(),file=new File(['stub'],'resume.png',{type:'image/png'})
    const input=document.querySelector('input[type=file]')!
    Object.defineProperty(input,'files',{value:[file],configurable:true});input.dispatchEvent(new Event('change',{bubbles:true}));await flushPromises()
    vi.mocked(imageApi.upload).mockResolvedValue({id:'asset'})
    vi.mocked(profileApi.extract).mockResolvedValue({id:'job'})
    vi.mocked(profileApi.job).mockResolvedValue({id:'job',status:'succeeded',stage:'extract',error_code:null,image_count:1,recognized_count:1,
      proposal:{data:{...emptyProfile(),projects:'识别出的项目'},warnings:['核对日期']}})
    ;(Array.from(document.querySelectorAll('button')).find(b=>b.textContent==='识别并整理简历')!).click();await flushPromises()
    expect(profileApi.extract).toHaveBeenCalledWith(['asset'],expect.any(String))
    expect(document.body.textContent).toContain('核对日期')
    expect(profileApi.save).not.toHaveBeenCalled()
    vi.stubGlobal('confirm',vi.fn().mockReturnValue(true))
    ;(Array.from(document.querySelectorAll('button')).find(b=>b.textContent==='填入下方草稿并核对')!).click();await flushPromises()
    expect(Array.from(document.querySelectorAll('textarea')).some(t=>t.value==='识别出的项目')).toBe(true)
    expect(profileApi.save).not.toHaveBeenCalled();w.unmount()
  })
})
