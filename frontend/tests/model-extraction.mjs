// AC-043。只调用合成提取接口，不读取文件或启动求解器。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {contactItem} from '../src/v1/contact-results.js'
import {kinds,mechanicsItem} from '../src/v1/mechanics-results.js'
import {mountExtraction} from '../src/v1/model-extraction.js'

const id=kind=>kind+'-'+'1'.repeat(32)
const now='2026-12-18T12:00:00Z'
const digest='a'.repeat(64)
const original=()=>({
  job_id:id('job'),ticket_id:id('ticket'),model_id:id('model'),run_id:id('run'),request_id:'fixture.1',
  input_sha256:digest,normalized_sha256:'b'.repeat(64),solver_sha256:'c'.repeat(64),
  outputs_sha256:{'ccx.log':digest,'mod.dat':digest,'mod.frd':digest},name:'试件.inp',pid:41,exit_code:0,
  submitted_at:now,started_at:now,finished_at:now,analysis:'static',constrained_dofs:12,nodes:10,
  elements:6,element_types:['C3D4'],modes:0,frequencies_hz:[],max_displacement:null,reaction_force:[],
  status:'incomplete',can_reextract:true,extraction_id:id('extract'),
  extractions:[{extraction_id:id('extract'),previous_extraction_id:null,started_at:now,finished_at:now,status:'incomplete',message:'首次读取失败'}],
})
function deckTicket(){
  const {job_id,ticket_id,run_id,request_id,pid,exit_code,input_sha256,solver_sha256,
    submitted_at,started_at,finished_at,status,can_reextract,extraction_id,extractions}=original()
  return {job_id,ticket_id,run_id,request_id,pid,exit_code,input_sha256,solver_sha256,
    submitted_at,started_at,finished_at,status,can_reextract,extraction_id,extractions,
    revision:'R05',condition:'eight',frequencies_hz:[],previous_job_id:null,
    outputs_sha256:{'ccx.log':digest,'R05.dat':'c'.repeat(64),'R05.frd':'d'.repeat(64)}}
}
function attempt(job,status='completed'){
  const extraction_id='extract-'+String(job.extractions.length+1).repeat(32)
  const started_at=job.extractions.at(-1).finished_at
  const row={extraction_id,status,started_at,finished_at:started_at,previous_extraction_id:job.extraction_id,
    message:status==='incomplete'?'提取失败':'提取成功'}
  const result={...structuredClone(job),status,extraction_id,extractions:[...structuredClone(job.extractions),row],can_reextract:status==='incomplete'}
  if(status==='completed'){
    if(job.kind||job.model_id?.startsWith('contact-'))Object.assign(result,meshOutput(job))
    else if(job.analysis==='static')Object.assign(result,{max_displacement:0.1,reaction_force:[1,0,0]})
    else result.frequencies_hz=job.revision==='R05'?[82.1,93,108,121,135,148]:[82.1,93]
  }
  return result
}
function fixture(t){
  const calls=[],state={}
  const view={
    session:{workspace:'test',hasModelExtraction:true},esc:String,
    modal(title,html,setup){
      const confirm={},back={},alert={}
      const body={isConnected:true,querySelector:k=>({'[data-extract-confirm]':confirm,'[data-extract-back]':back,'[role=alert]':alert})[k]}
      Object.assign(state,{title,html,body,confirm,back,alert})
      setup(body)
    },
  }
  globalThis.document={createElement:()=>({dataset:{},isConnected:true})}
  t.after(()=>{delete globalThis.document})
  const mount=(job,respond)=>{
    const actions={prepend:b=>{target.button=b},insertAdjacentHTML:(_,html)=>{target.history=(target.history||'')+html}}
    const target={dataset:{id:job.job_id},isConnected:true,querySelector:()=>actions}
    mountExtraction({view,job,target,request:async (path,data)=>{
      calls.push([path,data])
      return respond?respond(data):attempt(job)
    },refresh:async()=>calls.push('refresh'),monitor:id=>calls.push(id)})
    return target
  }
  return {mount,state,calls,view}
}

