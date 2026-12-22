// 第 05、09 章 AC-039/040。只模拟受管作业票据，不启动进程。
import {test,expect} from '@playwright/test'

const token=(kind,n)=>kind+'-'+String(n).repeat(32)
const digest=n=>String(n).repeat(64)
const start='2026-12-18T12:00:00Z',requested='2026-12-18T12:00:08.125000+00:00',end='2026-12-18T12:00:10Z'
function ticket(kind) {
  const job={job_id:token('job',1),ticket_id:token('ticket',2),request_id:'stop.'+kind,run_id:token('run',3),
    submitted_at:start,started_at:start,finished_at:null,pid:4212,status:'running',can_stop:true,solver_sha256:digest(1),
    input_sha256:digest(2),outputs_sha256:{},previous_job_id:token('job',5),message:'本机求解中。'}
  if(kind==='deck')return {...job,revision:'R05',condition:'eight',frequencies_hz:[]}
  if(kind==='inp')return {...job,model_id:token('model',5),normalized_sha256:digest(3),analysis:'static',name:'支架.inp'}
  const source={model_id:kind+'-'+digest(6),mesh_id:digest(4),candidate_sha256:digest(5),input_sha256:job.input_sha256}
  if(kind==='contact')return {...job,...source,master_face:2,slave_face:3,support_face:1,load_face:4}
  return {...job,...source,kind,version:1,model:{...source,bodies:[1],element_type:'C3D4',applied_n:[1,0,0],
    settings:{confirmed:true,loads:[],support_faces:[1]},loaded_nodes:2,support_nodes:1}}
}

