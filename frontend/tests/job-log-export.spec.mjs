// 第 05、09 章 AC-042。合成归档与下载，不派发求解。
import {readFile} from 'node:fs/promises'
import {expect,test} from '@playwright/test'

const identity={
  job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'export.1',
  run_id:'run-'+'3'.repeat(32),input_sha256:'a'.repeat(64),log_sha256:'b'.repeat(64),
}
const time='2026-12-18T12:00:00Z'
const ticket={...identity,submitted_at:time,finished_at:time,status:'failed',analysis:'static',
  name:'支架.inp',model_id:'model-'+'4'.repeat(32),normalized_sha256:'c'.repeat(64),outputs_sha256:{}}
const detail='/api/personal/model-jobs/'+ticket.job_id
const endpoint=detail+'/log/export/'+identity.run_id+'/'+identity.log_sha256
const rows=Array.from({length:52},(_,i)=>i===2?'':i===3?'〔已隐藏可能包含路径或凭据的行〕':'合成行 '+(i+1))
const common={...identity,source:'ccx.log',parser_version:1,total_lines:52}
const result={...common,text:rows.join('\n')+'\n'}
const latest={...common,page:2,pages:2,error_count:0,warning_count:0,first_error:null,
  lines:rows.slice(50).map((text,i)=>({text,line:51+i,offset:800+20*i,level:'info'}))}

