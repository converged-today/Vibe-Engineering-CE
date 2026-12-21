// 第 05、09 章 AC-042。只模拟当前服务持有的运行和独立归档。
import {expect,test} from '@playwright/test'

const instant='2026-12-18T12:00:00Z'
const identity={job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'live.1',
  run_id:'run-'+'3'.repeat(32),input_sha256:'a'.repeat(64)}
const path='/api/personal/model-jobs/'+identity.job_id
const livePath=path+'/log/live/'+identity.run_id+'/'
const message='*ERROR <img src=x onerror="window.logRan=true">'
const empty='e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
const offset=n=>(n-1)*64

function sample(total,wanted) {
  const pages=Math.ceil(total/50),page=wanted==='latest'?pages:Number(wanted)
  const errors=[4,...Array.from({length:19},(_,i)=>501+i)].filter(n=>n<=total)
  const first_error=errors.length?{line:4,offset:offset(4),text:message,page:1,count:errors.length}:null
  const last_line=errors.at(-1)
  const error_notices=first_error?[{...first_error,last_line,last_offset:offset(last_line)}]:[]
  const lines=Array.from({length:page?Math.min(50,total-50*(page-1)):0},(_,i)=>{
    const line=(page-1)*50+i+1,level=errors.includes(line)?'error':line===500?'warning':'info'
    return {line,offset:offset(line),level,text:level==='error'?message:'row '+line}
  })
  return {...identity,live:true,stage:'solve',observed_at:instant,source:'ccx.log',parser_version:1,
    log_sha256:total?total.toString(16).padStart(64,'0'):empty,segment:Math.max(1,Math.ceil(page/10)),
    pages,page,total_lines:total,lines,first_error,error_count:errors.length,warning_count:total>=500?1:0,
    error_notices,unlisted_errors:0,window_seconds:60,
    recent_errors:error_notices.map(n=>({...n,first_seen_at:instant,last_seen_at:instant}))}
}

