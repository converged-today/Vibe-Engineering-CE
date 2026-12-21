// 第 05、09 章 AC-043。模拟自带 INP、R05 和网格作业接口，真实求解请求数必须为零。
import {expect,test} from '@playwright/test'

const key=(kind,n)=>kind+'-'+String(n).repeat(32)
const time='2026-12-18T12:00:00Z'
const digest='c'.repeat(64)
function meshTicket(kind,inp){
  const {job_id,ticket_id,request_id,run_id,pid,exit_code,previous_job_id,input_sha256,solver_sha256,
    submitted_at,started_at,finished_at,status,can_reextract,extraction_id,extractions,message}=inp
  const common={mesh_id:'1'.repeat(64),candidate_sha256:'2'.repeat(64)}
  const source={...common,model_id:kind+'-'+'3'.repeat(64),input_sha256}
  const geometry={mesh_sha256:'4'.repeat(64),topology_sha256:'5'.repeat(64),nodes:88,elements:300,constrained_dofs:24}
  const material={confirmed:true,young_mpa:210000,poisson:0.3}
  const outputs_sha256=Object.fromEntries(['ccx.log','mod.dat','mod.frd','mod.sta','mod.cvg'].map((k,i)=>[k,String(i).repeat(64)]))
  const ticket={...source,job_id,ticket_id,request_id,run_id,pid,exit_code,previous_job_id,solver_sha256,outputs_sha256,
    submitted_at,started_at,finished_at,status,can_reextract,extraction_id,extractions,message}
  if(kind==='contact')return {...ticket,...geometry,...material,master_face:2,slave_face:3,master_body:1,slave_body:2,
    support_face:1,load_face:4,force_n:100,penalty_n_mm3:21000,guide:'xmin-ymin',guide_x_faces:[5,7],
    guide_y_faces:[6,8],gap_mm:0,area_mm2:1,normal_dot:-1}
  const settings={...common,...material,loads:[{kind:'force',faces:[8],force_n:[0,0,-100]}],support_faces:[1]}
  return {...ticket,kind,version:1,results:null,model:{...source,...geometry,settings,element_type:'C3D4',
    bodies:[1],applied_n:[0,0,-100],support_nodes:8,loaded_nodes:4}}
}

