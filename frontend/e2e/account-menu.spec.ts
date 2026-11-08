import { expect, test, type Page } from '@playwright/test'

const user = { id: 'account-ui-user', workspace_id: 'account-ui-workspace',
  display_name: '面试学习者', locale: 'zh-CN', timezone: 'Asia/Shanghai' }

async function stubApi(page: Page) {
  // The real live UI uses deterministic API responses; no database or provider calls.
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    const body = path.endsWith('/auth/me') ? user
      : path.endsWith('/profile') ? { data: {}, row_version: 0, latest_resume_id: null }
      : path.endsWith('/model-configs') || path.endsWith('/embedding-configs') ? []
        : path.endsWith('/image-imports') ? { items: [], page: 1, has_more: false }
        : path.endsWith('/sources') ? { items: [], page: 1, page_size: 20, total: 0 }
          : path.endsWith('/references') ? { items: [], page: 1, has_more: false } : null
    if (body === null) throw new Error(`Unexpected API request: ${path}`)
    await route.fulfill({ json: body })
  })
}

test('personal information opens from account menu and keeps the business draft', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await stubApi(page)
  await page.goto('/references')
  await page.getByRole('button', { name: '添加参考资料', exact: true }).click()
  await page.getByLabel('正文（最多30000字符）').fill('未保存的笔记')
  const originalUrl = page.url()
  await page.getByRole('button', { name: `${user.display_name}，账号菜单` }).click()
  await page.getByRole('menuitem', { name: /个人信息/ }).click()
  const dialog = page.getByRole('dialog', { name: '个人信息', exact: true })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('textbox', { name: '项目经历', exact: true })).toBeEnabled()
  expect(page.url()).toBe(originalUrl)
  await dialog.getByRole('button', { name: '关闭对话框', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.getByLabel('正文（最多30000字符）')).toHaveValue('未保存的笔记')
  expect(errors).toEqual([])
})

test('account menu opens settings in place, traps focus and restores it after Escape', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await stubApi(page)
  await page.goto('/references')
  await page.getByRole('button', { name: '添加参考资料', exact: true }).click()
  await page.getByLabel('正文（最多30000字符）').fill('未保存的技术笔记')
  const originalUrl = page.url()
  const account = page.getByRole('button', { name: `${user.display_name}，账号菜单` })
  await account.click()
  await expect(page.getByRole('menu')).toBeVisible()
  await page.getByRole('menuitem', { name: /模型设置/ }).click()
  const dialog = page.getByRole('dialog', { name: '模型设置', exact: true })
  await expect(dialog).toBeVisible()
  expect(page.url()).toBe(originalUrl)
  await expect(page.locator('.sidebar a[href="/settings"]')).toHaveCount(0)
  await expect(dialog.getByRole('tab', { name: '聊天模型', exact: true })).toHaveAttribute('aria-selected', 'true')
  await dialog.getByRole('tab', { name: 'Embedding · 语义检索', exact: true }).click()
  await expect(dialog.getByLabel('输出维度（1–2000）')).toBeVisible()
  await page.keyboard.press('Tab')
  expect(await page.evaluate(() => !!document.activeElement?.closest('dialog'))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await expect(account).toBeFocused()
  await expect(page.getByLabel('正文（最多30000字符）')).toHaveValue('未保存的技术笔记')
  expect(errors).toEqual([])
})

