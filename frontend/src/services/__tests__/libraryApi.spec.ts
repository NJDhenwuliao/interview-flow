import { afterEach, describe, expect, it, vi } from 'vitest'
import { emptyFilters, libraryApi, libraryQuery, parseLibraryQuery } from '../libraryApi'
afterEach(() => vi.unstubAllGlobals())
describe('targeted library contracts', () => {
  it('roundtrips unknown values, demo false and page through the URL', () => {
    const filters = { ...emptyFilters(), employment: 'unknown', demo: 'false', search: 'SQL & 索引', topic: '数据库' }
    const query = libraryQuery(filters, 3)
    expect(parseLibraryQuery(query)).toEqual({ filters, page: 3 })
    expect(query).not.toHaveProperty('company_id')
    expect(parseLibraryQuery({ page: 'NaN' }).page).toBe(1)
  })
  it('passes filter parameters without treating unknown as regular', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{"items":[],"total":0}'))
    vi.stubGlobal('fetch', fetcher)
    await libraryApi.list({ ...emptyFilters(), employment: 'unknown', demo: 'false' }, 2)
    expect(fetcher.mock.calls[0]![0]).toBe('/api/v1/questions?employment=unknown&demo=false&page=2')
  })
  it('sends both optimistic versions and stable merge key', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    const body = { row_version: 3, source_question_id: 'source', source_row_version: 5, reason: '核对' }
    await libraryApi.merge('target', body, 'same-key')
    expect(fetcher).toHaveBeenCalledWith('/api/v1/questions/target/merge', expect.objectContaining({
      body: JSON.stringify(body), headers: expect.objectContaining({ 'Idempotency-Key': 'same-key' }),
    }))
  })
})
