import { afterEach, describe, expect, it, vi } from 'vitest'
import { liveApi } from '../liveApi'

afterEach(() => vi.unstubAllGlobals())

describe('live API contract', () => {
  it('sends JSON on logout so the server guard accepts it', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', fetcher)
    await liveApi.logout()
    expect(fetcher).toHaveBeenCalledWith('/api/v1/auth/logout', expect.objectContaining({
      credentials: 'same-origin', cache: 'no-store', body: '{}',
      headers: { 'X-InterviewFlow-Request': '1', 'Content-Type': 'application/json' },
    }))
  })

  it('preserves the supplied retry key and optimistic version', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    await liveApi.update('source', { title: 'T', raw_text: 'B', row_version: 4 }, 'same-key')
    expect(fetcher).toHaveBeenCalledWith('/api/v1/sources/source', expect.objectContaining({
      method: 'PATCH', body: '{"title":"T","raw_text":"B","row_version":4}',
      headers: expect.objectContaining({ 'Idempotency-Key': 'same-key' }),
    }))
  })

  it('notifies session expiry but not an incorrect login password', async () => {
    const listener = vi.fn()
    window.addEventListener('interviewflow:unauthorized', listener)
    try {
      vi.stubGlobal('fetch', vi.fn().mockImplementation(() => Promise.resolve(new Response(
        JSON.stringify({ error: { code: 'AUTH_REQUIRED', message: '登录失效' } }), { status: 401 },
      ))))
      await expect(liveApi.login('a@example.test', 'wrong')).rejects.toMatchObject({ status: 401 })
      expect(listener).not.toHaveBeenCalled()
      await expect(liveApi.me()).rejects.toMatchObject({ code: 'AUTH_REQUIRED' })
      expect(listener).toHaveBeenCalledOnce()
    } finally {
      window.removeEventListener('interviewflow:unauthorized', listener)
    }
  })

  it('never falls back to demo data on network errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network')))
    await expect(liveApi.sources(1, '')).rejects.toThrow('network')
  })

  it('preserves a rate limit wait time and ignores malformed retry headers', async () => {
    for (const [header, seconds] of [['42', 42], ['not-a-duration', null], ['0', null]] as const) {
      const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({
        error: { code: 'RATE_LIMITED', message: '测试次数过多' },
      }), { status: 429, headers: { 'Retry-After': header } }))
      vi.stubGlobal('fetch', fetcher)
      await expect(liveApi.me()).rejects.toMatchObject({ status: 429, retryAfter: seconds })
      expect(fetcher).toHaveBeenCalledTimes(1)
    }
  })
})