test('desktop and mobile modal layouts fit the viewport and keep the close button reachable', async ({ page }) => {
  await stubApi(page)
  for (const width of [1440, 768, 390, 360]) {
    await page.setViewportSize({ width, height: width < 500 ? 844 : 1000 })
    await page.goto('/materials')
    await page.getByRole('button', { name: `${user.display_name}，账号菜单` }).click()
    await page.getByRole('menuitem', { name: /模型设置/ }).click()
    const dialog = page.getByRole('dialog', { name: '模型设置', exact: true })
    await expect(dialog).toBeVisible()
    for (const tab of ['聊天模型', '参考答案', 'Embedding · 语义检索', '图片识别']) {
      await dialog.getByRole('tab', { name: tab, exact: true }).click()
      expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1), `${tab} at ${width}`).toBe(true)
      const box = await dialog.boundingBox()
      expect(box!.x).toBeGreaterThanOrEqual(0)
      expect(box!.x + box!.width).toBeLessThanOrEqual(width)
      await dialog.evaluate(el => { el.scrollTop = el.scrollHeight })
      await expect(dialog.getByRole('button', { name: '关闭对话框', exact: true })).toBeInViewport()
      await page.screenshot({ path: test.info().outputPath(`settings-${width}-${tab === '聊天模型' ? 'chat' : 'embedding'}.png`) })
    }
    await dialog.getByRole('button', { name: '关闭对话框', exact: true }).click()
    await expect(dialog).not.toBeVisible()
  }
})

test('legacy settings bookmark opens the modal over the materials page', async ({ page }) => {
  await stubApi(page)
  await page.goto('/settings')
  await expect(page.getByRole('dialog', { name: '模型设置', exact: true })).toBeVisible()
  await expect(page).toHaveURL(/\/materials$/)
  await page.getByRole('button', { name: '关闭对话框', exact: true }).click()
  await expect(page.getByRole('heading', { name: '我的面经资料', exact: true })).toBeVisible()
})

test('generic OCR saves arbitrary provider address, model and instruction, then restores editing', async ({ page }) => {
  let models: Record<string, unknown>[] = []
  let saved: Record<string, unknown> | undefined
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let body: unknown
    if (path.endsWith('/auth/me')) body = user
    else if (path.endsWith('/model-configs') && route.request().method() === 'POST') {
      saved = route.request().postDataJSON()
      expect(saved).toMatchObject({
        recognition_mode: 'openai_ocr', base_url: 'https://inference.example.com/v1',
        model: 'organization/custom-ocr', ocr_prompt: 'Read the text.',
      })
      models = [{ ...saved, api_key: undefined, id: 'ocr-config', key_hint: 'masked', enabled: true, row_version: 1 }]
      body = models[0]
    } else if (path.endsWith('/model-configs')) body = models
    else if (path.endsWith('/embedding-configs')) body = []
    else if (path.endsWith('/image-imports')) body = { items: [], page: 1, has_more: false }
    else if (path.endsWith('/sources')) body = { items: [], page: 1, page_size: 20, total: 0 }
    else throw new Error(`Unexpected OCR settings request ${path}`)
    await route.fulfill({ json: body })
  })
  await page.goto('/settings')
  const dialog = page.getByRole('dialog', { name: '模型设置', exact: true })
  await dialog.getByRole('tab', { name: '图片识别', exact: true }).click()
  await expect(dialog.getByRole('combobox', { name: '识别方式', exact: true })).toHaveValue('openai_ocr')
  await dialog.getByRole('textbox', { name: '配置名称', exact: true }).last().fill('通用 OCR')
  await dialog.getByRole('textbox', { name: /^API 基础 URL/ }).fill('https://inference.example.com/v1')
  await dialog.getByLabel('OCR 模型名称', { exact: true }).fill('organization/custom-ocr')
  await dialog.getByRole('textbox', { name: /^识别指令/ }).fill('Read the text.')
  await dialog.getByRole('textbox', { name: 'API Key', exact: true }).last().fill('offline-browser-key')
  await dialog.getByRole('button', { name: '保存配置', exact: true }).click()
  await expect(dialog.getByRole('status')).toContainText('已保存')
  expect(saved).toBeDefined()
  await dialog.getByRole('button', { name: '编辑', exact: true }).click()
  await expect(dialog.getByRole('textbox', { name: /^识别指令/ })).toHaveValue('Read the text.')
  await expect(dialog.getByLabel('API Key （留空保留）', { exact: true })).toHaveValue('')
  await page.setViewportSize({ width: 360, height: 844 })
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.screenshot({ path: test.info().outputPath('generic-ocr-360.png') })
})