async function fixture(page,{enabled=true,respond=()=>result}={}) {
  const logs=[],unexpected=[],downloads=[]
  page.on('pageerror',error=>unexpected.push(error.message))
  page.on('download',file=>downloads.push(file.suggestedFilename()))
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    for(const name of ['models','model-summaries','job-logs'])catalog.features[name].available=true
    catalog.features['job-log-export'].available=enabled
    await route.fulfill({response,json:catalog})
  })
  await page.route(url=>url.pathname.startsWith('/api/personal/model-job'),async route=>{
    const request=route.request(),path=new URL(request.url()).pathname
    const headers={'X-VE-Workspace':request.headers()['x-ve-workspace']}
    if(request.method()==='GET'){
      if(path.endsWith('/model-job-summaries'))return route.fulfill({headers,json:{jobs:[ticket]}})
      if(path===detail)return route.fulfill({headers,json:ticket})
      logs.push(path)
      if(path===detail+'/log/pages/latest')return route.fulfill({headers,json:latest})
      if(path===detail+'/log/pages/2')return route.fulfill({headers,json:latest})
      if(path===detail+'/log/pages/1')return route.fulfill({headers,json:{...latest,page:1,
        lines:rows.slice(0,50).map((text,i)=>({text,line:i+1,offset:16*i,level:'info'}))}})
      if(path===endpoint)return route.fulfill({headers,json:await respond()})
    }
    unexpected.push(request.method()+' '+path)
    await route.abort()
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  await page.evaluate(()=>{VE.s.chatDraft='未发送日志备注';VE.jobs()})
  await page.locator('[data-real-job="'+ticket.job_id+'"]').getByText('监控',{exact:true}).click()
  const log=page.locator('#ccx-log')
  await log.locator('summary').click()
  await expect(log.locator('pre')).toContainText('合成行 52')
  expect(logs).toEqual([detail+'/log/pages/latest'])
  return {log,button:log.getByRole('button',{name:'导出脱敏日志'}),logs,downloads,unexpected}
}

test('AC-042 显式下载全部归档页的脱敏文本，查找不影响导出和草稿',async({page})=>{
  const {log,button,logs,unexpected}=await fixture(page)
  await log.locator('[data-log-search]').fill('不匹配')
  await expect(log.locator('pre')).toContainText('本页没有匹配行')
  const pending=page.waitForEvent('download')
  await button.click()
  const file=await pending
  expect(file.suggestedFilename()).toBe('ccx-'+ticket.run_id+'.txt')
  expect(await readFile(await file.path(),'utf8')).toBe(result.text)
  expect(logs).toEqual([detail+'/log/pages/latest',endpoint])
  expect(await page.evaluate(()=>VE.s.chatDraft)).toBe('未发送日志备注')
  expect(unexpected).toEqual([])
})

test('AC-042 身份不符或收起后迟到的归档不下载',async({page})=>{
  let release,first=true
  const delayed=new Promise(resolve=>{release=resolve})
  const {log,button,logs,downloads,unexpected}=await fixture(page,{respond:()=>{
    if (!first)return delayed
    first=false
    return {...result,log_sha256:'d'.repeat(64)}
  }})
  await button.click()
  await expect(log.locator('[data-log-export-note]')).toContainText('无法导出')
  await button.click()
  await expect.poll(()=>logs.length).toBe(3)
  await expect(button).toBeDisabled()
  await log.locator('summary').click()
  await expect(log.locator('[data-log-tools]')).toHaveJSProperty('hidden',true)
  const response=page.waitForResponse(r=>r.url().endsWith(endpoint))
  release(result)
  await (await response).finished()
  await log.locator('summary').click()
  await expect(button).toBeEnabled()
  expect(downloads).toEqual([])
  expect(unexpected).toEqual([])
})

test('AC-042 仅支持分页的旧服务无导出入口',async({page})=>{
  const {log,button,unexpected}=await fixture(page,{enabled:false})
  await expect(button).toHaveCount(0)
  await expect(log.locator('[data-log-find]')).toHaveCount(0)
  expect(unexpected).toEqual([])
})

test('AC-042 跨页查找只读脱敏原文，核对目标页后按行循环定位',async({page})=>{
  const {log,logs,downloads,unexpected}=await fixture(page)
  const search=log.locator('[data-log-search]'),find=log.locator('[data-log-find]')
  const hit=log.locator('[data-log-hit]'),status=log.locator('[data-log-match]')
  await search.fill('合成行 5')
  await log.locator('[data-log-level]').selectOption('error')
  await expect(find).toBeDisabled()
  await log.locator('[data-log-level]').selectOption('')
  await search.press('Enter')
  for(const [index,line] of [5,50,51,52,5].entries()){
    if(index)await find.click()
    await expect(status).toContainText('第 '+(index%4+1)+' / 4 处')
    await expect(hit).toHaveAttribute('data-log-line',String(line))
    await expect(hit).toContainText('合成行 '+line)
  }
  await search.fill('没有这行')
  await find.click()
  await expect(status).toContainText('没有匹配行')
  expect(logs.filter(s=>s.includes('/pages/'))).toEqual(['latest',1,2,1].map(s=>detail+'/log/pages/'+s))
  expect(await page.evaluate(()=>VE.s.chatDraft)).toBe('未发送日志备注')
  expect(downloads).toEqual([])
  expect(unexpected).toEqual([])
})

test('AC-042 丢弃查找条件变更后的回执，拒绝与归档分页矛盾的行',async({page})=>{
  let release,first=true
  const delayed=new Promise(resolve=>{release=resolve})
  const {log,logs,downloads,unexpected}=await fixture(page,{respond:()=>{
    if(!first)return {...result,text:result.text.replace('合成行 2\n','另一条合成行 2\n')}
    first=false
    return delayed
  }})
  const search=log.locator('[data-log-search]'),find=log.locator('[data-log-find]')
  await search.fill('合成行 1')
  await find.click()
  await expect.poll(()=>logs.length).toBe(2)
  await search.fill('合成行 2')
  const response=page.waitForResponse(r=>r.url().endsWith(endpoint))
  release(result)
  await (await response).finished()
  await expect(log.locator('[data-log-match]')).toHaveText('')
  await find.click()
  await expect(log.locator('pre')).toContainText('查找结果与归档页不匹配')
  await expect(log.locator('[data-log-hit]')).toHaveCount(0)
  expect(logs).toEqual([detail+'/log/pages/latest',endpoint,endpoint,detail+'/log/pages/1'])
  expect(downloads).toEqual([])
  expect(unexpected).toEqual([])
})
