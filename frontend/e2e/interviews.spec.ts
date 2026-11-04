import { expect, test, type Page } from '@playwright/test'

const target = { role: 'Agent开发工程师', company: '目标公司', employment: 'regular', recruitment: 'social',
  required_experience_months: 36, candidate_experience_months: 24, description: '', salary_context: '', topics: ['RAG'] }
const settings = { target, scope: { filters: {}, question_id: null, include_demo: false, include_automatic: false },
  mode: 'simulation', question_limit: 1, followup_limit: 0, minutes: 30, reference_ids: [], strategy: 'keyword',
  model_config_id: 'model', model_config_version: 1, scope_hash: '0'.repeat(64), embedding_config_id: null, embedding_config_version: null, allow_keyword_fallback: false }
const base = { id: 'demo-session', mode: 'simulation', status: 'draft', row_version: 1, settings, question_limit: 1,
  followup_limit: 0, call_count: 0, retry_count: 0, report_status: 'not_requested', plan_hash: null, plan_origin: null,
  current_item_id: null, current_item: null, model_available: true, model_config_id: 'model', config_version: 1,
  maximum_chat_calls: 3, error_code: null, blocked_stage: null, created_at: '2026-10-01T10:00:00Z' }
const model = { id: 'model', name: '用户的聊天配置', model: 'chosen-chat', base_url: 'https://api.example.com/v1',
  provider: 'openai_compatible', enabled: true, is_default: true, row_version: 1, key_hint: 'masked' }

async function stub(page: Page, initial: string) {
  let status = initial, rowVersion = 1, saved = '', answer = '', answerKey = ''
  const calls: string[] = []
  const item = () => ({ id: 'item', sequence_no: 1, kind: 'main', status: answer ? 'closed' : 'waiting',
    prompt_text: '如何设计可恢复的面试 Agent？', available: true, question_id: 'q', body: answer || null, submission_key: answerKey,
    evaluations: status === 'completed' ? [{ id: 'evaluation', limitations: '自编测试评价', assessments: [
      { id: 'assessment', dimension: 'expression', state: 'scored', score: 3, rationale: '解释了恢复边界', uncertainty: 'medium',
        answer_evidence: [{ kind: 'quote', char_start: 0, char_end: Array.from(answer).length, quote: answer }], references: [] }] }] : [] })
  const session = () => ({ ...base, status, row_version: rowVersion, plan_hash: status !== 'draft' ? '1'.repeat(64) : null,
    current_item_id: ['waiting_user', 'processing'].includes(status) ? 'item' : null,
    current_item: ['waiting_user', 'processing'].includes(status) ? item() : null, report_status: status === 'completed' ? 'ready' : 'not_requested' })
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '')
    const method = route.request().method()
    calls.push(method+' '+path)
    let body: unknown
    if (path === '/auth/me') body = { id: 'interview-user', workspace_id: 'workspace', display_name: '面试练习者', locale: 'zh-CN', timezone: 'Asia/Shanghai' }
    else if (path === '/model-configs') body = [model]
    else if (path === '/embedding-configs' || path === '/library-terms') body = []
    else if (path.endsWith('/state')) body = {question_id:'q',question_version_id:'v',row_version:0,is_favorite:false,self_assessment:'unstudied',review:null}
    else if (path.startsWith('/learning/')) body = {items:[],has_more:false}
    else if (path === '/references') body = { items: [], page: 1, has_more: false }
    else if (path === '/interviews/scope-preview') body = { scope_hash: '0'.repeat(64), candidate_count: 8, reference_count: 0, missing_indexes: 0, topics: ['Agent', 'RAG'] }
    else if (path === '/interviews') body = method === 'GET' ? { items: [session()], page: 1, has_more: false } : session()
    else if (path.endsWith('/plan')) body = { items: [{ ordinal: 1, depth: 'principles', state: 'selected' }], plan_hash: '1'.repeat(64), origin: 'model' }
    else if (path.endsWith('/items')) body = { items: ['draft','awaiting_confirmation'].includes(status) ? [] : [item()] }
    else if (path.endsWith('/draft')) {
      if (method === 'PUT') { saved = route.request().postDataJSON().body; rowVersion += 0 }
      body = { body: saved, row_version: saved ? 1 : 0 }
    } else if (path.endsWith('/answers')) {
      answer = route.request().postDataJSON().body; answerKey = route.request().headers()['idempotency-key'] || ''
      status = 'completed'; rowVersion++; body = session()
    } else if (path.endsWith('/prepare')) { status = 'awaiting_confirmation'; rowVersion++; body = session() }
    else if (path.endsWith('/confirm-plan')) { status = 'waiting_user'; rowVersion++; body = session() }
    else if (path.endsWith('/report')) body = { status: 'ready', error_code: null,
      facts: { asked: 1, main_questions: 1, followups: 0, skipped: 0, answered: 1 },
      report: { id: 'report', summary: {}, result: { suggestions: [{ text: '继续练习恢复边界', assessment_ids: ['assessment'] }], limitations: '尚未人工校准' } },
      usage: { attempts: 3, unknown_attempts: 0, known_tokens: 30, unreported_usage: 0, cost: null } }
    else if (path === '/interviews/demo-session') body = session()
    else throw new Error(`Unexpected interview API request ${method} ${path}`)
    await route.fulfill({ json: body })
  })
  return calls
}