async function fixture(page,kind,{race=false,mismatch=false,shared=false,undelivered=false,force=false}={}) {
  const errors=[],posts=[],logs=[],job=ticket(kind)
  if(shared)job.report_plan_sha256=digest(8)
  let live={...job}
  const prefix=kind==='inp'?'/model-':kind==='deck'?'/':'/'+kind+'/'
  const path=prefix+'jobs/'+job.job_id
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    catalog.deck=kind==='deck'?job.input_sha256:null
    for(const key of ['job-stop','job-cancel','job-logs','job-summaries','models','deck-summaries','model-summaries',
      ...(kind==='statics'?['mechanics-v3']:kind==='contact'?['contact']:[])])catalog.features[key].available=true
    await route.fulfill({response,json:catalog})
  })
  await page.route(url=>/^\/api\/personal\/(?:(?:statics|contact|gap|clamp)\/)?(?:model-)?job(?:s|-summaries)/.test(url.pathname),async route=>{
    const req=route.request(),url=new URL(req.url()).pathname.slice('/api/personal'.length)
    const headers={'X-VE-Workspace':req.headers()['x-ve-workspace']}
    const reply=json=>route.fulfill({headers,json})
    if(req.method()==='GET'){
      if(url.endsWith('job-summaries')) {
        const {can_stop,force_token,stop_state,...summary}=live
        return reply({jobs:url===prefix+'job-summaries'?[summary]:[]})
      }
      if(url===path)return reply(live)
      if(url===path+'/log/pages/latest'){
        logs.push(url)
        const {job_id,ticket_id,request_id,run_id,input_sha256,log_sha256}=live
        return reply({job_id,ticket_id,request_id,run_id,input_sha256,log_sha256,source:'ccx.log',parser_version:1,
          page:1,pages:1,total_lines:1,first_error:null,error_count:0,warning_count:0,
          lines:[{line:1,offset:0,level:'info',text:'partial output'}]})
      }
      return route.abort()
    }
    posts.push([req.method(),url,req.postDataJSON()])
    if(force&&url===path+'/force-stop'){
      const {force_token,...previous}=live
      live={...previous,stop_state:'requested',force_requested_at:'2026-12-18T12:00:20Z'}
      return reply(live)
    }
    if(url!==path+'/stop')return route.abort()
    const {can_stop,...raw}=live
    const next={...raw,stop_requested_at:requested,message:undelivered?'停止请求未能送达，仍在等待原进程退出。':'已登记停止请求。'}
    if(force)next.stop_state='waiting'
    if(mismatch)return reply({...next,run_id:token('run',9)})
    if(race)Object.assign(next,{status:'completed',finished_at:end,exit_code:0,message:'正常完成。',frequencies_hz:[1,2,3,4,5,6]})
    live=next
    return reply(live)
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const demo=await page.evaluate(()=>{VE.jobs();return [VE.s.jobs,VE.s.runs,VE.s.chatDraft]})
  const row=page.locator('[data-real-job="'+job.job_id+'"]')
  await row.getByText('监控',{exact:true}).click()
  const monitor=page.locator('#ticket-monitor')
  await expect(monitor).toContainText('本机求解中')
  const stopped=()=>{live={...live,status:'canceled',exit_code:-15,finished_at:end,log_sha256:digest(9),message:'确认停止。'}}
  const expire=()=>{live={...live,stop_state:'timeout',force_token:token('force',6)}}
  return {errors,posts,logs,job,path,row,monitor,stopped,demo,expire}
}

test('正常停止超时后可继续等待，只有再次确认才强制终止原受管运行',async({page})=>{
  const {errors,posts,job,path,monitor,expire}=await fixture(page,'inp',{force:true})
  await monitor.locator('[data-job-stop]').click()
  await page.locator('[data-stop-confirm]').click()
  const force=monitor.locator('[data-job-force-stop]')
  await expect(monitor.locator('[data-stop-state]')).toContainText('仍在等待')
  await expect(force).toHaveCount(0)
  expire()
  await force.click()
  await expect(page.locator('dialog[open]')).toContainText('强制终止无法撤销')
  await page.getByRole('button',{name:'继续等待'}).click()
  await expect(force).toBeVisible()
  expect(posts).toHaveLength(1)
  await force.click()
  await page.locator('[data-stop-confirm]').evaluate(b=>{b.click();b.click()})
  await expect(monitor.locator('[data-stop-state]')).toContainText('强制终止请求已登记')
  await expect(monitor.locator('.ve-tag')).toHaveText('终止中')
  await expect(force).toHaveCount(0)
  const {ticket_id,request_id,input_sha256,run_id}=job
  expect(posts[1]).toEqual(['POST',path+'/force-stop',{ticket_id,request_id,input_sha256,run_id,
    stop_requested_at:requested,force_token:token('force',6),confirmed:true}])
  expect(posts).toHaveLength(2)
  expect(errors).toEqual([])
})

for(const kind of ['deck','inp','contact','statics'])test('受管运行 '+kind+' 停止需单独确认，实际退出后才显示已停止并保留日志',async({page})=>{
  const {errors,posts,logs,job,path,row,monitor,stopped,demo}=await fixture(page,kind)
  const dialog=page.locator('dialog[open]'),button=monitor.locator('[data-job-stop]')
  await expect(row).not.toContainText('撤销排队')
  await button.click()
  for(const field of ['工况','阶段','已运行','其他作业继续',job.run_id,job.input_sha256])await expect(dialog).toContainText(field)
  await dialog.locator('[data-stop-back]').click()
  await button.click()
  expect(posts).toEqual([])
  await dialog.locator('[data-stop-confirm]').evaluate(b=>{b.click();b.click()})
  await expect(monitor.locator('.ve-tag')).toHaveText('终止中')
  await expect(row).toContainText('终止中')
  await expect(button).toHaveCount(0)
  await expect(monitor.locator('#ccx-log')).toHaveCount(0)
  await expect(monitor.locator('[data-stop-time]')).toContainText(requested)
  stopped()
  await expect(monitor.locator('.ve-tag')).toHaveText('已停止')
  await expect(row).toContainText('已停止')
  await expect(button).toHaveCount(0)
  await expect(monitor.locator('#ccx-files')).toContainText(job.previous_job_id)
  await expect(monitor.locator('#ccx-files')).toContainText(requested)
  expect(logs).toEqual([])
  await monitor.locator('#ccx-log summary').click()
  await expect(monitor.locator('#ccx-log pre')).toContainText('partial output')
  expect(logs).toEqual([path+'/log/pages/latest'])
  const {ticket_id,request_id,input_sha256,run_id}=job
  expect(posts).toEqual([['POST',path+'/stop',{ticket_id,request_id,input_sha256,run_id}]])
  expect(await page.evaluate(()=>[VE.s.jobs,VE.s.runs,VE.s.chatDraft])).toEqual(demo)
  expect(errors).toEqual([])
})

test('停止与正常完成交错时保留请求时间，按原票据展示实际终态',async({page})=>{
  const {monitor,posts,errors}=await fixture(page,'deck',{race:true})
  await monitor.locator('[data-job-stop]').click()
  await page.locator('[data-stop-confirm]').click()
  await expect(monitor.locator('.ve-tag')).toHaveText('执行完成')
  await expect(monitor.locator('[data-mode]')).toHaveCount(6)
  await expect(monitor.locator('[data-stop-time]')).toContainText(requested)
  await expect(monitor).not.toContainText('已停止')
  expect(posts).toHaveLength(1)
  expect(errors).toEqual([])
})

test('停止回执错配后不自动重试、不声称已停止',async({page})=>{
  const {monitor,posts,errors}=await fixture(page,'inp',{mismatch:true})
  await monitor.locator('[data-job-stop]').click()
  await page.locator('[data-stop-confirm]').click()
  await expect(page.locator('dialog[open] [role=alert]')).toContainText('未核实停止请求')
  await expect(page.locator('[data-stop-confirm]')).toBeDisabled()
  await page.locator('[data-stop-back]').click()
  await expect(monitor.locator('.ve-tag')).toHaveText('运行中')
  expect(posts).toHaveLength(1)
  expect(errors).toEqual([])
})

test('共享报告计划不得从作业监控停止求解',async({page})=>{
  const {monitor,posts,errors}=await fixture(page,'inp',{shared:true})
  await expect(monitor.locator('[data-job-stop]')).toHaveCount(0)
  expect(posts).toEqual([])
  expect(errors).toEqual([])
})

test('停止请求未送达时保留原消息并继续等待',async({page})=>{
  const {monitor,posts,errors}=await fixture(page,'inp',{undelivered:true})
  await monitor.locator('[data-job-stop]').click()
  await page.locator('[data-stop-confirm]').click()
  await expect(monitor).toContainText('停止请求未能送达，仍在等待原进程退出。')
  await expect(monitor.locator('.ve-tag')).toHaveText('终止中')
  await expect(monitor.locator('[data-job-stop]')).toHaveCount(0)
  expect(posts).toHaveLength(1)
  expect(errors).toEqual([])
})
