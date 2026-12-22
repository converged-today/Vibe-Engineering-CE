// 第 05、09 章 AC-039/040。只向模拟接口请求停止，测试不操作真实进程。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {canStop,mountJobStop,stopped,stopRequested,verifyStop} from '../src/v1/job-stop.js'
import {logIdentity} from '../src/v1/job-log.js'
import {externalSubmission} from '../src/v1/external-analysis.js'

const token=(key,n=1)=>key+'-'+String(n).repeat(32)
const hash=n=>String(n).repeat(64)
const start='2026-12-18T12:00:00Z',requested='2026-12-18T12:00:08.123456+00:00',end='2026-12-18T12:00:10Z'
const deck={
  job_id:token('job'),ticket_id:token('ticket'),run_id:token('run'),request_id:'stop.1',input_sha256:hash(1),
  pid:200,started_at:start,submitted_at:start,solver_sha256:hash(2),can_stop:true,status:'running',
  previous_job_id:token('job',2),revision:'R05',condition:'eight',
}
const {revision,condition,...run}=deck
const inp={...run,model_id:token('model'),analysis:'static',normalized_sha256:hash(3),name:'支架.inp'}
const contact={...run,analysis:'contact',model_id:'contact-'+hash(4),mesh_id:hash(5),candidate_sha256:hash(6),
  name:'双体压紧',support_face:5,load_face:6}
const statics={...contact,model_id:'statics-'+hash(4),analysis:'statics',kind:'statics',name:'静力分析',
  model:{settings:{confirmed:true,loads:[{faces:[1],force_n:[1,0,0]}]}}}
const accepted=({can_stop,...job})=>({...job,stop_requested_at:requested})
const ended=(job,status='canceled')=>({...accepted(job),status,finished_at:end,exit_code:-15,log_sha256:hash(8)})

function fixture(t) {
  const state={current:true,sys:'sys-1',tab:{k:'flow'}},calls=[]
  const view={
    s:{mode:'只读',nodes:[],jobs:[],runs:[]},active:()=>state.tab,sys:()=>state.sys,esc:String,
    session:{hasJobStop:true,workspace:'test',deck:deck.input_sha256,projectId:'project-1',flush:async()=>true},
    modal(title,html,setup){
      const confirm={},back={},alert={}
      const body={isConnected:true,querySelector:k=>({'[data-stop-confirm]':confirm,'[data-stop-back]':back,'[role=alert]':alert})[k]}
      Object.assign(state,{title,html,body,confirm,back,alert})
      setup(body)
    },
  }
  globalThis.document={createElement:()=>({dataset:{},isConnected:true})}
  t.after(()=>{delete globalThis.document})
  const mount=(job,{read=()=>structuredClone(job),post=()=>accepted(job)}={})=>{
    const target={dataset:{id:job.job_id},querySelector:()=>({prepend:b=>{target.button=b}})}
    const path=(job===deck?'/jobs/':job.analysis==='static'?'/model-jobs/':'/'+job.analysis+'/jobs/')+job.job_id
    mountJobStop({view,target,job,path,current:()=>state.current,
      readTicket:async prior=>{calls.push('detail');assert.deepEqual(prior,job);return read()},
      verifyTicket:(_,raw)=>raw,request:async(...args)=>{calls.push(args);return post()},
      refresh:async()=>calls.push('refresh'),monitor:id=>calls.push(id)})
    return target.button
  }
  return {view,state,calls,mount}
}

test('停止仅允许当前服务明确可控的独立运行，摘要、报告计划、未领取和未知身份均无入口',t=>{
  const {mount,view,calls}=fixture(t)
  for(const patch of [
    {status:'queued'},{status:'canceled'},{status:'unknown'},{status:'completed'},{status:'failed'},
    {can_stop:undefined},{can_stop:1},{summary:true},{run_id:null},{ticket_id:''},{request_id:'bad request'},
    {pid:0},{started_at:'bad'},{input_sha256:'x'},{solver_sha256:null},{stop_requested_at:requested},
    {finished_at:end},{exit_code:0},{report_plan_sha256:hash(7)},{report_targets:['maximum']},{canceled_targets:['force']},
  ])assert.equal(mount({...inp,...patch}),undefined,JSON.stringify(patch))
  assert.equal(mount({...deck,condition:'four'}),undefined)
  assert.equal(mount({...deck,input_sha256:hash(8)}),undefined)
  view.session.hasJobStop=false
  assert.equal(mount(inp),undefined)
  assert.deepEqual(calls,[])
})