test('只允许完整、退出码为零、明确可重读的自带静力与模态票据',t=>{
  const {mount,calls,view}=fixture(t)
  for (const patch of [{analysis:'contact'},{analysis:'statics'},{status:'queued'},{status:'failed'},
      {status:'completed'},{exit_code:'0'},{exit_code:1},{can_reextract:1},{can_reextract:false},
      {job_id:'../job'},{run_id:null},{model_id:'malformed'},{ticket_id:''},{request_id:'a b'},
      {summary:true},{pid:0},{outputs_sha256:{}},{normalized_sha256:'bad'},{solver_sha256:'bad'},
      {input_sha256:undefined},{finished_at:null},{extraction_id:null},{extractions:[]}])
    assert.equal(mount({...original(),...patch}).button,undefined,JSON.stringify(patch))
  view.session.hasModelExtraction=false
  assert.equal(mount(original()).button,undefined)
  assert.deepEqual(calls,[])
})

test('取消、关闭、切换工作区、修改运行身份均不发请求',async t=>{
  const {mount,state,calls,view}=fixture(t)
  for(const change of [()=>state.body.isConnected=false,job=>job.run_id=id('job'),()=>view.session.workspace='other']){
    const job=original()
    mount(job).button.onclick()
    assert.match(state.html,/仅重读.*不启动求解.*不自动采信/)
    change(job)
    await state.confirm.onclick()
  }
  assert.deepEqual(calls,[])
})

test('双击仅提交七项身份，原请求号不变，成功后重开原作业核验，重读异常拒绝显示',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=original(),copy=structuredClone(job)
  mount(job).button.onclick()
  await Promise.all([state.confirm.onclick(),state.confirm.onclick()])
  assert.equal(calls.length,3)
  const [path,body]=calls[0]
  assert.equal(body.extraction_id,job.extraction_id)
  assert.equal(path,'/model-jobs/'+job.job_id+'/extract')
  assert.deepEqual(body,{ticket_id:job.ticket_id,model_id:job.model_id,run_id:job.run_id,request_id:job.request_id,
    input_sha256:job.input_sha256,normalized_sha256:job.normalized_sha256,extraction_id:body.extraction_id})
  assert.deepEqual(calls.slice(1),['refresh',job.job_id])
  assert.deepEqual(job,copy)
  const completed=attempt(job)
  const verified=mount(completed)
  assert.ok(verified.history.includes(completed.extraction_id))
  assert.equal(verified.button,undefined)
  for(const patch of [{max_displacement:22},{run_id:id('job')},{extractions:[]},{outputs_sha256:{}}])
    assert.match(mount({...completed,...patch}).textContent,/无法核实/)
})

test('解析仍不完整时保留原尝试和原运行，下次确认分配新提取号',async t=>{
  const {mount,state,calls}=fixture(t)
  const job={...original(),analysis:'frequency',modes:2}
  mount(job,body=>attempt(job,'incomplete')).button.onclick()
  await state.confirm.onclick()
  const first=calls[0][1]
  const retry=mount(attempt(job,'incomplete'))
  assert.match(retry.history,/提取失败/)
  retry.button.onclick()
  await state.confirm.onclick()
  const second=calls[3][1]
  assert.equal(first.extraction_id,job.extraction_id)
  assert.equal(second.extraction_id,attempt(job,'incomplete').extraction_id)
  assert.equal(first.run_id,second.run_id)
  assert.deepEqual(calls.slice(4),['refresh',job.job_id])
})

