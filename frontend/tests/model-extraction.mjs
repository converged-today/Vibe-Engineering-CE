// AC-043。只调用合成提取接口，不读取文件或启动求解器。
import {test} from 'node:test'
import assert from 'node:assert/strict'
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
function attempt(job,status='completed'){
  const extraction_id='extract-'+String(job.extractions.length+1).repeat(32)
  const row={extraction_id,status,started_at:now,finished_at:now,previous_extraction_id:job.extraction_id,
    message:status==='incomplete'?'提取失败':'提取成功'}
  const result={...structuredClone(job),status,extraction_id,extractions:[...structuredClone(job.extractions),row],can_reextract:status==='incomplete'}
  if(status==='completed'){
    if(job.analysis==='static')Object.assign(result,{max_displacement:0.1,reaction_force:[1,0,0]})
    else result.frequencies_hz=[82.1,93]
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
    const actions={prepend:b=>{target.button=b},insertAdjacentHTML:(_,html)=>{target.history=html}}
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