for(const [job,prefix] of [[deck,'/jobs/'],[inp,'/model-jobs/'],[contact,'/contact/jobs/'],[statics,'/statics/jobs/']])
test(prefix+' 二次核对原运行，双击只发送四个身份字段，已登记不等于已停止',async t=>{
  const {mount,view,state,calls}=fixture(t)
  const copy=structuredClone(job)
  const {job_id,ticket_id,request_id,run_id,input_sha256}=job
  const button=mount(job)
  button.onclick()
  assert.match(state.html,/工况.*阶段.*已运行.*其他作业继续/s)
  for(const field of [job_id,ticket_id,request_id,run_id,input_sha256])assert.ok(state.html.includes(field))
  state.back.onclick()
  assert.deepEqual(calls.splice(0),[job_id])
  button.onclick()
  await Promise.all([state.confirm.onclick(),state.confirm.onclick()])
  assert.deepEqual(calls,['detail',[prefix+job_id+'/stop',{ticket_id,request_id,input_sha256,run_id}],'refresh',job_id])
  assert.ok(stopRequested(accepted(job)))
  assert.ok(!stopped(accepted(job)))
  assert.equal(mount(accepted(job)),undefined)
  assert.equal(mount(job),undefined)
  assert.deepEqual(job,copy)
  assert.deepEqual(view.s.jobs,[])
  assert.deepEqual(view.s.runs,[])
})

test('恢复副本、历史和只读证据无停止入口，确认期间切换工作区、系统或授权也不发出请求',async t=>{
  const {mount,view,state,calls}=fixture(t)
  for(const tab of [{k:'archive'},{k:'caeHistory'},{k:'cadHistory'},{k:'staticResult'},{k:'evidence'},{vtLook:{}}]){
    state.tab=tab
    assert.equal(mount(inp),undefined)
  }
  state.tab={k:'flow'}
  view.db=()=>({systems:[[state.sys,,,,,,'restored']]})
  assert.equal(mount(inp),undefined)
  delete view.db
  for(const [item,key,value] of [
    [view.session,'hasJobStop',false],[view.session,'deck',hash(8)],[view.session,'workspace','other'],
    [view.session,'projectId','other'],[view,'session',{...view.session}],[state,'current',false],
    [state,'sys','other'],[state,'tab',{k:'archive'}],[view,'s',structuredClone(view.s)],
  ]){
    const prior=item[key]
    mount(deck).onclick()
    item[key]=value
    await state.confirm.onclick()
    item[key]=prior
    assert.match(state.alert.textContent,/未核实停止请求/)
  }
  assert.deepEqual(calls,[])
})

test('确认后复查丢失控制权或身份变化、读取时关闭均不投递',async t=>{
  const {mount,state,calls}=fixture(t)
  for(const patch of [{can_stop:false},{pid:12},{status:'failed'},{report_plan_sha256:hash(4)},
    {run_id:token('run',9)},{mesh_id:hash(9)},{model:{settings:{}}},{started_at:end}]){
    mount(statics,{read:()=>({...statics,...patch})}).onclick()
    await state.confirm.onclick()
    assert.match(state.alert.textContent,/不可停止/)
  }
  mount(statics,{read:()=>{state.body.isConnected=false;return statics}}).onclick()
  await state.confirm.onclick()
  assert.ok(calls.every(v=>v==='detail'))
})

test('停机回执错误或已退出时不自动重试，返回监控只重新读取',async t=>{
  const {mount,state,calls}=fixture(t)
  for(const patch of [{run_id:token('run',8)},{input_sha256:hash(7)},{ticket_id:token('ticket',8)},
    {request_id:'other'},{pid:321},{started_at:end},{solver_sha256:hash(3)},{previous_job_id:null},
    {support_face:7},{mesh_id:hash(8)},{can_stop:true},{stop_requested_at:'bad'},{stop_requested_at:null},
    {finished_at:end},{status:'queued'},{status:'canceled'},null]){
    mount(contact,{post:()=>{if(!patch)throw Error('已退出');return {...accepted(contact),...patch}}}).onclick()
    await state.confirm.onclick()
    await state.confirm.onclick()
    assert.match(state.alert.textContent,/未核实停止请求/)
    assert.equal(state.confirm.disabled,true)
    state.back.onclick()
    assert.deepEqual(calls.map(v=>Array.isArray(v)?'post':v),['detail','post',contact.job_id])
    calls.length=0
  }
})

test('实际停止和排队撤销分开，保留归档日志，正常完成或失败不归类为已停止',()=>{
  for(const status of ['completed','failed','incomplete','canceled']){
    const job=ended(inp,status)
    verifyStop(inp,job)
    assert.equal(stopped(job),status==='canceled')
    assert.equal(logIdentity(job).log_sha256,job.log_sha256)
    assert.equal(canStop(job),false)
  }
  for(const patch of [{run_id:null},{stop_requested_at:null},{stop_requested_at:'not a timestamp'}]){
    const job={...ended(inp),...patch}
    assert.equal(stopped(job),false)
    assert.equal(logIdentity(job),null)
  }
})

