import { expect, test, type Page } from '@playwright/test'

const user = { id: 'account-ui-user', workspace_id: 'account-ui-workspace',
  display_name: '面试学习者', locale: 'zh-CN', timezone: 'Asia/Shanghai' }

async function stubApi(page: Page) {
  // The real live UI uses deterministic API responses; no database or provider calls.
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    const body = path.endsWith('/auth/me') ? user
      : path.endsWith('/memory/settings') ? {revision:1,use_profile:true,use_memory:true,auto_record:true}
      : path.endsWith('/memory/items') ? {items:[],next_cursor:null}
      : path.endsWith('/memory/jobs') ? {items:[]}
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

test('long term memory opens beside peer settings and keeps the page draft', async ({page})=>{
  await stubApi(page)
  await page.goto('/references')
  await page.getByRole('button',{name:'添加参考资料',exact:true}).click()
  await page.getByLabel('正文（最多30000字符）').fill('保留原业务草稿')
  await page.getByRole('button',{name:`${user.display_name}，账号菜单`}).click()
  await page.getByRole('menuitem',{name:/长期记忆/}).click()
  const dialog=page.getByRole('dialog',{name:'长期记忆',exact:true})
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button',{name:'新增记忆',exact:true})).toBeEnabled()
  await dialog.getByRole('button',{name:'关闭对话框',exact:true}).click()
  await expect(page.getByLabel('正文（最多30000字符）')).toHaveValue('保留原业务草稿')
})

test('dynamic mock interview sends with Enter and shows coaching only after finish',async({page})=>{
  const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message))
  let session={id:'mock-ui',role:'Java后端实习生',company:'',minutes:30,status:'waiting_user',row_version:1,turn_count:1,current_question_id:'q1' as string|null,current_job_id:null,elapsed_seconds:0,waiting_since:null,error_code:null,report_status:'not_requested',created_at:'2026-11-08T10:00:00Z',event_cursor:0,messages:[{id:'q1',sequence_no:1,role:'assistant',body:'请介绍你的项目。',action:'ask_new',topic:'项目实践',root_id:'q1',intent:'answer'}],draft:{body:'',question_id:'q1',row_version:0}}
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname,method=route.request().method()
    if(path.endsWith('/stream')){await route.fulfill({contentType:'text/event-stream',body:': heartbeat\n\n'});return}
    let body:unknown
    if(path.endsWith('/auth/me'))body=user
    else if(path==='/api/v1/mock-interviews'&&method==='GET')body={items:[],next_cursor:null}
    else if(path==='/api/v1/mock-interviews'&&method==='POST')body=session
    else if(path.endsWith('/draft'))body={...route.request().postDataJSON(),row_version:1}
    else if(path.endsWith('/messages')){
      const input=route.request().postDataJSON();expect(input.body).toBe('我使用Redis缓存查询。')
      session={...session,row_version:2,turn_count:2,current_question_id:'q2',messages:[...session.messages,{id:'a1',sequence_no:2,role:'user',body:input.body,action:'answer',topic:'项目实践',root_id:'q1',intent:'answer'},{id:'q2',sequence_no:3,role:'assistant',body:'缓存删除失败时，你会如何处理？',action:'follow_up',topic:'项目实践',root_id:'q1',intent:'answer'}]};body=session
    }else if(path.endsWith('/finish')){session={...session,status:'ended',row_version:3,current_question_id:null};body=session}
    else if(path.endsWith('/report'))body={status:'ready',score:7,limitations:'依据本场回答',competencies:[],reviews:[{root_id:'q1',job_id:'review',question:'请介绍你的项目。',topic:'项目实践',status:'succeeded',error_code:null,sources:[],result:{score:7,rationale:'需要补充失败处理',competencies:[],dimensions:[],evidence:[{message_id:'a1',quote:'我使用Redis缓存查询。'}],shortcomings:[{issue:'失效处理不完整',why:'可能读到旧数据',improvement:'补充可靠重试'}],improved_answer:'更新后删除缓存，并以重试和过期策略处理失败。',explanation:'',limitations:''}}]}
    else if(path.endsWith('/mock-ui'))body=session
    else throw new Error('Unexpected mock request '+path)
    await route.fulfill({json:body})
  })
  await page.goto('/mock-interviews')
  await page.getByLabel('目标岗位',{exact:true}).fill('Java后端实习生')
  await page.getByRole('button',{name:'开始模拟面试',exact:true}).click()
  await expect(page.getByText('请介绍你的项目。',{exact:true})).toBeVisible()
  await expect(page.getByRole('heading',{name:/面试复盘/})).toHaveCount(0)
  await page.getByRole('textbox',{name:'面试回答'}).fill('我使用Redis缓存查询。')
  await page.getByRole('textbox',{name:'面试回答'}).press('Enter')
  await expect(page.getByText('缓存删除失败时，你会如何处理？',{exact:true})).toBeVisible()
  page.once('dialog',d=>d.accept())
  await page.getByRole('button',{name:'结束并复盘'}).click()
  await expect(page.getByRole('heading',{name:/面试复盘/})).toBeVisible()
  await expect(page.getByText('更新后删除缓存，并以重试和过期策略处理失败。',{exact:true})).toBeVisible()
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