test('live setup requires explicit preview and fits desktop and mobile', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  const calls = await stub(page, 'draft')
  for (const width of [1440, 768, 390, 360]) {
    await page.setViewportSize({ width, height: 1000 })
    await page.goto('/interviews/new')
    await page.getByLabel('目标岗位 *', { exact: true }).fill('Agent开发工程师')
    await page.getByLabel('岗位要求经验', { exact: true }).fill('3')
    await page.getByLabel('岗位要求经验单位', { exact: true }).selectOption('month')
    await expect(page.getByLabel('岗位要求经验', { exact: true })).toHaveValue('36')
    await page.getByLabel('你的实际经验', { exact: true }).fill('1.5')
    await expect(page.getByText('相当于 18 个月', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: '保存设置并查看外发确认' })).toBeDisabled()
    await page.getByRole('button', { name: '无费用检查范围' }).click()
    await expect(page.getByText('8 道有效候选题')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
    await page.screenshot({ path: test.info().outputPath(`interview-setup-${width}.png`), fullPage: true })
  }
  expect(calls.some(c => c.endsWith('/prepare'))).toBe(false)
  expect(errors).toEqual([])
})

test('live interview goes through consent, hidden plan, formal answer and cited report', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  await stub(page, 'draft')
  await page.goto('/interviews/demo-session')
  await expect(page.getByRole('button', { name: '确认并制定计划' })).toBeDisabled()
  await page.getByLabel('我确认上述外发范围，并知悉第三方模型可能计费').check()
  await page.getByRole('button', { name: '确认并制定计划' }).click()
  await expect(page.getByText('本次覆盖计划')).toBeVisible()
  await expect(page.getByText('如何设计可恢复的面试 Agent？')).toHaveCount(0)
  await page.getByRole('button', { name: '确认计划并开始' }).click()
  await expect(page.getByText('如何设计可恢复的面试 Agent？')).toBeVisible()
  await page.getByLabel('你的回答', { exact: true }).fill('😀我会先落盘结果，再发布状态。')
  await expect(page.getByText('草稿已保存（保留7天）')).toBeVisible()
  for (const width of [1440, 390, 360]) {
    await page.setViewportSize({ width, height: 1000 })
    await expect(page.getByRole('heading', { name: '本次练习', exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
    await page.screenshot({ path: test.info().outputPath(`interview-session-${width}.png`), fullPage: true })
  }
  await page.getByRole('button', { name: '正式提交 · Ctrl+Enter' }).click()
  await page.getByRole('link', { name: '查看本次复盘' }).click()
  await expect(page.getByText('继续练习恢复边界')).toBeVisible()
  await expect(page.getByText('3 / 4')).toBeVisible()
  await page.getByText('查看回答证据与技术依据').click()
  await expect(page.locator('blockquote')).toContainText('先落盘结果')
  for (const width of [1440, 390, 360]) {
    await page.setViewportSize({ width, height: 1000 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
    await page.screenshot({ path: test.info().outputPath(`interview-report-${width}.png`), fullPage: true })
  }
  expect(errors).toEqual([])
})