test('已投递后关闭窗口，迟到回执只刷新原列表且不抢回监控',async t=>{
  const {mount,state,calls}=fixture(t)
  mount(deck,{post:()=>{state.body.isConnected=false;return accepted(deck)}}).onclick()
  await state.confirm.onclick()
  assert.equal(calls.at(-1),'refresh')
  assert.equal(mount(deck),undefined)
})

test('自建分析只匹配原系统、原请求与冻结工况，拒绝相同模型的外来运行',async t=>{
  const {mount,state,calls,view}=fixture(t)
  const part={id:'part',name:'试件',type:'part',rev:'V1'}
  const binding={model:inp,source_sha256:hash(7),unit:'mm',analysis:'static'}
  const node={id:'analysis',name:'强度',type:'analysis',kind:'静力分析',input:part.id,parent:part.id,
    rev:'V1',solver:'CalculiX',externalBinding:binding,externalMesh:{source:{blob_sha256:hash(7)},unit:'mm',name:'件.inp'}}
  state.tab={k:'cae',id:node.id}
  view.s.nodes=[part,node]
  view.node=id=>view.s.nodes.find(n=>n.id===id)
  view.flowCases=()=>[{name:'压紧',id:'press'}]
  const submission=await externalSubmission(view,node,binding,()=>{})
  const job={...inp,request_id:submission.requestId}
  assert.equal(mount(job),undefined)
  await submission.prepare()
  await submission.receipt(job)
  assert.equal(mount({...job,run_id:token('run',8)}),undefined)
  state.sys='other'
  assert.equal(mount(job),undefined)
  state.sys='sys-1'
  mount(job).onclick()
  assert.match(state.html,/工况 press/)
  node.externalSubmissions[0].scope.case_id='changed'
  await state.confirm.onclick()
  assert.deepEqual(calls,[])
  node.externalSubmissions[0].scope.case_id='press'
  mount(job).onclick()
  await state.confirm.onclick()
  assert.equal(calls.at(-1),job.job_id)
})

const timeoutJob={...accepted(inp),stop_state:'timeout',force_token:token('force',3)}
const {force_token,...waiting}=timeoutJob
const forced={...waiting,stop_state:'requested',force_requested_at:'2026-12-18T12:00:20Z'}


test('普通停止授权与超时后的强制终止分开，同一次超时只发送一次确认',async t=>{
  const {mount,calls,state}=fixture(t)
  for(const patch of [{stop_state:'waiting'},{stop_state:'unsupported'},{force_token:'x'},{summary:true},
    {run_id:token('run',7),force_requested_at:end},{stop_requested_at:null},{report_targets:['a']},{status:'unknown'},{can_stop:true}])
    assert.equal(mount({...timeoutJob,...patch}),undefined)
  const stop=mount(timeoutJob,{post:()=>forced})
  assert.equal(stop.textContent,'强制终止')
  stop.onclick()
  assert.match(state.html,/无法撤销.*普通停止请求时间.*继续等待.*确认强制终止/s)
  state.back.onclick()
  assert.deepEqual(calls.splice(0),[inp.job_id])
  stop.onclick()
  await Promise.all([state.confirm.onclick(),state.confirm.onclick()])
  const {ticket_id,request_id,input_sha256,run_id,stop_requested_at}=timeoutJob
  assert.deepEqual(calls,['detail',['/model-jobs/'+inp.job_id+'/force-stop',
    {ticket_id,request_id,input_sha256,run_id,stop_requested_at,force_token,confirmed:true}],'refresh',inp.job_id])
  assert.equal(mount(timeoutJob),undefined)
  assert.equal(mount(forced),undefined)
  assert.ok(!stopped(forced))
})

test('确认期间重新读取同一停止请求，令牌、票据或阶段已变化时不再投递',async t=>{
  const {mount,calls,state}=fixture(t)
  for(const patch of [{stop_state:'waiting'},{stop_state:'unsupported'},{force_token:token('force',9)},
    {stop_requested_at:end},{ticket_id:token('ticket',5)},{status:'failed'},{pid:12}]){
    mount(timeoutJob,{read:()=>({...timeoutJob,...patch})}).onclick()
    await state.confirm.onclick()
    assert.deepEqual(calls.splice(0),['detail'])
    assert.match(state.alert.textContent,/未核实停止请求/)
  }
  for(const patch of [{stop_requested_at:end},{stop_state:'waiting'},{force_token},{force_requested_at:null},
    {ticket_id:token('ticket',3)}])assert.throws(()=>verifyStop(timeoutJob,{...forced,...patch}))
  verifyStop(timeoutJob,{...forced,status:'completed',finished_at:'2026-12-18T12:00:22Z',exit_code:0})
})
