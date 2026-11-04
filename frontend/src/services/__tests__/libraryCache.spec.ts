import { createPinia, setActivePinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { libraryApi, emptyFilters } from '../libraryApi'
import { invalidateLibraryCache } from '../libraryCache'
import { useAuthStore } from '@/stores/auth'

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })
describe('private library memory cache', () => {
  it('reuses a page, isolates users, and refreshes after writes or expiry', async () => {
    setActivePinia(createPinia())
    const auth = useAuthStore()
    const user = (id: string) => ({ id, workspace_id: id, display_name: id, locale: 'zh-CN', timezone: 'Asia/Shanghai' })
    auth.accept(user('first'))
    const fetcher = vi.fn().mockImplementation(async () => new Response(JSON.stringify({
      items: [{ id: 'q', title: 'original' }], total: 1, page: 1, has_more: false,
    })))
    vi.stubGlobal('fetch', fetcher)
    const initial = await libraryApi.list(emptyFilters(), 1)
    initial.items[0]!.title = 'local edit'
    expect((await libraryApi.list(emptyFilters(), 1)).items[0]!.title).toBe('original')
    expect(fetcher).toHaveBeenCalledTimes(1)
    invalidateLibraryCache()
    await libraryApi.list(emptyFilters(), 1)
    expect(fetcher).toHaveBeenCalledTimes(2)
    auth.accept(user('second'))
    await libraryApi.list(emptyFilters(), 1)
    expect(fetcher).toHaveBeenCalledTimes(3)
    vi.useFakeTimers(); vi.setSystemTime(Date.now() + 300001)
    await libraryApi.list(emptyFilters(), 1)
    expect(fetcher).toHaveBeenCalledTimes(4)
  })
})
