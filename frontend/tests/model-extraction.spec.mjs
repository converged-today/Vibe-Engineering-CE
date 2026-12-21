// 第 05、09 章 AC-043。仅拦截浏览器的自带 INP 接口，真实求解请求数必须为零。
import {expect,test} from '@playwright/test'

const key=(kind,n)=>kind+'-'+String(n).repeat(32)
const time='2026-12-18T12:00:00Z'
const digest='c'.repeat(64)
async function fixture(page,{mismatch=false}={}){
  const posts=[],errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  const first={
    job_id:key('job',1),ticket_id:key('ticket',2),request_id:'fixture-extract.1',
    model_id:key('model',3),run_id:key('run',4),pid:4312,exit_code:0,previous_job_id:null,
    input_sha256:'a'.repeat(64),normalized_sha256:'b'.repeat(64),solver_sha256:digest,
    outputs_sha256:{'mod.frd':digest,'mod.dat':digest,'ccx.log':digest},
    analysis:'static',modes:0,nodes:88,elements:300,element_types:['C3D4'],constrained_dofs:24,
    name:'拉杆.inp',submitted_at:time,started_at:time,finished_at:time,status:'incomplete',
    frequencies_hz:[],max_displacement:null,reaction_force:[],can_reextract:true,extraction_id:key('extract',1),
    extractions:[{extraction_id:key('extract',1),previous_extraction_id:null,started_at:time,finished_at:time,
      status:'incomplete',message:'首次解析失败'}],message:'未提取位移',
  }
  let current=first
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    for(const feature of ['models','model-summaries','model-extraction'])catalog.features[feature].available=true
    await route.fulfill({response,json:catalog})
  })
  const path='/api/personal/model-jobs/'+first.job_id
  await page.route(url=>url.pathname.startsWith('/api/personal/model'),async route=>{
    const request=route.request(),url=new URL(request.url()).pathname
    const headers={'X-VE-Workspace':request.headers()['x-ve-workspace']}
    const reply=json=>route.fulfill({headers,json})
    if(request.method()==='GET'&&url.endsWith('/model-job-summaries'))return reply({jobs:[current]})
    if(request.method()==='GET'&&url===path)return reply(current)
    posts.push({method:request.method(),url,body:request.postDataJSON()})
    if(request.method()!=='POST'||url!==path+'/extract')return route.abort()
    const status=posts.length===1?'incomplete':'completed'
    const extraction_id=key('extract',posts.length+1)
    const row={extraction_id,previous_extraction_id:current.extraction_id,started_at:time,finished_at:time,status,
      message:status==='completed'?'提取成功':'再次解析失败'}
    const next={...current,extraction_id,extractions:[...current.extractions,row],status,message:row.message,
      can_reextract:status==='incomplete',...(status==='completed'?{max_displacement:0.05,reaction_force:[-10000,0,0]}:{})}
    if(mismatch)return reply({...next,run_id:key('run',9)})
    current=next
    return reply(current)
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const demo=await page.evaluate(()=>{VE.jobs();return [VE.s.jobs,VE.s.runs]})
  await page.locator('[data-real-job="'+first.job_id+'"]').getByText('监控',{exact:true}).click()
  return {first,posts,path,errors,demo}
}

test('AC-043 初次和再次提取失败均按当前失败号重读，不重跑求解或自动采信',async({page})=>{
  const {first,posts,path,errors,demo}=await fixture(page)
  const dialog=page.locator('dialog[open]')
  const retry=dialog.locator('[data-model-extract]')
  await retry.click()
  await expect(dialog).toContainText('不启动求解，不自动采信')
  await expect(dialog).toContainText(first.run_id)
  await expect(dialog).toContainText(first.extraction_id)
  await dialog.locator('[data-extract-back]').click()
  await expect(retry).toBeVisible()
  expect(posts).toEqual([])
  for(const n of [1,2]){
    await retry.click()
    await dialog.locator('[data-extract-confirm]').evaluate(button=>{button.click();button.click()})
    await expect(dialog).toContainText('最近提取号　'+key('extract',n+1))
    expect(posts).toHaveLength(n)
    const {ticket_id,request_id,model_id,run_id,input_sha256,normalized_sha256}=first
    expect(posts[n-1]).toEqual({method:'POST',url:path+'/extract',body:{
      ticket_id,request_id,model_id,run_id,input_sha256,normalized_sha256,extraction_id:key('extract',n),
    }})
    if(n===1)await expect(dialog.locator('[data-displacement]')).toHaveCount(0)
  }
  await expect(retry).toHaveCount(0)
  await expect(dialog.locator('[data-displacement]')).toContainText('0.05')
  await expect(dialog).toContainText('未采信')
  await dialog.locator('[data-extraction-history] summary').click()
  const history=dialog.locator('[data-extraction-history] pre')
  for(const name of ['首次解析失败','再次解析失败','提取成功'])await expect(history).toContainText(name)
  expect(await page.evaluate(()=>[VE.s.jobs,VE.s.runs])).toEqual(demo)
  expect(errors).toEqual([])
})

test('AC-043 运行号异常的回执不会展示结果或覆盖原记录',async({page})=>{
  const {first,posts,errors}=await fixture(page,{mismatch:true})
  await page.locator('[data-model-extract]').click()
  await page.locator('[data-extract-confirm]').click()
  await expect(page.locator('dialog[open] [role=alert]')).toContainText('未核实提取回执')
  await expect(page.locator('[data-extract-confirm]')).toBeDisabled()
  await page.locator('[data-extract-back]').click()
  await expect(page.locator('#ticket-monitor')).toContainText(first.extraction_id)
  await expect(page.locator('[data-displacement]')).toHaveCount(0)
  expect(posts).toHaveLength(1)
  expect(errors).toEqual([])
})
