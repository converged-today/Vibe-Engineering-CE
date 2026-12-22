// AC-042。合成归档日志，测试期间不派发求解。
import {expect,test} from '@playwright/test'

const token=(kind,n)=>kind+'-'+String(n).repeat(32)
const digest=n=>String(n).repeat(64)
const time='2026-12-18T12:00:00Z'
const error='*ERROR repeated <img src=x onerror="window.logRan=true">'
function ticket(n,status) {
  return {job_id:token('job',n),ticket_id:token('ticket',n),request_id:'log.'+n,run_id:token('run',n),
    input_sha256:digest(n),submitted_at:time,finished_at:time,status,outputs_sha256:{'ccx.log':digest(9)}}
}
const failed={...ticket(1,'failed'),analysis:'static',model_id:token('model',1),normalized_sha256:digest(7),
  name:'支架.inp',outputs_sha256:{},log_sha256:digest(9)}
const deck={...ticket(2,'completed'),condition:'eight',revision:'R05',frequencies_hz:[10,20,30,40,50,60]}
const contact={...ticket(3,'incomplete'),model_id:'contact-'+digest(3),mesh_id:digest(4),candidate_sha256:digest(5),
  master_face:1,slave_face:2}
const source={model_id:'statics-'+digest(5),mesh_id:digest(6),candidate_sha256:digest(7),input_sha256:digest(4)}
const statics={...ticket(4,'failed'),...source,kind:'statics',model:{...source,settings:{confirmed:true,loads:[],support_faces:[1]},
  bodies:[1],applied_n:[1,0,0],support_nodes:3,loaded_nodes:2,element_type:'C3D4'}}
const queues=[['/model-',failed],['/',deck],['/contact/',contact],['/statics/',statics]]
const detail=job=>queues.find(([,item])=>item===job)[0]+'jobs/'+job.job_id

function logPage(job,wanted) {
  const {job_id,ticket_id,request_id,run_id,input_sha256}=job
  const identity={job_id,ticket_id,request_id,run_id,input_sha256,log_sha256:digest(9),source:'ccx.log',parser_version:1}
  const success=job===deck,total_lines=success?2:102,pages=Math.ceil(total_lines/50)
  const page=wanted==='latest'?pages:Number(wanted)
  let offset=0
  const rows=Array.from({length:total_lines},(_,i)=>{
    const line=i+1
    const level=!success&&line>=4&&line<24?'error':line===(success?1:101)?'warning':'info'
    const text=level==='warning'?'cutback':level==='error'?error:success?'Job finished':request_id+' line '+line
    const row={line,offset,level,text}
    offset+=text.length+1
    return row
  })
  const first_error=success?null:{line:4,offset:rows[3].offset,text:error,count:20,page:1}
  return {...identity,page,pages,total_lines,lines:rows.slice((page-1)*50,page*50),
    first_error,error_count:success?0:20,warning_count:1}
}

