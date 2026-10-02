import { expect, test } from '@playwright/test'

const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a+1sAAAAASUVORK5CYII='
const config = (purpose: string) => ({ id: purpose, purpose, name: purpose === 'vision' ? '截图识别' : '文本整理',
  model: 'offline-test', base_url: 'https://api.example.test/v1', provider: 'openai_compatible',
  enabled: true, is_default: true, row_version: 1, key_hint: 'masked' })
test('image upload and paste retain order and draft through model settings, then track durable task', async ({ page }) => {
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message))
  let submitted = false
  let uploaded = 0
  const task = { id: 'task', title: '图片面经', mode: 'automatic', status: 'queued', row_version: 1,
    document_id: null, extraction_job_id: null, extraction_status: null, duplicate_document_id: null,
    error_code: null, warnings: [], created_at: '2026-10-01T00:00:00Z', items: [] }
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    let body: unknown
    if (path.endsWith('/auth/me')) body = { id: 'u', workspace_id: 'w', display_name: '学习者' }
    else if (path.endsWith('/model-configs')) body = [config('chat'), config('vision')]
    else if (path.endsWith('/embedding-configs')) body = []
    else if (path.endsWith('/sources')) body = { items: [], total: 0, page: 1, page_size: 20 }
    else if (path.endsWith('/image-assets')) {
      expect(method).toBe('POST'); expect(route.request().headers()['content-type']).toContain('multipart/form-data')
      body = { id: `asset-${++uploaded}` }
    } else if (path.endsWith('/image-imports') && method === 'POST') {
      const input = route.request().postDataJSON()
      expect(input.asset_ids).toEqual(['asset-1', 'asset-2'])
      expect(input.vision_config_id).toBe('vision'); expect(input.chat_config_id).toBe('chat')
      expect(input.consent).toBe(true); submitted = true; body = { id: task.id }
    } else if (path.endsWith('/image-imports')) body = { items: submitted ? [task] : [], has_more: false, page: 1 }
    else if (path.endsWith('/image-imports/task')) body = task
    else throw new Error(`Unexpected request ${path}`)
    await route.fulfill({ json: body })
  })
  await page.goto('/materials')
  await page.getByRole('button', { name: '图片录入', exact: true }).click()
  await page.locator('input[type=file]').setInputFiles({ name: 'first.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') })
  await page.locator('.drop-zone').evaluate((el, bytes) => {
    const data = new DataTransfer()
    data.items.add(new File([Uint8Array.from(atob(bytes), c => c.charCodeAt(0))], 'pasted.png', { type: 'image/png' }))
    el.dispatchEvent(new ClipboardEvent('paste', { bubbles: true, clipboardData: data }))
  }, png)
  await expect(page.locator('.image-card')).toHaveCount(2)
  await page.getByLabel('面经标题 *', { exact: true }).fill('图片面经')
  await page.getByRole('button', { name: '打开模型设置', exact: true }).click()
  const settings = page.getByRole('dialog', { name: '模型设置', exact: true })
  await settings.getByRole('tab', { name: '图片识别', exact: true }).click()
  await expect(settings.getByLabel('视觉模型名称', { exact: true })).toBeVisible()
  await settings.getByRole('button', { name: '关闭对话框', exact: true }).click()
  await expect(page.getByLabel('面经标题 *', { exact: true })).toHaveValue('图片面经')
  await expect(page.locator('.image-card')).toHaveCount(2)
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1000 })
    await page.evaluate(() => window.scrollTo(0, 0))
    if (width < 760) await expect(page.locator('.sidebar')).not.toBeInViewport()
    expect(await page.locator('.image-section').evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
    await page.screenshot({ path: test.info().outputPath(`image-import-${width}.png`), fullPage: true })
  }
  await page.getByLabel(/这些图片属于同一篇面经/).check()
  await page.getByLabel(/我有权使用这些内容，同意私有保存/).check()
  await page.getByLabel(/我同意向所选图片模型发送图片/).check()
  await page.getByRole('button', { name: '开始识别与整理', exact: true }).click()
  await expect(page.getByText('导入已登记，关闭页面也会继续。图片识别完成后将自动进入文本整理。')).toBeVisible()
  await expect(page.locator('.import-row')).toHaveCount(1)
  await expect(page.locator('.image-card')).toHaveCount(0)
  expect(uploaded).toBe(2); expect(errors).toEqual([])
})
