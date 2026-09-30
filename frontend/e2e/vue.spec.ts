import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'

test('question filters, pagination, favorites and answer state', async ({ page }) => {
  await page.goto('/')
  await expect(page.locator('h1')).toHaveText('题库学习')
  await expect(page.locator('.question-card')).toHaveCount(6)
  const question = page.locator('[data-question="Q-101"]')
  await question.getByRole('button', { name: '展开参考答案' }).click()
  await expect(question.locator('.answer-summary')).toBeVisible()
  await question.getByRole('button', { name: '收起参考答案' }).click()
  await expect(question.locator('.answer-summary')).toHaveCount(0)
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page).toHaveURL(/page=2/)
  await page.reload()
  await expect(page).toHaveURL(/page=2/)
  await page.getByRole('button', { name: '上一页', exact: true }).click()
  await page.getByLabel('筛选公司').selectOption('云序科技')
  await page.getByRole('tab', { name: '面经分析' }).click()
  await expect(page.getByLabel('筛选公司')).toHaveValue('云序科技')
  await page.getByRole('tab', { name: /题库学习/ }).click()
  await page.getByLabel('搜索题目').fill('完全不存在的关键词')
  await expect(page.getByText('没有找到匹配的题目')).toBeVisible()
  await page.getByRole('button', { name: '清除筛选' }).click()
  await page.getByRole('button', { name: '取消收藏 Q-101', exact: true }).click()
  await page.reload()
  await expect(page.getByRole('button', { name: '收藏 Q-101', exact: true })).toBeVisible()
})

test('reading, selected text assistant and notes', async ({ page }) => {
  await page.goto('/explore/questions/Q-101')
  await expect(page.locator('.reader-question h1')).toContainText('RAG')
  await page.locator('.answer-summary p').evaluate((el) => {
    const range = document.createRange()
    range.selectNodeContents(el)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
  })
  await page.locator('.answer-summary p').dispatchEvent('mouseup')
  await page.getByRole('button', { name: '提问 AI', exact: true }).click()
  await expect(page.getByLabel('AI 选词问答')).toBeVisible()
  await page.getByLabel('向 AI 提问').fill('引用怎样核验？')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.chat-message.assistant')).toContainText('论断')
  await page.getByLabel('关闭 AI 问答').click()
  await page.getByRole('button', { name: '添加笔记', exact: true }).click()
  await page
    .getByPlaceholder('记录你的理解、工程案例和待确认的问题…')
    .fill('检索层与生成层分别评测')
  await page.getByRole('button', { name: '保存笔记', exact: true }).click()
  await page.reload()
  await page.getByRole('button', { name: '编辑笔记', exact: true }).click()
  await expect(page.locator('dialog[open] textarea')).toHaveValue('检索层与生成层分别评测')
})

test('import, manual review and deletion', async ({ page }) => {
  await page.goto('/materials?import=1')
  await page.getByPlaceholder('例如：某公司 Agent 开发工程师一面复盘').fill('测试面经记录')
  await page
    .getByPlaceholder('记录面试问题、流程与需要保留的上下文…')
    .fill('面试讨论了如何评估 RAG 系统的质量。')
  await page.getByRole('checkbox', { name: /我有权使用/ }).check()
  await page.getByRole('button', { name: '保存并审核' }).click()
  await expect(page.getByRole('heading', { name: '审核面经资料' })).toBeVisible()
  await page
    .getByRole('checkbox', { name: '如何评估 RAG 系统的检索质量与答案质量？', exact: true })
    .check()
  await page.getByRole('button', { name: '确认入库', exact: true }).click()
  await expect(page.getByRole('heading', { name: '来源详情' })).toBeVisible()
  await page.getByRole('button', { name: '删除资料' }).click()
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await page.getByLabel('搜索资料').fill('测试面经记录')
  await expect(page.getByText('暂无匹配资料')).toBeVisible()
})

test('interview completes, survives refresh and links review', async ({ page }) => {
  await page.goto('/interviews/new?question=Q-101')
  await page.getByRole('button', { name: '开始演示面试', exact: true }).click()
  await expect(page.getByLabel('你的回答')).toBeVisible()
  await page.getByLabel('你的回答').fill('我会把检索层与生成层分开，核验引用并进行人工抽查。')
  await page.getByRole('button', { name: '提交回答', exact: true }).click()
  await expect(page.getByText('逐题回顾')).toBeVisible()
  await page.reload()
  await expect(page.locator('.report-turn')).toHaveCount(1)
  await expect(page.locator('.report-turn')).toContainText('人工抽查')
  await page.getByRole('button', { name: '加入复习', exact: true }).click()
  await page.goto('/learning')
  await expect(page.locator('.learning-row')).toContainText('如何评估 RAG')
})

test('desktop and mobile visual states have no page overflow or runtime errors', async ({
  page,
}) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await mkdir('artifacts', { recursive: true })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/explore')
  await expect(page.locator('.question-card')).toHaveCount(6)
  await page.screenshot({ path: 'artifacts/desktop-questions.png', fullPage: true })
  await page.goto('/explore/questions/Q-101')
  await expect(page.locator('.reader-main')).toBeVisible()
  await page.getByRole('button', { name: 'AI 深入追问' }).click()
  await page.getByLabel('向 AI 提问').fill('引用支持怎么核验？')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.chat-message.assistant')).toBeVisible()
  await page.screenshot({ path: 'artifacts/desktop-reader.png', fullPage: true })
  for (const width of [390, 360, 768, 1280, 1920]) {
    await page.setViewportSize({ width, height: width < 500 ? 844 : 1000 })
    for (const path of [
      '/explore',
      '/explore/questions/Q-101',
      '/workspace',
      '/interviews/new',
      '/learning',
      '/materials',
      '/settings',
    ]) {
      await page.goto(path)
      if (path === '/settings') {
        await expect(page.getByRole('dialog', { name: '模型设置', exact: true })).toBeVisible()
      } else await expect(page.locator('main h1').first()).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        `${path} at ${width}px`,
      ).toBe(true)
    }
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/explore')
  await page.screenshot({ path: 'artifacts/mobile-questions.png', fullPage: true })
  await page.goto('/explore/questions/Q-101')
  await page.getByRole('button', { name: 'AI 深入追问' }).click()
  await page.getByLabel('向 AI 提问').fill('引用支持怎么核验？')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.chat-message.assistant')).toBeVisible()
  await page.screenshot({ path: 'artifacts/mobile-assistant.png' })
  expect(errors).toEqual([])
})
