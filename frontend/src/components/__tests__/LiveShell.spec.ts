import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LiveShell from '../LiveShell.vue'
import { useAuthStore } from '@/stores/auth'
import { useModelSettingsStore } from '@/stores/modelSettings'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
import { liveApi } from '@/services/liveApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { retrievalApi } from '@/services/retrievalApi'
import { profileApi, emptyProfile } from '@/services/profileApi'
vi.mock('@/services/profileApi', async original => ({ ...await original<typeof import('@/services/profileApi')>(), profileApi: { get: vi.fn() } }))

vi.mock('@/services/mode', () => ({ isMock: false }))
vi.mock('@/services/liveApi', () => ({
  liveApi: { logout: vi.fn(), me: vi.fn() }, ApiError: class extends Error {},
}))
vi.mock('@/services/extractionApi', () => ({
  extractionApi: { models: vi.fn(), saveModel: vi.fn(), deleteModel: vi.fn(), probe: vi.fn() },
}))
vi.mock('@/services/retrievalApi', () => ({
  retrievalApi: { configs: vi.fn(), saveConfig: vi.fn(), removeConfig: vi.fn() },
}))

const wrappers: VueWrapper[] = []
const originalShow = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
const onChatChange = vi.fn()
const user = { id: 'user-a', workspace_id: 'workspace-a', display_name: '测试用户', locale: 'zh-CN', timezone: 'Asia/Shanghai' }
const model: ModelConfig = { id: 'model-a', name: '工作模型', provider: 'openai_compatible',
  base_url: 'https://api.example.com/v1', model: 'chat-model', key_hint: '***', is_default: true, enabled: true, row_version: 1 }
const BusinessPage = defineComponent({
  setup() {
    useModelConfigUpdates('chat', onChatChange)
    return { openSettings: useModelSettings() }
  },
  template: '<section><h1>业务页面</h1><input aria-label="业务草稿" /><button @click="openSettings">配置模型</button></section>',
})

async function render() {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.accept(user)
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/materials', component: BusinessPage, meta: { title: '我的资料' } },
    { path: '/workspace', component: { template: '<h1>工作台</h1>' } },
    { path: '/login', component: { template: '<h1>登录</h1>' } },
  ] })
  await router.push('/materials?source=original')
  const wrapper = mount(LiveShell, { attachTo: document.body, global: { plugins: [pinia, router] } })
  wrappers.push(wrapper)
  await flushPromises()
  return { wrapper, router, auth, settings: useModelSettingsStore(pinia) }
}
async function open(wrapper: VueWrapper) {
  await wrapper.find('button[aria-haspopup=menu]').trigger('click')
  await wrapper.find('button[role=menuitem]').trigger('click')
  await flushPromises()
}
beforeEach(() => {
  vi.mocked(profileApi.get).mockResolvedValue({ data: emptyProfile(), row_version: 0 })
  vi.mocked(extractionApi.models).mockResolvedValue([])
  vi.mocked(retrievalApi.configs).mockResolvedValue([])
  // jsdom does not emulate the native top-layer dialog.
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true,
    value: function (this: HTMLDialogElement) { this.open = true } })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', { configurable: true,
    value: function (this: HTMLDialogElement) { this.open = false } })
  vi.stubGlobal('confirm', vi.fn().mockReturnValue(false))
})
afterEach(() => {
  wrappers.splice(0).forEach(wrapper => wrapper.unmount())
  document.body.innerHTML = ''
  for (const [key, descriptor] of [['showModal', originalShow], ['close', originalClose]] as const) {
    if (descriptor) Object.defineProperty(HTMLDialogElement.prototype, key, descriptor)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, key)
  }
  vi.restoreAllMocks(); vi.clearAllMocks(); vi.unstubAllGlobals()
})

