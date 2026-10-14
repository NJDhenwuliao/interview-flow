import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { randomUUID } from 'node:crypto'

// No API route mocks: all requests pass through Vite to the restricted FastAPI
// test server, real PostgreSQL and restricted Worker. Only model HTTP is replaced.
const origin = 'http://127.0.0.1:5175'
async function api(request: APIRequestContext, path: string, body?: unknown, method = 'POST') {
  const response = await request.fetch(`${origin}/api/v1${path}`, {
    method: body === undefined ? 'GET' : method, data: body,
    headers: { Origin: origin, 'X-InterviewFlow-Request': '1', 'Idempotency-Key': randomUUID() },
  })
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBe(true)
  return response.status() === 204 ? null : response.json()
}
async function seed(page: Page) {
  await api(page.request, '/auth/register', { email: `${randomUUID()}@example.test`, display_name: '离线学习者',
    password: 'synthetic browser password' })
  const model = await api(page.request, '/model-configs', { name: '离线兼容模型', provider: 'openai_compatible',
    base_url: 'https://api.example.com/v1', model: 'synthetic-chat', api_key: 'offline-only-model-key', is_default: true })
  const source = await api(page.request, '/sources', { title: '自编面经', raw_text: '某公司后端一面：解释事务隔离。😀如何排查死锁？',
    is_demo: true, authorization_ack: true })
  const extraction = await api(page.request, `/sources/${source.id}/extractions`, {
    source_row_version: source.row_version, model_config_id: model.id, consent: true })
  await expect.poll(async () => (await api(page.request, `/extractions/${extraction.id}`)).status).toBe('awaiting_review')
  const job = await api(page.request, `/extractions/${extraction.id}`)
  await api(page.request, `/extractions/${job.id}/review`, { row_version: job.row_version, action: 'approve', result: job.model_result })
  const questions = await api(page.request, '/questions')
  const question = questions.items.find((q: { title: string }) => q.title.includes('事务'))
  const reference = await api(page.request, '/references', { title: '自编事务参考', raw_text: '事务隔离控制并发读写的可见性。隔离级别和数据库实现有关。',
    technology: '数据库', tech_version: '测试版本', license_note: '自编合成测试', authorization_ack: true })
  const preview = await api(page.request, `/questions/${question.id}/answer-preview`, { reference_ids: [reference.id] })
  const task = await api(page.request, `/questions/${question.id}/answer-jobs`, {
    reference_ids: [reference.id], preview_hash: preview.preview_hash, model_config_id: model.id, consent: true })
  await expect.poll(async () => (await api(page.request, `/answer-jobs/${task.id}`)).status).toBe('succeeded')
  const answer = await api(page.request, `/answer-jobs/${task.id}`)
  return { question, reference, answerId: answer.answer_id }
}
async function selectQuestion(page: Page) {
  const text = page.locator('.question-reading-card .study-text')
  await text.evaluate(node => {
    const range = document.createRange()
    range.setStart(node.firstChild!, 2); range.setEnd(node.firstChild!, 6)
    const selection = window.getSelection()!
    selection.removeAllRanges(); selection.addRange(range)
  })
  await text.dispatchEvent('pointerup')
  await page.locator('.selection-tools').getByRole('button', { name: '解释', exact: true }).click()
  await expect(page.getByRole('heading', { name: '学习助手', exact: true })).toBeVisible()
}
async function prepareSend(page: Page, question: string, grounded: boolean) {
  const assistant = page.locator('.study-assistant')
  await assistant.locator('.reference-choice > summary').click()
  if (grounded) await assistant.getByLabel('自编事务参考', { exact: false }).check()
  else await assistant.getByLabel('通用解释（未由资料核对）', { exact: true }).check()
  await assistant.getByLabel('学习提问').fill(question)
  await assistant.getByRole('button', { name: '查看发送内容', exact: false }).click()
  await assistant.getByLabel('同意将上述内容发送给所选供应商，可能产生费用。').check()
  await assistant.getByRole('button', { name: '发送', exact: true }).click()
}
test('real selection → fixed evidence → persisted reply → linked note, desktop and mobile', async ({ page }) => {
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message))
  const data = await seed(page)
  await page.goto(`/explore/questions/${data.question.id}`)
  await selectQuestion(page)
  await expect(page.locator('.study-context')).toContainText('事务隔离')
  await page.getByLabel('学习提问').fill('保留我的学习草稿')
  await page.locator('.study-assistant').getByRole('button', { name: '设置', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '模型设置' })).toBeVisible()
  await page.getByRole('dialog', { name: '模型设置' }).getByLabel('关闭对话框').click()
  await expect(page.getByLabel('学习提问')).toHaveValue('保留我的学习草稿')
  await prepareSend(page, '请解释事务隔离，并举一个例子。', true)
  await expect(page.getByText('隔离级别控制并发事务之间的可见性，这是离线测试解释。', { exact: true })).toBeVisible()
  const assistant = page.locator('.study-assistant')
  await assistant.getByText('[E1] 查看依据', { exact: true }).click()
  await expect(assistant.locator('.study-citation')).toContainText('自编事务参考')
  for (const width of [1440, 1280, 768, 360]) {
    await page.setViewportSize({ width, height: 1000 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
    await expect(assistant.getByLabel('学习提问')).toBeVisible()
    await page.screenshot({ path: test.info().outputPath(`study-${width}.png`), fullPage: true })
  }
  await assistant.getByRole('button', { name: '整理为笔记' }).click()
  await assistant.getByLabel('助手笔记内容').fill('我的理解：先说明可见性，再说明实现与取舍。')
  await assistant.getByRole('button', { name: '保存笔记', exact: true }).click()
  await expect(assistant.getByRole('status').filter({ hasText: '已保存到我的笔记' })).toBeVisible()
  const notes = await api(page.request, `/learning/notes?question_id=${data.question.id}`)
  expect(notes.items).toHaveLength(1)
  expect(notes.items[0].source_mode).toBe('linked')
  // Close is only a UI action; reopen uses persisted discussion.
  await assistant.getByLabel('关闭学习助手').click()
  await page.getByRole('button', { name: '最近讨论', exact: true }).click()
  await page.locator('.history-row > button').first().click()
  await expect(page.locator('.study-message.assistant')).toContainText('离线测试解释')
  await api(page.request, `/references/${data.reference.id}?row_version=${data.reference.row_version}`, {}, 'DELETE')
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(page.locator('.study-message.assistant')).toHaveCount(0)
  expect((await api(page.request, `/learning/notes?question_id=${data.question.id}`)).items).toHaveLength(0)
  expect(errors).toEqual([])
})
test('unknown outcome waits for explicit retry, preserving one user message', async ({ page }) => {
  const data = await seed(page)
  await page.goto(`/explore/questions/${data.question.id}`)
  await selectQuestion(page)
  await prepareSend(page, `请解释事务隔离，模拟结果未知。${randomUUID()}`, false)
  await expect(page.getByText('结果未知，可能已计费', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '准备主动重试', exact: false }).click()
  const assistant = page.locator('.study-assistant')
  await assistant.getByRole('button', { name: '查看发送内容', exact: false }).click()
  await assistant.getByLabel('同意将上述内容发送给所选供应商，可能产生费用。').check()
  await assistant.getByRole('button', { name: '确认重试', exact: true }).click()
  await expect(assistant.locator('.study-message.assistant')).toContainText('离线测试解释')
  await expect(assistant.locator('.study-message.user')).toHaveCount(1)
})
test('answer paragraph export can become an independent note before deleting its discussion', async ({ page }) => {
  const data = await seed(page)
  await page.goto(`/explore/questions/${data.question.id}`)
  await page.getByRole('button', { name: '展开答案', exact: true }).click()
  await page.getByRole('button', { name: '问AI · 这段解释', exact: true }).first().click()
  await expect(page.locator('.study-context')).toContainText('隔离级别')
  await prepareSend(page, '解释事务隔离的工程取舍。', true)
  const assistant = page.locator('.study-assistant')
  await expect(assistant.locator('.study-message.assistant')).toBeVisible()
  await assistant.getByRole('button', { name: '整理为笔记' }).click()
  await assistant.getByLabel('助手笔记内容').fill('我已核对并整理的独立理解')
  await assistant.getByRole('button', { name: '保存笔记', exact: true }).click()
  await expect(assistant.getByText('已保存到我的笔记', { exact: false })).toBeVisible()
  await assistant.getByLabel('关闭学习助手').click()
  await page.goto('/learning')
  await page.getByRole('button', { name: '学习笔记', exact: true }).click()
  await page.getByRole('button', { name: '编辑笔记', exact: true }).click()
  await page.getByLabel('转为独立笔记，解除助手来源关联').check()
  await page.getByRole('button', { name: '保存笔记', exact: true }).click()
  await expect(page.locator('.note-editor')).toHaveCount(0)
  await page.goto(`/explore/questions/${data.question.id}`)
  await page.getByRole('button', { name: '最近讨论', exact: true }).click()
  page.once('dialog', dialog => dialog.accept())
  await page.getByLabel('删除讨论', { exact: true }).click()
  await expect(page.locator('.history-row')).toHaveCount(0)
  const notes = await api(page.request, `/learning/notes?question_id=${data.question.id}`)
  expect(notes.items[0].source_mode).toBe('independent')
  expect(notes.items[0].body).toBe('我已核对并整理的独立理解')
})
test('lost send response recovers its real durable receipt after reload', async ({ page }) => {
  const data = await seed(page)
  await page.goto(`/explore/questions/${data.question.id}`)
  await selectQuestion(page)
  // Fault injection forwards to the real API, then drops only the response.
  await page.route('**/api/v1/study/threads/*/messages', async route => {
    if (route.request().method() === 'POST') {
      const result = await route.fetch()
      expect(result.status()).toBe(202)
      await route.abort('failed')
    } else await route.continue()
  })
  await prepareSend(page, '请解释事务隔离，验证响应丢失恢复。', false)
  await expect(page.getByRole('button', { name: '恢复上次发送', exact: true })).toBeVisible()
  await page.unroute('**/api/v1/study/threads/*/messages')
  await page.reload()
  await page.getByRole('button', { name: '最近讨论', exact: true }).click()
  await expect(page.getByRole('button', { name: '恢复上次发送', exact: true })).toHaveCount(0)
  await page.locator('.history-row > button').first().click()
  await expect(page.locator('.study-message.assistant')).toBeVisible()
  await expect(page.locator('.study-message.user')).toHaveCount(1)
})