test('返回错误的票据、请求、模型、原始输出、提取号、历史链和数值时拒绝显示',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=original()
  for(const change of [
    ...['job_id','ticket_id','request_id','model_id','run_id','input_sha256','normalized_sha256',
      'solver_sha256','started_at','extraction_id','analysis'].map(k=>x=>{x[k]='other'}),
    x=>x.pid++,x=>x.outputs_sha256['mod.dat']='b'.repeat(64),
    x=>x.extractions.at(-1).previous_extraction_id=null,x=>x.extractions.at(-1).status='incomplete',
    x=>x.extractions[0].message='替换原记录',
    x=>x.reaction_force=[],x=>x.max_displacement=-1,
  ]){
    mount(job,body=>{const result=attempt(job);change(result);return result}).button.onclick()
    await state.confirm.onclick()
    assert.match(state.alert.textContent,/未核实提取回执/)
    assert.equal(state.confirm.disabled,true)
  }
  assert.ok(calls.every(Array.isArray))
})

test('请求中关闭对话框不会抢回当前页面或重复提交',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=original()
  mount(job,body=>{state.body.isConnected=false;return attempt(job)}).button.onclick()
  await state.confirm.onclick()
  assert.deepEqual(calls.slice(1),['refresh'])
})

test('重送原失败号返回最新票据时，要求尝试链完整并保留已核验的记录',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=original()
  const completed=attempt(attempt(job,'incomplete'))
  mount(job,()=>completed).button.onclick()
  await state.confirm.onclick()
  assert.equal(calls[0][1].extraction_id,job.extraction_id)
  assert.deepEqual(calls.slice(1),['refresh',job.job_id])
  assert.match(mount(completed).history,/提取记录 · 3 次/)
  assert.match(mount(job).textContent,/无法核实/)
})

test('原失败号未变、服务拒绝或请求中断时不自动重试，返回监控只读取原票据',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=original()
  for(const response of [()=>job,()=>{throw Error('原始文件已变化')}]) {
    mount(job,response).button.onclick()
    await state.confirm.onclick()
    await state.confirm.onclick()
    assert.equal(state.confirm.disabled,true)
    assert.match(state.alert.textContent,/未核实/)
    state.back.onclick()
    assert.equal(calls.pop(),job.job_id)
    assert.equal(calls.pop()[1].extraction_id,job.extraction_id)
    assert.deepEqual(calls,[])
  }
})

test('R05 八孔仅发送本票据的五个身份字段，返回六阶正频率，失败后换号不换运行',async t=>{
  const {mount,state,calls,view}=fixture(t)
  Object.assign(view.session,{deck:digest,hasDeckExtraction:true,hasModelExtraction:false})
  const ticket=deckTicket(),next=attempt(ticket,'incomplete')
  mount(ticket,()=>next).button.onclick()
  assert.match(state.html,/R05 · 八孔固定 · 六阶模态/)
  assert.ok(state.html.includes(ticket.input_sha256))
  await Promise.all([state.confirm.onclick(),state.confirm.onclick()])
  mount(next).button.onclick()
  await state.confirm.onclick()
  const expected=[ticket,next].flatMap(({ticket_id,request_id,run_id,input_sha256,extraction_id})=>[
    ['/jobs/'+ticket.job_id+'/extract',{ticket_id,request_id,run_id,input_sha256,extraction_id}],
    'refresh',ticket.job_id,
  ])
  assert.deepEqual(calls,expected)
  const final=attempt(next),monitor=mount(final)
  assert.equal(monitor.button,undefined)
  assert.match(monitor.history,/提取记录 · 3 次/)
  assert.match(mount({...final,frequencies_hz:[1,2,3,4,5,6]}).textContent,/无法核实/)
})

test('R05 的旧输入仅可查看历史，禁止使用 INP 开关、混合票据或已换版的确认框重读',async t=>{
  const {mount,state,calls,view}=fixture(t)
  const job=deckTicket()
  view.session.deck=digest
  assert.equal(mount(job).button,undefined)
  view.session.hasDeckExtraction=true
  for(const patch of [
    {revision:'R04'},{condition:'four'},{model_id:null},{analysis:'frequency'},
    {outputs_sha256:original().outputs_sha256},{outputs_sha256:{...job.outputs_sha256,'mod.dat':digest}},
    {normalized_sha256:digest},{exit_code:1},{run_id:null},{can_reextract:false},
  ])assert.equal(mount({...job,...patch}).button,undefined)
  mount(job).button.onclick()
  view.session.deck='f'.repeat(64)
  await state.confirm.onclick()
  assert.match(state.alert.textContent,/变化/)
  const old=mount(job)
  assert.ok(old.history.includes(job.extraction_id))
  assert.match(old.history,/仅可回看/)
  assert.equal(old.button,undefined)
  assert.deepEqual(calls,[])
})