async function fixture(page) {
  const state={total:0,seen:[],writes:[],errors:[]}
  const job={...identity,model_id:'model-'+'4'.repeat(32),analysis:'static',name:'支架.inp',
    normalized_sha256:'b'.repeat(64),submitted_at:instant,started_at:instant,status:'running',
    can_read_live_log:true,report_plan_sha256:'c'.repeat(64),message:'正在计算。'}
  page.on('pageerror',e=>state.errors.push(e.message))
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    catalog.deck=null
    for(const feature of ['models','model-summaries','job-logs','job-live-logs','job-stop'])catalog.features[feature].available=true
    await route.fulfill({response,json:catalog})
  })
  await page.route(url=>url.pathname.startsWith('/api/personal/model-job'),async route=>{
    const request=route.request(),url=new URL(request.url()).pathname
    const headers={'X-VE-Workspace':request.headers()['x-ve-workspace']}
    const reply=json=>route.fulfill({headers,json})
    if(request.method()!=='GET'){state.writes.push(url);return route.abort()}
    if(url.endsWith('job-summaries')){
      const {can_read_live_log,...summary}=job
      return reply({jobs:[summary]})
    }
    if(url===path)return state.offline?route.fulfill({headers,status:409,json:{detail:'暂不可读'}}):reply(job)
    state.seen.push(url)
    if(url.startsWith(livePath)){
      const record=sample(state.total,url.split('/').at(-1))
      if(state.change)await state.change(record)
      return reply(record)
    }
    if(url===path+'/log/pages/latest')return reply({...identity,source:'ccx.log',parser_version:1,log_sha256:job.log_sha256,
      page:1,pages:1,total_lines:1,first_error:null,error_notices:[],unlisted_errors:0,error_count:0,warning_count:0,
      lines:[{line:1,offset:0,level:'info',text:'独立归档'}]})
    return route.abort()
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const baseline=await page.evaluate(()=>{
    VE.s.chatDraft='保留本条未发送的草稿'
    VE.jobs()
    return [VE.s.chatDraft,VE.s.messages,VE.s.jobs,VE.s.runs]
  })
  await page.locator('[data-real-job="'+job.job_id+'"]').getByText('监控',{exact:true}).click()
  const log=page.locator('#ccx-log')
  await expect(log).toHaveAttribute('data-live-log','')
  expect(state.seen).toEqual([])
  const poll=()=>page.evaluate(()=>VE.tickets.refresh())
  const unchanged=async()=>{
    expect(state.errors).toEqual([])
    expect(state.writes).toEqual([])
    expect(await page.evaluate(()=>[VE.s.chatDraft,VE.s.messages,VE.s.jobs,VE.s.runs])).toEqual(baseline)
  }
  return {state,job,log,poll,unchanged}
}

test('AC-042 实时日志暂停仍采集，跨 500 行保留焦点与历史，窗口和累计提醒不重复',async({page})=>{
  const {state,job,log,poll,unchanged}=await fixture(page)
  const search=log.locator('[data-log-search]'),pause=log.locator('[data-log-pause]')
  await log.locator('summary').click()
  await expect(log.locator('pre')).toContainText('等待完整日志行')
  state.total=500
  await poll()
  await expect(log.locator('[data-log-line="500"]')).toBeAttached()
  await pause.click()
  await search.fill('row 500')
  job.stop_requested_at=instant
  job.message='请求已登记。'
  state.total=520
  await poll()
  await expect(log.locator('[data-log-state]')).toContainText('新增 20 行')
  await expect(search).toBeFocused()
  await expect(search).toHaveValue('row 500')
  await expect(log.locator('pre')).toContainText('row 500')
  await expect(log.locator('[data-log-notice]')).toHaveCount(1)
  await expect(log.locator('[data-log-window]')).toHaveValue('recent')
  await expect(log.locator('[data-log-notice]')).toContainText('错误提醒 · 20 次')
  await log.locator('[data-log-window]').selectOption('all')
  await expect(log.locator('[data-log-notice]')).toHaveCount(1)
  await expect(log.locator('[data-log-notice]')).toContainText('错误提醒 · 20 次')
  await expect(page.locator('#ticket-monitor .ve-tag')).toHaveText('终止中')
  await expect(page.locator('[data-job-stop]')).toHaveCount(0)
  await log.locator('[data-log-notice] button').first().click()
  await expect(log.locator('[data-log-hit]')).toContainText(message)
  await expect(log.locator('img')).toHaveCount(0)
  await log.locator('[data-log-next]').click()
  await expect(log.locator('[data-log-line="51"]')).toBeAttached()
  state.total=521
  await poll()
  await expect(log.locator('[data-log-state]')).toContainText('新增 1 行')
  await expect(log.locator('[data-log-line="51"]')).toBeAttached()
  await log.locator('[data-log-prev]').click()
  await expect(log.locator('[data-log-line="1"]')).toBeAttached()
  await log.locator('[data-log-window]').selectOption('recent')
  await log.locator('[data-log-notice] button').last().click()
  await expect(log.locator('[data-log-hit]')).toHaveAttribute('data-log-line','519')
  await expect(log.locator('[data-log-page]')).toContainText('片段 2')
  await log.locator('[data-log-level]').selectOption('error')
  await expect(log.locator('[data-log-line]')).toHaveCount(19)
  await log.locator('[data-log-level]').selectOption('')
  await pause.click()
  state.total=522
  await poll()
  await expect(log.locator('[data-log-line="522"]')).toBeAttached()
  await log.locator('summary').click()
  const requests=state.seen.length
  await poll()
  expect(state.seen).toHaveLength(requests)
  await log.locator('summary').click()
  await expect(log.locator('[data-log-notice]')).toHaveCount(1)
  expect(state.seen.every(url=>url.startsWith(livePath))).toBe(true)
  expect(await page.evaluate(()=>window.logRan)).toBeUndefined()
  await unchanged()
})

test('AC-042 重连后只显示当前运行，迟到实时页不得写入终态归档',async({page})=>{
  const {state,job,log,poll,unchanged}=await fixture(page)
  state.total=4
  state.change=record=>{record.run_id='run-'+'6'.repeat(32)}
  await log.locator('summary').click()
  await expect(log.locator('[data-log-state]')).toContainText('暂时无法核实')
  await expect(log.locator('[data-log-line]')).toHaveCount(0)
  state.change=null
  await poll()
  await expect(log.locator('[data-log-line]')).toHaveCount(4)
  state.offline=true
  await poll()
  await expect(log).toContainText('已暂停读取日志')
  state.offline=false
  await poll()
  await expect(log.locator('[data-log-notice]')).toHaveCount(1)
  await expect(log.locator('[data-log-tools]')).toBeVisible()
  let release
  const delayed=new Promise(resolve=>{release=resolve})
  const waiting=page.waitForRequest(request=>request.url().endsWith(livePath+'latest'))
  state.change=()=>delayed
  state.total=5
  await poll()
  await waiting
  Object.assign(job,{status:'failed',can_read_live_log:false,finished_at:instant,log_sha256:'d'.repeat(64)})
  await poll()
  await expect(log.locator('pre')).toContainText('独立归档')
  const returned=page.waitForResponse(r=>r.url().endsWith(livePath+'latest'))
  release()
  await (await returned).finished()
  await expect(log.locator('pre')).toHaveText(/独立归档/)
  await expect(log.locator('[data-log-pause]')).toHaveCount(0)
  expect(state.seen.at(-1)).toBe(path+'/log/pages/latest')
  await unchanged()
})
