import { afterEach, describe, expect, it, vi } from 'vitest'
import { extractionApi, extractionErrorMessage } from '../extractionApi'
afterEach(() => vi.unstubAllGlobals())

describe('extraction API contract', () => {
  it('explains old unknown validation and distinguishes new failures without requesting another model call', () => {
    expect(extractionErrorMessage('EXTRACTION_INVALID')).toContain('旧任务未记录')
    expect(extractionErrorMessage('EXTRACTION_INVALID')).toContain('无需再次获取图片或OCR')
    expect(extractionErrorMessage('EXTRACTION_INVALID_JSON')).toContain('JSON')
    expect(extractionErrorMessage('EXTRACTION_INVALID_FIELDS')).toContain('字段')
    expect(extractionErrorMessage('EXTRACTION_INVALID_EVIDENCE')).toContain('原文')
    expect(extractionErrorMessage('MODEL_OUTCOME_UNKNOWN')).toContain('可能已经计费')
  })
  it('preserves consent, source version and retry key', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{"id":"job"}'))
    vi.stubGlobal('fetch', fetcher)
    await extractionApi.create('source', { model_config_id: 'model', source_row_version: 7, consent: true }, 'retry-key')
    expect(fetcher).toHaveBeenCalledWith('/api/v1/sources/source/extractions', expect.objectContaining({
      method: 'POST', body: '{"model_config_id":"model","source_row_version":7,"consent":true}',
      headers: expect.objectContaining({ 'Idempotency-Key': 'retry-key', 'X-InterviewFlow-Request': '1' }),
    }))
  })
  it('does not retry a possibly billed failed probe', async () => {
    const fetcher = vi.fn().mockRejectedValue(new TypeError('network'))
    vi.stubGlobal('fetch', fetcher)
    await expect(extractionApi.probe('model')).rejects.toThrow('network')
    expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('surfaces optimistic review conflicts without substituting a new version', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      error: { code: 'VERSION_CONFLICT', message: 'draft changed' },
    }), { status: 409 }))
    vi.stubGlobal('fetch', fetcher)
    await expect(extractionApi.review('job', 5, 'draft', {
      schema_version: 1, is_interview: false, reason: '', cases: [],
    })).rejects.toMatchObject({ status: 409, code: 'VERSION_CONFLICT' })
    expect(JSON.parse(fetcher.mock.calls[0]![1].body).row_version).toBe(5)
  })
})