test('R05 重读拒绝不同输入、文件、运行、工况和不足六阶或非正频率，不展示串用值',async t=>{
  const {mount,state,calls,view}=fixture(t)
  Object.assign(view.session,{deck:digest,hasDeckExtraction:true})
  const job=deckTicket()
  for(const patch of [
    {input_sha256:'f'.repeat(64)},{run_id:'run-'+'2'.repeat(32)},{revision:'R04'},{condition:'four'},
    {outputs_sha256:{...job.outputs_sha256,'R05.dat':digest}},{outputs_sha256:{...job.outputs_sha256,'R05.frd':digest}},
    {frequencies_hz:[1,2,3,4,5]},{frequencies_hz:[1,2,3,4,5,0]},{frequencies_hz:[1,2,3,4,5,-1]},
    {frequencies_hz:[1,2,3,4,5,Infinity]},{frequencies_hz:[1,2,3,4,6,5]},attempt(original()),
  ]){
    const result={...attempt(job),...patch}
    mount(job,()=>result).button.onclick()
    await state.confirm.onclick()
    assert.match(state.alert.textContent,/未核实提取回执/)
    assert.equal(state.confirm.disabled,true)
  }
  assert.ok(calls.every(Array.isArray))
})

// 返回后端原始票据。监控页按 tickets.js 调用约定传入已经转换过的条目。
const hash=n=>String(n).repeat(64)
const normalize=(kind,raw)=>kind==='contact'?contactItem(raw):mechanicsItem(kind,raw)
function meshTicket(kind){
  const {revision,condition,frequencies_hz,...job}=deckTicket()
  const common={mesh_id:hash(1),candidate_sha256:hash(2)}
  const source={...common,model_id:kind+'-'+hash(3),input_sha256:job.input_sha256}
  const geometry={mesh_sha256:hash(4),topology_sha256:hash(5),nodes:50,elements:60,constrained_dofs:24}
  const material={confirmed:true,young_mpa:210000,poisson:0.3}
  const faces={master_face:2,slave_face:3,master_body:1,slave_body:2}
  const outputs_sha256=Object.fromEntries(['ccx.log','mod.dat','mod.frd','mod.sta','mod.cvg'].map((k,i)=>[k,hash(i)]))
  const raw={...job,...source,outputs_sha256}
  if(kind==='contact')return {...raw,...geometry,...material,...faces,force_n:100,
    guide:'xmin-ymin',guide_x_faces:[5,7],guide_y_faces:[6,8],gap_mm:0,area_mm2:1,normal_dot:-1,
    support_face:1,load_face:4,penalty_n_mm3:21000}
  const settings={...common,...material,mu:0.3,loads:[{kind:'force',faces:[8],force_n:[0,0,-100]}],
    connectors:[{id:'bolt-1',name:'紧固件',enabled:true}]}
  const model={...source,...geometry,settings,element_type:'C3D4',bodies:[1,2],pairs:[faces],active:[{id:'bolt-1'}]}
  return {...raw,kind,version:1,model,results:null}
}

