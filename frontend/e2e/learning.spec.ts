import { expect,test,type Page } from '@playwright/test'
const qid='00000000-0000-4000-8000-000000000001',qv='00000000-0000-4000-8000-000000000002'
async function stub(page:Page){
  const calls:string[]=[]
  let completed=false,row=1
  const task={id:'task',question_id:qid,question_version_id:qv,current_question_version_id:qv,title:'如何设计事务与幂等？',
    status:'pending',row_version:1,due_at:'2026-10-03T00:00:00Z',auto_continue:true,independent_streak:0,interval_days:0,
    needs_reconfirmation:false,schedule_reason:'manual',origin:'manual'}
  const attempt=()=>({id:'attempt',title:task.title,question_id:qid,question_version_id:qv,row_version:row,task_row_version:1,
    status:completed?'completed':'active',expires_at:'2030-01-01T00:00:00Z',answer_version_id:'answer',reference_available:true,
    answer_revealed_at:row>1?'2026-10-03T10:00:00Z':null,expired:false,context_changed:false,review:task,
    next_review:completed?{...task,id:'next',independent_streak:1,interval_days:1,due_at:'2026-10-04T01:00:00Z'}:null,
    result:completed?{recall_grade:'independent',used_hint:false,details:{interval_days:1,reference_shown:true,reference_available:true}}:undefined})
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname.replace('/api/v1','')
    calls.push(route.request().method()+' '+path)
    let body:unknown
    const state={question_id:qid,question_version_id:qv,row_version:1,is_favorite:true,self_assessment:'unstudied',review:task}
    if(path==='/auth/me')body={id:'user',workspace_id:'w',display_name:'学习者',locale:'zh-CN',timezone:'Asia/Shanghai'}
    else if(path==='/library-terms'||path==='/model-configs'||path==='/embedding-configs')body=[]
    else if(path==='/references')body={items:[],has_more:false}
    else if(path==='/learning/overview')body={due:1,overdue:0,later_today:0,completed_today:completed?1:0,completed_questions_today:completed?1:0,favorites:1,learning_revision:1,timezone:'Asia/Shanghai'}
    else if(path==='/learning/reviews')body={items:[task],has_more:false}
    else if(path==='/learning/questions')body={items:[{id:qid,question_version_id:qv,title:task.title,row_version:1,self_assessment:'unstudied'}],has_more:false}
    else if(path==='/learning/notes'||path==='/learning/events')body={items:[],has_more:false}
    else if(path==='/learning/attempts/attempt')body=attempt()
    else if(path.endsWith('/start'))body={attempt:attempt(),state,learning_revision:1,receipt:{}}
    else if(path.endsWith('/reveal')){
      row++
      body={attempt:attempt(),state,learning_revision:1,receipt:{},answer:{sections:[{id:'s',title:'参考要点',body:'在同一事务内保存事实与幂等收据。'}],limitations:'AI参考，需核对'}}
    }else if(path.endsWith('/complete')){
      expect(route.request().postDataJSON().used_hint).toBe(false)
      completed=true;row++;body={attempt:attempt(),state,learning_revision:2,receipt:{}}
    }else throw Error('Unexpected learning API '+path)
    await route.fulfill({json:body})
  })
  return calls
}
test('learning center and recall fit desktop/mobile and require an explicit result',async({page})=>{
  const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message))
  const calls=await stub(page)
  for(const width of [1440,768,390,360]){
    await page.setViewportSize({width,height:1000});await page.goto('/learning')
    await expect(page.getByRole('heading',{name:'学习中心',exact:true})).toBeVisible()
    await expect(page.getByRole('button',{name:'开始复习'})).toBeVisible()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true)
    await page.screenshot({path:test.info().outputPath(`learning-${width}.png`),fullPage:true})
  }
  await page.getByRole('button',{name:'开始复习'}).click()
  await expect(page.getByText('在同一事务内保存事实与幂等收据。')).toHaveCount(0)
  await page.getByRole('button',{name:'查看参考答案'}).click()
  await expect(page.getByText('在同一事务内保存事实与幂等收据。')).toBeVisible()
  expect(calls.filter(c=>c.endsWith('/complete'))).toHaveLength(0)
  await page.getByLabel('独立回忆',{exact:true}).check()
  await page.getByLabel('形成回答前是否使用提示？').selectOption('no')
  await page.getByRole('button',{name:'提交复习结果'}).click()
  await expect(page.getByRole('heading',{name:'本次复习已保存'})).toBeVisible()
  await expect(page.getByText('间隔 1 天',{exact:false})).toBeVisible()
  await page.screenshot({path:test.info().outputPath('review-result-360.png'),fullPage:true})
  expect(errors).toEqual([])
})
test('selected questions remain bounded in the existing interview setup',async({page})=>{
  await stub(page);await page.goto('/learning')
  await page.getByLabel('选择 如何设计事务与幂等？').check()
  await page.getByRole('button',{name:'针对所选题练习'}).click()
  await expect(page.getByText('严格限定在所选 1 道题内。',{exact:false})).toBeVisible()
  expect(new URL(page.url()).searchParams.get('question_ids')).toBe(qid)
})