async function fixture(page,{legacy=false,change}={}) {
  const logs=[],errors=[],writes=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    catalog.deck=deck.input_sha256
    for(const feature of ['models','model-summaries','deck-summaries','contact','mechanics-v3','job-summaries'])
      catalog.features[feature].available=true
    catalog.features['job-logs'].available=!legacy
    await route.fulfill({response,json:catalog})
  })
  await page.route(url=>/^\/api\/personal\/(?:(?:statics|contact|gap|clamp)\/)?(?:model-)?job(?:s|-summaries)/.test(url.pathname),async route=>{
    const request=route.request(),path=new URL(request.url()).pathname.slice('/api/personal'.length)
    const headers={'X-VE-Workspace':request.headers()['x-ve-workspace']}
    const reply=json=>route.fulfill({headers,json})
    if(request.method()!=='GET'){writes.push(path);return route.abort()}
    if(path.endsWith('job-summaries'))return reply({jobs:queues.filter(([prefix])=>path===prefix+'job-summaries').map(([,j])=>j)})
    for(const [,job] of queues){
      if(path===detail(job))return reply(job)
      const prefix=detail(job)+'/log'
      if(!path.startsWith(prefix))continue
      logs.push(path)
      if(path===prefix)return reply({...job,text:'旧服务 · Job finished'})
      const record=logPage(job,path.split('/').at(-1))
      if(change)await change(job,record)
      return reply(record)
    }
    return route.abort()
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const demo=await page.evaluate(()=>{
    VE.s.chatDraft='请保留本条未发送的草稿'
    VE.jobs()
    return [VE.s.chatDraft,VE.s.messages,VE.s.jobs,VE.s.runs]
  })
  const open=async job=>{
    await page.locator('[data-real-job="'+job.job_id+'"]').getByText('监控',{exact:true}).click()
    await expect(page.locator('#ticket-monitor')).toContainText(job.run_id)
  }
  const unchanged=async()=>{
    expect(await page.evaluate(()=>[VE.s.chatDraft,VE.s.messages,VE.s.jobs,VE.s.runs])).toEqual(demo)
    expect(writes).toEqual([])
    expect(errors).toEqual([])
  }
  return {logs,open,unchanged,log:page.locator('#ccx-log')}
}

test('AC-042 归档按页读取，首错合并 20 次，筛选与查找只看本页，原文不执行',async({page})=>{
  const {logs,open,log,unchanged}=await fixture(page)
  await open(failed)
  expect(logs).toEqual([])
  await log.locator('summary').click()
  await expect(log.locator('pre')).toContainText('log.1 line 102')
  await expect(log.locator('[data-log-summary]')).toContainText('同文共 20 次')
  await expect(log.locator('[data-log-page]')).toContainText('第 3 / 3 页')
  await log.locator('[data-log-level]').selectOption('warning')
  await expect(log.locator('[data-log-line]')).toHaveCount(1)
  await log.locator('[data-log-search]').fill('not found')
  await expect(log.locator('pre')).toContainText('本页没有匹配行')
  expect(logs).toEqual([detail(failed)+'/log/pages/latest'])
  await log.locator('[data-log-first]').click()
  await expect(log.locator('[data-log-line="4"]')).toContainText(error)
  await expect(log.locator('[data-log-line="4"]')).toHaveAttribute('title',/字节偏移/)
  await expect(log.locator('img')).toHaveCount(0)
  expect(await page.evaluate(()=>window.logRan)).toBeUndefined()
  await log.locator('[data-log-search]').fill('ERROR')
  await expect(log.locator('[data-log-line]')).toHaveCount(20)
  await log.locator('[data-log-search]').clear()
  await log.locator('[data-log-next]').click()
  await expect(log.locator('[data-log-line="51"]')).toBeVisible()
  await log.locator('[data-log-prev]').click()
  await expect(log.locator('[data-log-line="1"]')).toBeVisible()
  await log.locator('[data-log-latest]').click()
  await expect(log.locator('[data-log-line="102"]')).toBeVisible()
  expect(logs).toEqual(['latest',1,2,1,'latest'].map(page=>detail(failed)+'/log/pages/'+page))
  await expect(page.locator('#ticket-monitor .ve-tag')).toHaveText('失败')
  await unchanged()
})

test('AC-042 切换运行时丢弃迟到页，增量回退不改变成功终态，四类作业各读原日志',async({page})=>{
  let release
  const delayed=new Promise(resolve=>{release=resolve})
  const {logs,open,log,unchanged}=await fixture(page,{change:job=>job===failed?delayed:undefined})
  await open(failed)
  await log.locator('summary').click()
  await expect.poll(()=>logs.length).toBe(1)
  await page.locator('dialog[open] [data-ve=close]').first().click()
  await open(deck)
  await log.locator('summary').click()
  await expect(log.locator('pre')).toContainText('Job finished')
  const returned=page.waitForResponse(response=>response.url().endsWith(detail(failed)+'/log/pages/latest'))
  release()
  await (await returned).finished()
  await expect(log.locator('pre')).toContainText('cutback')
  await expect(log.locator('pre')).not.toContainText('log.1')
  await expect(log.locator('[data-log-first]')).toBeHidden()
  await expect(page.locator('#ticket-monitor .ve-tag')).toHaveText('执行完成')
  for(const job of [contact,statics]){
    await page.locator('dialog[open] [data-ve=close]').first().click()
    await open(job)
    await log.locator('summary').click()
    await expect(log.locator('pre')).toContainText(job.request_id+' line 102')
  }
  expect(logs).toEqual(queues.map(([,job])=>detail(job)+'/log/pages/latest'))
  await unchanged()
})

test('AC-042 运行摘要错配不显示原文，不能降级读取旧接口',async({page})=>{
  const {logs,open,log,unchanged}=await fixture(page,{change:(_,record)=>{record.log_sha256=digest(8)}})
  await open(failed)
  await log.locator('summary').click()
  await expect(log.locator('pre')).toContainText('日志与所选运行不匹配')
  await expect(log.locator('pre')).not.toContainText('log.1')
  expect(logs).toEqual([detail(failed)+'/log/pages/latest'])
  await unchanged()
})

test('AC-042 同文提醒只出现一次，跨页定位首次和末次，重新打开不累计',async({page})=>{
  const {logs,open,log,unchanged}=await fixture(page,{change:(_,record)=>{
    const first={...record.first_error,count:21}
    const last=record.lines.find(row=>row.line===102)
    if(last)Object.assign(last,{level:'error',text:error})
    record.error_count=21
    record.first_error=first
    record.unlisted_errors=0
    record.error_notices=[{...first,last_line:102,last_offset:12345}]
    if(last)last.offset=12345
  }})
  await open(failed)
  await log.locator('summary').click()
  const row=log.locator('[data-log-notice]')
  await expect(row).toHaveCount(1)
  await expect(row).toContainText('21 次')
  await expect(row.locator('img')).toHaveCount(0)
  await row.getByText('首次 · 第 4 行').click()
  await expect(log.locator('[data-log-hit]')).toHaveAttribute('data-log-line','4')
  await row.getByText('末次 · 第 102 行').click()
  await expect(log.locator('[data-log-hit]')).toHaveAttribute('data-log-line','102')
  await log.locator('summary').click()
  // details 收起后子节点立即不可见，需等异步 toggle 完成清理，再验证重开。
  await expect(log.locator('[data-log-tools]')).toHaveJSProperty('hidden',true)
  await log.locator('summary').click()
  await expect.poll(()=>logs).toEqual(['latest',1,3,'latest'].map(n=>detail(failed)+'/log/pages/'+n))
  await expect(row).toBeVisible()
  await expect(row).toHaveCount(1)
  await expect(row).toContainText('21 次')
  await expect(log.locator('[data-log-page]')).toContainText('第 3 / 3 页')
  await unchanged()
})

test('AC-042 旧服务保留完成作业的日志尾部读取',async({page})=>{
  const {logs,open,log,unchanged}=await fixture(page,{legacy:true})
  await open(failed)
  await expect(log).toHaveCount(0)
  await page.locator('dialog[open] [data-ve=close]').first().click()
  await open(deck)
  expect(logs).toEqual([])
  await log.locator('summary').click()
  await expect(log.locator('pre')).toHaveText('旧服务 · Job finished')
  expect(logs).toEqual([detail(deck)+'/log'])
  await unchanged()
})

test('AC-042 通知默认隐藏名称，只在点击时请求系统许可，定位首错保留草稿',async({page})=>{
  await page.addInitScript(()=>{
    window.requests=0
    window.Notification=class {
      static permission='default'
      static async requestPermission(){window.requests++;return this.permission='denied'}
    }
  })
  const {logs,log,unchanged}=await fixture(page)
  await page.locator('[data-ve="jobInbox"]').click()
  const list=page.locator('dialog [data-list]')
  await expect(list.locator('[data-notice]')).toHaveCount(4)
  await expect(list).not.toContainText(failed.name)
  expect(await page.evaluate(()=>window.requests)).toBe(0)
  await page.locator('dialog [data-system]').click()
  await expect(page.locator('dialog [data-hint]')).toContainText('拒绝')
  expect(await page.evaluate(()=>window.requests)).toBe(1)
  await page.locator('dialog [data-private]').uncheck()
  await page.locator('dialog [data-mute]').check()
  await list.getByText(failed.name,{exact:false}).click()
  await expect(log.locator('[data-log-line="4"]')).toContainText(error)
  await expect(log.locator('[data-log-summary]')).toContainText('同文共 20 次')
  await expect(page.locator('#ticket-monitor .ve-act')).toHaveCount(0)
  expect(logs).toEqual(['latest',1].map(page=>detail(failed)+'/log/pages/'+page))
  await unchanged()
})