function meshOutput(job){
  const base={max_displacement_mm:0.25,balance_error:0}
  if(!job.kind)return {...base,reaction_z_n:100,contact_force_n:100,shear_force_n:0,contact_area_mm2:1,
    max_overclosure_mm:0.0001,contact_points:3,iterations:4}
  const pairs=[{master_face:2,slave_face:3,force_n:[0,0,100],contact_force_n:100,shear_force_n:0,state:'stick',
    contact_points:3,contact_area_mm2:1,closed:true,separated:false}]
  const connectors=[{id:'bolt-1',axial_force_n:100,shear_force_n:0,axial_displacement_mm:0.1,rotation_rad:0,torque_nmm:0}]
  const stage={...base,applied_n:[0,0,-100],reaction_n:[0,0,100],pairs,connectors}
  switch(job.kind){
    case 'assembly':return {results:{...base,reaction_n:100,pairs}}
    case 'friction':return {results:{...base,contact_force_n:100,shear_force_n:0,reaction_x_n:0,reaction_z_n:100,state:'stick',history:[]}}
    case 'spatial':return {results:stage}
    case 'multifriction':return {results:{...base,reaction_x_n:0,reaction_z_n:100,increments:2,pairs,history:[{pairs},{pairs}]}}
    case 'joint':return {results:{...base,reaction_n:[0,0,100],connectors}}
    case 'gap':return {results:{...stage,history:[{...stage,increment:1,time:1,vector:[0,0,0.1]}]}}
    case 'clamp':return {results:{...stage,preload:stage}}
    case 'statics':return {results:{...base,applied_n:stage.applied_n,reaction_n:stage.reaction_n,max_displacement_node:1,
      max_mises_node:2,max_mises_mpa:7,strain_energy_j:1,frd_sha256:job.outputs_sha256['mod.frd']}}
    default:throw Error('未知力学类型')
  }
}

for(const kind of ['contact',...kinds])test(kind+' 原始网格票据仅按八项身份重读，失败后新号不换模型或运行',async t=>{
  const {view,mount,state,calls}=fixture(t)
  const first=meshTicket(kind),second=attempt(first,'incomplete'),final=attempt(second)
  assert.equal(mount(normalize(kind,first)).button,undefined)
  Object.assign(view.session,{hasMeshExtraction:true,hasModelExtraction:false})
  for(const [job,reply] of [[first,second],[second,final]]){
    const current=normalize(kind,job)
    mount(current,()=>reply).button.onclick()
    for(const key of ['model_id','mesh_id','candidate_sha256','run_id'])assert.ok(state.html.includes(job[key]))
    await Promise.all([state.confirm.onclick(),state.confirm.onclick()])
    const {ticket_id,request_id,run_id,input_sha256,model_id,mesh_id,candidate_sha256,extraction_id}=job
    assert.deepEqual(calls.splice(0),[['/'+kind+'/jobs/'+job.job_id+'/extract',
      {ticket_id,request_id,run_id,input_sha256,model_id,mesh_id,candidate_sha256,extraction_id}],'refresh',job.job_id])
  }
  const loaded=mount(normalize(kind,final))
  assert.match(loaded.history,/提取记录 · 3 次/)
  assert.equal(loaded.button,undefined)
  const other=structuredClone(final)
  if(kind==='contact')other.max_displacement_mm=1
  else other.results.max_displacement_mm=1
  assert.match(mount(normalize(kind,other)).textContent,/无法核实/)
})