describe('account menu and model settings dialog', () => {
  it('opens the personal profile from the actual shell menu', async () => {
    const { wrapper } = await render()
    await wrapper.find('button[aria-haspopup=menu]').trigger('click')
    await wrapper.findAll('[role=menuitem]').find(item => item.text().includes('个人信息'))!.trigger('click')
    await flushPromises()
    expect(wrapper.find('dialog[open]').exists()).toBe(true)
    expect(wrapper.find('dialog h2').text()).toBe('个人信息')
    expect(profileApi.get).toHaveBeenCalledOnce()
  })
  it('shows the real identity at top right and closes the menu with Escape or an outside click', async () => {
    const { wrapper } = await render()
    expect(wrapper.find('header .account-name').text()).toBe(user.display_name)
    expect(wrapper.find('header .account-avatar').text()).toBe('测')
    expect(wrapper.find('aside a[href="/settings"]').exists()).toBe(false)
    const trigger = wrapper.find('button[aria-haspopup=menu]')
    await trigger.trigger('click')
    expect(trigger.attributes('aria-expanded')).toBe('true')
    await wrapper.find('[role=menu]').trigger('keydown', { key: 'Escape' })
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(trigger.element)
    await trigger.trigger('click')
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(wrapper.find('[role=menu]').exists()).toBe(false)
  })

  it('opens from the business page without navigation or loss of its draft', async () => {
    const { wrapper, router } = await render()
    await wrapper.find('input[aria-label="业务草稿"]').setValue('尚未保存的面经')
    const input = wrapper.find('input[aria-label="业务草稿"]').element
    await wrapper.findAll('main button').find(button => button.text() === '配置模型')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('dialog[open]').exists()).toBe(true)
    expect(router.currentRoute.value.fullPath).toBe('/materials?source=original')
    await wrapper.find('button[aria-label="关闭对话框"]').trigger('click')
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="业务草稿"]').element).toBe(input)
    expect((input as HTMLInputElement).value).toBe('尚未保存的面经')
  })

  it('preserves drafts and keys when closing is cancelled, clears them after confirmed close', async () => {
    const { wrapper } = await render()
    await open(wrapper)
    await wrapper.find('dialog input[type=password]').setValue('unsaved-test-secret')
    await wrapper.find('button[aria-label="关闭对话框"]').trigger('click')
    expect(window.confirm).toHaveBeenCalledTimes(1)
    expect(wrapper.find<HTMLInputElement>('dialog input[type=password]').element.value).toBe('unsaved-test-secret')
    vi.mocked(window.confirm).mockReturnValue(true)
    await wrapper.find('dialog').trigger('cancel')
    expect(wrapper.find('dialog').exists()).toBe(false)
    await open(wrapper)
    expect(wrapper.find<HTMLInputElement>('dialog input[type=password]').element.value).toBe('')
  })

  it('keeps the Embedding draft across tab switches and protects non-secret form changes', async () => {
    const { wrapper } = await render()
    await open(wrapper)
    await wrapper.findAll('[role=tab]').find(t => t.text().includes('Embedding'))!.trigger('click')
    await wrapper.find('.embedding-settings input').setValue('新的语义检索配置')
    await wrapper.findAll('[role=tab]')[0]!.trigger('click')
    await wrapper.find('button[aria-label="关闭对话框"]').trigger('click')
    expect(wrapper.find('dialog[open]').exists()).toBe(true)
    expect(window.confirm).toHaveBeenCalledTimes(1)
    await wrapper.findAll('[role=tab]').find(t => t.text().includes('Embedding'))!.trigger('click')
    expect(wrapper.find<HTMLInputElement>('.embedding-settings input').element.value).toBe('新的语义检索配置')
  })

  it('prevents closing and navigation during save, then refreshes only the model list', async () => {
    const { wrapper, router, settings } = await render()
    await open(wrapper)
    let finish!: (value: ModelConfig) => void
    vi.mocked(extractionApi.saveModel).mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await wrapper.find('dialog input[placeholder="工作用模型"]').setValue('工作模型')
    await wrapper.find('dialog input[type=password]').setValue('offline-secret')
    await wrapper.find('dialog form').trigger('submit')
    await wrapper.find('button[aria-label="关闭对话框"]').trigger('click')
    expect(wrapper.text()).toContain('请等待操作完成后关闭')
    await router.push('/workspace')
    expect(router.currentRoute.value.path).toBe('/materials')
    expect(window.confirm).not.toHaveBeenCalled()
    vi.mocked(extractionApi.models).mockResolvedValue([model])
    finish(model); await flushPromises()
    expect(settings.chatRevision).toBe(1)
    expect(onChatChange).toHaveBeenCalledTimes(1)
    expect(wrapper.find<HTMLInputElement>('dialog input[type=password]').element.value).toBe('')
    expect(extractionApi.probe).not.toHaveBeenCalled()
    await wrapper.find('button[aria-label="关闭对话框"]').trigger('click')
    expect(wrapper.find('dialog').exists()).toBe(false)
  })

  it('does not discard settings when a business page rejects navigation', async () => {
    const { wrapper, router } = await render()
    await open(wrapper)
    await wrapper.find('dialog input[placeholder="工作用模型"]').setValue('未保存配置')
    vi.mocked(window.confirm).mockReturnValue(true)
    const stop = router.beforeEach(() => false)
    await router.push('/workspace')
    expect(router.currentRoute.value.path).toBe('/materials')
    expect(wrapper.find<HTMLInputElement>('dialog input[placeholder="工作用模型"]').element.value).toBe('未保存配置')
    stop()
  })

  it('immediately unmounts private forms on session expiry and ignores a late save response', async () => {
    const { wrapper, auth, settings } = await render()
    await open(wrapper)
    let finish!: (value: ModelConfig) => void
    vi.mocked(extractionApi.saveModel).mockImplementation(() => new Promise(resolve => { finish = resolve }))
    await wrapper.find('dialog input[type=password]').setValue('offline-secret')
    await wrapper.find('dialog form').trigger('submit')
    window.dispatchEvent(new Event('interviewflow:unauthorized'))
    await flushPromises()
    expect(auth.user).toBeNull()
    expect(settings.visible).toBe(false)
    expect(wrapper.find('dialog').exists()).toBe(false)
    finish(model); await flushPromises()
    expect(settings.chatRevision).toBe(0)
    expect(wrapper.text()).not.toContain('工作模型')
  })

  it('keeps failed logout visible and clears the authenticated shell after successful retry', async () => {
    const { wrapper, auth } = await render()
    vi.mocked(liveApi.logout).mockRejectedValueOnce(new Error('offline'))
    await wrapper.find('button[aria-haspopup=menu]').trigger('click')
    await wrapper.find('.account-logout').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=alert]').text()).toContain('退出未完成')
    expect(auth.user?.id).toBe(user.id)
    vi.mocked(liveApi.logout).mockResolvedValue(undefined)
    await wrapper.find('button[aria-haspopup=menu]').trigger('click')
    await wrapper.find('.account-logout').trigger('click')
    await flushPromises()
    expect(auth.user).toBeNull()
    expect(wrapper.find('.account-trigger').exists()).toBe(false)
  })
})