async function fixture(page,{mismatch=false,deck=false,old=false,mesh=null,pending=false,busy=false}={}){
  const posts=[],errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  const inp={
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
  const first=mesh?meshTicket(mesh,inp):deck?{
    job_id:inp.job_id,ticket_id:inp.ticket_id,request_id:'fixture-r05.1',run_id:inp.run_id,pid:4312,exit_code:0,
    previous_job_id:null,input_sha256:inp.input_sha256,solver_sha256:digest,revision:'R05',condition:'eight',
    outputs_sha256:{'R05.frd':digest,'R05.dat':digest,'ccx.log':digest},
    submitted_at:time,started_at:time,finished_at:time,status:'incomplete',frequencies_hz:[],
    can_reextract:!old,extraction_id:inp.extraction_id,extractions:inp.extractions,message:'六阶频率读取失败',
  }:inp
  if(pending)Object.assign(first,{can_reextract:false,pending_extraction:{extraction_id:key('extract',2),started_at:time},
    message:'已领取，尚无完成记录。'})
  let current=first
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    const features=mesh?['models','model-summaries','job-summaries','mesh-extraction',mesh==='contact'?'contact':'mechanics-v3']
      :deck?['deck-summaries','deck-extraction']:['models','model-summaries','model-extraction']
    for(const feature of features)catalog.features[feature].available=true
    if(mesh){
      catalog.deck=null
      catalog.features['model-extraction'].available=false
    }
    if(deck){
      catalog.deck=old?'f'.repeat(64):first.input_sha256
      catalog.features.models.available=false
      catalog.features['model-extraction'].available=false
    }
    await route.fulfill({response,json:catalog})
  })
  const path=(mesh?'/api/personal/'+mesh+'/jobs/':deck?'/api/personal/jobs/':'/api/personal/model-jobs/')+first.job_id
  await page.route(url=>/^\/api\/personal\/(model|job|contact\/|statics\/|gap\/|clamp\/)/.test(url.pathname),async route=>{
    const request=route.request(),url=new URL(request.url()).pathname
    const headers={'X-VE-Workspace':request.headers()['x-ve-workspace']}
    const reply=json=>route.fulfill({headers,json})
    if(mesh&&request.method()==='GET'&&url.endsWith('job-summaries'))return reply({jobs:url.endsWith('/'+mesh+'/job-summaries')?[current]:[]})
    if(request.method()==='GET'&&url.endsWith(deck?'/job-summaries':'/model-job-summaries'))return reply({jobs:[current]})
    if(request.method()==='GET'&&url===path)return reply(current)
    posts.push({method:request.method(),url,body:request.postDataJSON()})
    if(request.method()!=='POST'||url!==path+'/extract')return route.abort()
    if(busy)return route.fulfill({status:409,headers,json:{detail:'本机仍在提取。'}})
    const status=posts.length===1?'incomplete':'completed'
    const extraction_id=key('extract',posts.length+1)
    const row={extraction_id,previous_extraction_id:current.extraction_id,started_at:time,finished_at:time,status,
      message:status==='completed'?'提取成功':'再次解析失败'}
    if(current.pending_extraction)Object.assign(row,{interrupted:true,message:'已补记未完成尝试。'})
    const values=mesh==='statics'?{results:{max_displacement_mm:0.25,balance_error:0,applied_n:[0,0,-100],reaction_n:[0,0,100],
      max_displacement_node:1,max_mises_node:2,max_mises_mpa:7,strain_energy_j:1,frd_sha256:first.outputs_sha256['mod.frd']}}
      :mesh==='contact'?{max_displacement_mm:0.25,balance_error:0,reaction_z_n:100,contact_force_n:100,shear_force_n:0,
        contact_area_mm2:1,max_overclosure_mm:0.0001,contact_points:3,iterations:4}
      :deck?{frequencies_hz:[200,310,440,450,597,630]}:{max_displacement:0.05,reaction_force:[-10000,0,0]}
    const next={...current,extraction_id,extractions:[...current.extractions,row],status,message:row.message,
      can_reextract:status==='incomplete',...(status==='completed'?values:{})}
    delete next.pending_extraction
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

test('AC-043 R05 按八孔失败提取号重读六阶模态，保留运行与历次尝试',async({page})=>{
  const {first,posts,path,errors,demo}=await fixture(page,{deck:true})
  const dialog=page.locator('dialog[open]')
  for(const n of [1,2]){
    await dialog.locator('[data-model-extract]').click()
    await expect(dialog).toContainText('R05 · 八孔固定 · 六阶模态')
    await expect(dialog).toContainText(first.input_sha256)
    await expect(dialog).toContainText('不启动求解，不自动采信')
    await dialog.locator('[data-extract-confirm]').evaluate(b=>{b.click();b.click()})
    await expect(dialog).toContainText('最近提取号　'+key('extract',n+1))
    expect(posts).toHaveLength(n)
    const {ticket_id,request_id,run_id,input_sha256}=first
    expect(posts[n-1]).toEqual({method:'POST',url:path+'/extract',body:{
      ticket_id,request_id,run_id,input_sha256,extraction_id:key('extract',n),
    }})
    await expect(dialog.locator('[data-mode]')).toHaveCount(n===1?0:6)
  }
  await expect(dialog.locator('[data-mode="6"]')).toContainText('630.000 Hz')
  await expect(dialog.locator('[data-model-extract]')).toHaveCount(0)
  await expect(dialog).toContainText(first.run_id)
  await expect(dialog).toContainText('未采信')
  await dialog.locator('[data-extraction-history] summary').click()
  for(const n of [1,2,3])await expect(dialog.locator('[data-extraction-history] pre')).toContainText(key('extract',n))
  expect(await page.evaluate(()=>[VE.s.jobs,VE.s.runs])).toEqual(demo)
  expect(errors).toEqual([])
})

test('AC-043 R05 旧输入保留原运行回看，不提供重读或主动重算',async({page})=>{
  const {first,posts,errors}=await fixture(page,{deck:true,old:true})
  const monitor=page.locator('#ticket-monitor')
  await expect(monitor).toContainText('仅可回看原票据')
  await expect(monitor).toContainText(first.extraction_id)
  await expect(monitor).toContainText(first.run_id)
  await expect(monitor.locator('[data-model-extract], [data-ve=ccxSubmit]')).toHaveCount(0)
  expect(posts).toEqual([])
  expect(errors).toEqual([])
})

for(const mesh of ['contact','statics'])test('AC-043 '+mesh+' 只按原网格票据重新提取，解析失败换号再读',async({page})=>{
  const {first,posts,path,errors,demo}=await fixture(page,{mesh})
  const {ticket_id,request_id,run_id,input_sha256,model_id,mesh_id,candidate_sha256}=first
  const dialog=page.locator('dialog[open]')
  const output=dialog.locator(mesh==='contact'?'[data-contact-output="contact_force_n"]':'[data-result="max_mises_mpa"]')
  for(const n of [1,2]){
    await dialog.locator('[data-model-extract]').click()
    await expect(dialog).toContainText('不启动求解，不自动采信')
    for(const field of [model_id,mesh_id,candidate_sha256,input_sha256,run_id])await expect(dialog).toContainText(field)
    await dialog.locator('[data-extract-confirm]').evaluate(button=>{button.click();button.click()})
    await expect(dialog).toContainText('最近提取号　'+key('extract',n+1))
    expect(posts).toHaveLength(n)
    expect(posts[n-1]).toEqual({method:'POST',url:path+'/extract',body:{
      ticket_id,request_id,run_id,input_sha256,model_id,mesh_id,candidate_sha256,extraction_id:key('extract',n),
    }})
    if(n===1)await expect(output).toHaveCount(0)
  }
  await expect(output).toContainText(mesh==='contact'?'100 N':'7 MPa')
  await expect(dialog.locator('[data-model-extract]')).toHaveCount(0)
  await expect(dialog).toContainText(run_id)
  await expect(dialog).toContainText('未采信')
  await dialog.locator('[data-extraction-history] summary').click()
  for(const n of [1,2,3])await expect(dialog.locator('[data-extraction-history] pre')).toContainText(key('extract',n))
  expect(await page.evaluate(()=>[VE.s.jobs,VE.s.runs])).toEqual(demo)
  expect(errors).toEqual([])
})

test('AC-043 待核实记录仅可补记中断，重读静力结果必须再次确认',async({page})=>{
  const {first,posts,path,errors,demo}=await fixture(page,{pending:true,mesh:'statics'})
  const dialog=page.locator('dialog[open]')
  const check=dialog.locator('[data-extract-interruption]')
  const retry=dialog.locator('[data-model-extract]')
  const confirm=dialog.locator('[data-extract-confirm]')
  const {ticket_id,request_id,run_id,input_sha256,model_id,mesh_id,candidate_sha256,extraction_id,pending_extraction}=first
  const identity={ticket_id,request_id,run_id,input_sha256,model_id,mesh_id,candidate_sha256}
  await expect(dialog.locator('[data-extraction-pending]')).toContainText(pending_extraction.extraction_id)
  await expect(retry).toHaveCount(0)
  await check.click()
  await expect(confirm).toHaveText('确认核实中断')
  await expect(dialog).toContainText('不会重新提取、启动求解或自动采信')
  for(const field of [extraction_id,pending_extraction.extraction_id,pending_extraction.started_at,run_id])await expect(dialog).toContainText(field)
  await dialog.locator('[data-extract-back]').click()
  await check.click()
  expect(posts).toEqual([])
  await confirm.evaluate(button=>{button.click();button.click()})
  await expect(dialog.locator('[data-extraction-interrupted]')).toContainText('未自动重新提取')
  await expect(check).toHaveCount(0)
  await expect(dialog.locator('[data-mechanics-output], [data-static-field]')).toHaveCount(0)
  await dialog.locator('[data-extraction-history] summary').click()
  await expect(dialog.locator('[data-extraction-history] pre')).toContainText('第 2 次 · 提取中断，未完成')
  await retry.click()
  await expect(confirm).toHaveText('确认重新提取')
  expect(posts).toEqual([{method:'POST',url:path+'/extract',body:{...identity,extraction_id,
    interrupted_extraction_id:pending_extraction.extraction_id}}])
  await confirm.click()
  await expect(dialog.locator('[data-result="max_mises_mpa"]')).toContainText('7 MPa')
  expect(posts).toHaveLength(2)
  expect(posts[1]).toEqual({method:'POST',url:path+'/extract',body:{...identity,extraction_id:pending_extraction.extraction_id}})
  await expect(dialog).toContainText('未采信')
  expect(await page.evaluate(()=>[VE.s.jobs,VE.s.runs])).toEqual(demo)
  expect(errors).toEqual([])
})

test('AC-043 仍在提取时不补记中断、不开放重读',async({page})=>{
  const {posts,errors}=await fixture(page,{pending:true,busy:true})
  const dialog=page.locator('dialog[open]')
  await dialog.locator('[data-extract-interruption]').click()
  await dialog.locator('[data-extract-confirm]').click()
  await expect(dialog.locator('[role=alert]')).toContainText('无法确认提取是否中断。本机仍在提取')
  await expect(dialog.locator('[data-extract-confirm]')).toBeDisabled()
  await dialog.locator('[data-extract-back]').click()
  await expect(dialog.locator('[data-extraction-pending]')).toBeVisible()
  await expect(dialog.locator('[data-model-extract], [data-extraction-interrupted]')).toHaveCount(0)
  expect(posts).toHaveLength(1)
  expect(errors).toEqual([])
})