for(const kind of ['contact','statics'])test(kind+' 拒绝错误的网格、工况、运行、文件或不完整结果',async t=>{
  const {view,mount,state,calls}=fixture(t)
  view.session.hasMeshExtraction=true
  const first=meshTicket(kind)
  const job=normalize(kind,first)
  const fixed=kind==='contact'?job:job.model
  for(const key of ['mesh_sha256','topology_sha256']){
    const wrong=structuredClone(job)
    delete (kind==='contact'?wrong:wrong.model)[key]
    assert.equal(mount(wrong).button,undefined)
  }
  const missing=structuredClone(job)
  delete missing.outputs_sha256['mod.cvg']
  assert.equal(mount(missing).button,undefined)
  const changes=[
    x=>x.job_id='job-'+hash(9).slice(0,32),x=>x.run_id='run-'+hash(9).slice(0,32),
    x=>x.mesh_id=hash(6),x=>x.candidate_sha256=hash(7),x=>x.input_sha256=hash(8),x=>x.model_id=kind+'-'+hash(9),
    x=>x.outputs_sha256['mod.frd']=hash(9),x=>x.outputs_sha256['mod.sta']=hash(9),
    x=>x.analysis='frequency',x=>x.extractions.at(-1).previous_extraction_id=null,
    ...(kind==='contact'?[
      x=>x.support_face++,x=>x.force_n++,x=>x.slave_face++,x=>x.guide_x_faces.reverse(),
      x=>x.topology_sha256=hash(7),x=>x.confirmed=false,x=>x.contact_force_n=0,x=>x.iterations=null,
    ]:[
      x=>x.model.settings.loads[0].force_n[2]++,x=>x.model.mesh_sha256=hash(7),x=>x.model.topology_sha256=hash(7),
      x=>x.model.settings.confirmed=false,x=>x.model.settings.mesh_id=hash(7),x=>x.kind='joint',
      x=>x.results.frd_sha256=hash(7),x=>x.results.balance_error=0.1,x=>x.results=null,
    ]),
  ]
  for(const change of changes){
    mount(job,()=>{const reply=attempt(first);change(reply);return reply}).button.onclick()
    await state.confirm.onclick()
    assert.match(state.alert.textContent,/未核实提取回执/,String(change))
  }
  assert.ok(calls.every(Array.isArray))
  assert.equal(fixed.mesh_sha256,hash(4))
})

const claimed=job=>({...job,can_reextract:false,pending_extraction:{
  extraction_id:'extract-'+'2'.repeat(32),started_at:'2026-12-18T12:00:00.123456+00:00',
}})
function interrupted(job){
  const next=attempt(job,'incomplete')
  Object.assign(next.extractions.at(-1),job.pending_extraction,{interrupted:true,finished_at:'2026-12-18T12:00:01Z',message:'补记未完成。'})
  delete next.pending_extraction
  return next
}

for(const kind of ['inp','deck','contact','statics'])test(kind+' 核实中断只补记待核实号，下一次重新提取必须另行确认',async t=>{
  const {mount,state,calls,view}=fixture(t)
  Object.assign(view.session,{hasMeshExtraction:true,deck:digest,hasDeckExtraction:true})
  const inp=kind==='inp',deck=kind==='deck'
  const entry=raw=>inp||deck?raw:normalize(kind,raw)
  const job=claimed(inp?original():deck?deckTicket():meshTicket(kind))
  const {ticket_id,request_id,run_id,input_sha256,model_id,normalized_sha256,mesh_id,candidate_sha256}=job
  const identity={ticket_id,request_id,run_id,input_sha256,...(inp?{model_id,normalized_sha256}:deck?{}:{model_id,mesh_id,candidate_sha256})}
  const path=(inp?'/model-jobs/':deck?'/jobs/':'/'+kind+'/jobs/')+job.job_id+'/extract'
  const next=interrupted(job)
  const screen=mount(entry(job),()=>next)
  assert.equal(screen.button.textContent,'核实中断')
  assert.match(screen.history,/可能仍在提取/)
  assert.doesNotMatch(screen.history,/已核实/)
  screen.button.onclick()
  assert.match(state.html,/不会重新提取、启动求解或自动采信/)
  for(const val of [job.extraction_id,job.pending_extraction.extraction_id,job.pending_extraction.started_at])assert.ok(state.html.includes(val))
  assert.deepEqual(calls,[])
  await Promise.all([state.confirm.onclick(),state.confirm.onclick()])
  assert.deepEqual(calls.splice(0),[[path,{...identity,extraction_id:job.extraction_id,
    interrupted_extraction_id:job.pending_extraction.extraction_id}],'refresh',job.job_id])
  const retry=mount(entry(next),()=>attempt(next))
  assert.match(retry.history,/第 2 次 · 提取中断，未完成/)
  assert.match(retry.history,/未自动重新提取/)
  assert.equal(retry.button.textContent,'重新提取')
  retry.button.onclick()
  assert.deepEqual(calls,[])
  await state.confirm.onclick()
  assert.deepEqual(calls,[[path,{...identity,extraction_id:job.pending_extraction.extraction_id}],'refresh',job.job_id])
  const done=mount(entry(attempt(next)))
  assert.match(done.history,/提取记录 · 3 次/)
  assert.doesNotMatch(done.history,/已核实上次提取中断/)
  assert.equal(done.button,undefined)
})

test('领取信息缺失、重复、被替换或冲突时不允许补记中断',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=claimed(original())
  for(const patch of [
    {pending_extraction:null},{pending_extraction:{}},{can_reextract:true},{status:'completed'},
    {outputs_sha256:{}},{max_displacement:0.2},{reaction_force:[1,2,3]},
    {pending_extraction:{...job.pending_extraction,extraction_id:job.extraction_id}},
    {pending_extraction:{...job.pending_extraction,started_at:'2026'}},
    {extractions:[{...job.extractions[0],interrupted:true}]},
  ])assert.equal(mount({...job,...patch}).button,undefined)
  mount(job).button.onclick()
  assert.match(mount(original()).textContent,/无法核实/)
  for(const patch of [{started_at:now},{extraction_id:'extract-'+'3'.repeat(32)}])
    assert.match(mount({...job,pending_extraction:{...job.pending_extraction,...patch}}).textContent,/无法核实/)
  job.pending_extraction.started_at=now
  await state.confirm.onclick()
  assert.match(state.alert.textContent,/变化/)
  assert.deepEqual(calls,[])
})

test('忙、未核实、回执多记或改写领取信息时不声称已中断，也不自动重试',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=claimed(original())
  for(const change of [
    ()=>{throw Error('仍在提取')},()=>{throw Error('无法读取原件')},
    x=>x.extractions.at(-1).interrupted=false,x=>x.extractions.at(-1).interrupted='true',
    x=>x.extractions.at(-1).started_at=now,x=>x.extractions.at(-1).previous_extraction_id=null,
    x=>x.extractions.at(-1).extraction_id=x.extraction_id='extract-'+'3'.repeat(32),
    x=>x.extractions.at(-1).status=x.status='completed',
    x=>x.extractions[0].message='修改历史',x=>x.can_reextract=false,
    x=>x.run_id='run-'+'4'.repeat(32),x=>x.max_displacement=0.1,x=>x.pending_extraction=job.pending_extraction,
    x=>Object.assign(x,attempt(x,'incomplete')),
  ]){
    mount(job,()=>{const reply=interrupted(job);change(reply);return reply}).button.onclick()
    await state.confirm.onclick()
    await state.confirm.onclick()
    assert.match(state.alert.textContent,/无法确认提取是否中断/,String(change))
    assert.equal(state.confirm.disabled,true)
    assert.equal(calls.splice(0).length,1)
  }
  // 另一个进程实际已提取成功。只可在重新读取相同领取号后显示成功结果。
  const completed=attempt(original())
  completed.extractions[1].started_at=job.pending_extraction.started_at
  completed.extractions[1].finished_at='2026-12-18T12:00:01Z'
  mount(job,()=>completed).button.onclick()
  await state.confirm.onclick()
  assert.match(state.alert.textContent,/无法确认提取是否中断/)
  const read=mount(completed)
  assert.match(read.history,/提取完成/)
  assert.doesNotMatch(read.history,/提取中断/)
  assert.equal(read.button,undefined)
})

test('重新提取回执返回并发核实的中断记录时只刷新，不自动续跑',async t=>{
  const {mount,state,calls}=fixture(t)
  const job=original(),record=interrupted(claimed(job))
  mount(job,()=>record).button.onclick()
  await state.confirm.onclick()
  assert.match(mount(record).history,/已核实上次提取中断/)
  assert.equal(calls[0][1].interrupted_extraction_id,undefined)
  assert.deepEqual(calls.slice(1),['refresh',job.job_id])
})
