// 第 05、09 章，AC-037。网络与定时器全部替换为内存桩。
import assert from 'node:assert/strict'
import {test} from 'node:test'
import {setImmediate} from 'node:timers/promises'
import {connectTickets} from '../src/v1/tickets.js'

const digest='a'.repeat(64)
const summary={
  job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'a',
  model_id:'statics-'+digest,mesh_id:digest,candidate_sha256:digest,input_sha256:digest,
  submitted_at:'2026-01-01T00:00:00Z',run_id:'run-'+'3'.repeat(32),status:'completed',
}
const ticket={...summary,kind:'statics',
  model:{...summary,settings:{confirmed:true,loads:[]},bodies:[1],nodes:10},
  outputs_sha256:{'mod.frd':digest},results:{max_displacement_mm:5,balance_error:0,
    reaction_n:[1,0,0],applied_n:[-1,0,0],frd_sha256:digest,max_displacement_node:2,
    max_mises_node:3,max_mises_mpa:8,strain_energy_j:1}}
const contact={...summary,model_id:'contact-'+digest,job_id:'job-'+'4'.repeat(32),
  master_face:1,slave_face:2,reaction_z_n:77,contact_force_n:77,force_n:77,balance_error:0,max_displacement_mm:1}
const deck={...summary,model_id:undefined,job_id:'job-'+'6'.repeat(32),frequencies_hz:[1,2,3,4,5,6]}
const inp={...summary,model_id:'model-'+'a'.repeat(32),job_id:'job-'+'7'.repeat(32),normalized_sha256:digest,
  analysis:'static',name:'外部模型',max_displacement:22,reaction_force:[1,0,0]}
const detail='/statics/jobs/'+summary.job_id

async function setup(t,hasJobSummaries=true) {
  const calls=[],posts=[]
  const responses={
    '/job-summaries':{jobs:[deck]},
    '/jobs':{jobs:[deck]},
    ['/jobs/'+deck.job_id]:deck,
    '/model-job-summaries':{jobs:[inp]},
    '/model-jobs':{jobs:[inp]},
    ['/model-jobs/'+inp.job_id]:inp,
    '/contact/job-summaries':{jobs:[contact]},
    '/contact/jobs':{jobs:[contact]},
    ['/contact/jobs/'+contact.job_id]:contact,
    '/statics/job-summaries':{jobs:[summary,{...summary,mesh_id:'b'.repeat(64),job_id:'job-'+'5'.repeat(32)}]},
    '/statics/jobs':{jobs:[ticket]},
    [detail]:ticket,
  }
  globalThis.window={addEventListener(){}}
  globalThis.document={getElementById:()=>null}
  t.after(()=>{delete globalThis.window;delete globalThis.document})
  t.mock.method(globalThis,'setTimeout',()=>0)
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    const path=url.slice('/api/personal'.length)
    calls.push([path,options.method||'GET'])
    if(options.method==='POST')posts.push({path,workspace:options.headers['X-VE-Workspace'],body:JSON.parse(options.body)})
    return Response.json(responses[path]||{jobs:[]},{headers:{'X-VE-Workspace':'test'}})
  })
  const target={isConnected:true,dataset:{id:contact.job_id},querySelector:()=>null}
  const view={session:{workspace:'test',hasModels:true,hasContact:true,hasMechanicsV3:true,hasJobSummaries,
    deck:digest,hasModelSummaries:hasJobSummaries,hasDeckSummaries:hasJobSummaries},
    actions:{},jobRender(){},esc:String,button:action=>action,
    modal:(_,html,render)=>render({querySelector:()=>target})}
  const tickets=connectTickets(view)
  await setImmediate()
  return {tickets,view,target,responses,calls,posts}
}

test('周期刷新只读取摘要，完成标记不能代替核验，打开输出再取原票据',async t=>{
  const {tickets,view,target,responses,calls}=await setup(t)
  await tickets.refresh()
  assert.equal(calls.filter(([path])=>path==='/contact/job-summaries').length,2)
  assert.ok(calls.every(([path,method])=>method==='GET' && path.endsWith('job-summaries')))
  assert.match(tickets.rows(),/已执行 · 输出待核验/)
  assert.doesNotMatch(tickets.rows(),/data-contact-output/)
  const path='/contact/jobs/'+contact.job_id
  responses[path]={...contact,run_id:'run-'+'9'.repeat(32)}
  await view.actions.ccxResult(contact.job_id)
  await setImmediate()
  assert.deepEqual(calls.at(-1),[path,'GET'])
  assert.match(target.textContent,/票据与请求不匹配/)
  assert.equal(target.innerHTML,undefined)
  responses[path]=contact
  await view.actions.ccxResult(contact.job_id)
  await setImmediate()
  assert.match(target.innerHTML,/data-contact-output="contact_force_n"/)
})

test('R05 与自带 INP 仅在查阅时读取完整票据，核对求解输入和运行身份',async t=>{
  const {tickets,view,target,responses,calls}=await setup(t)
  assert.ok(calls.some(([path])=>path==='/job-summaries'))
  assert.ok(calls.some(([path])=>path==='/model-job-summaries'))
  calls.length=0
  assert.deepEqual(await tickets.modelJobs(inp.model_id,()=>false),[])
  assert.deepEqual(await tickets.modelJobs('model-'+'0'.repeat(32)),[])
  const path='/model-jobs/'+inp.job_id
  responses[path]={...inp,normalized_sha256:'b'.repeat(64)}
  await assert.rejects(tickets.modelJobs(inp.model_id),/票据与请求不匹配/)
  assert.deepEqual(calls,[[path,'GET']])
  responses[path]={...inp,status:'incomplete',max_displacement:null,reaction_force:[]}
  const [job]=await tickets.modelJobs(inp.model_id)
  assert.equal(job.status,'incomplete')
  assert.equal(job.max_displacement,null)
  target.dataset.id=deck.job_id
  const route='/jobs/'+deck.job_id
  responses[route]={...deck,run_id:'run-'+'8'.repeat(32)}
  view.actions.ccxResult(deck.job_id)
  await setImmediate()
  assert.deepEqual(calls.at(-1),[route,'GET'])
  assert.match(target.textContent,/票据与请求不匹配/)
  assert.equal(target.innerHTML,undefined)
  responses[route]=deck
  view.actions.ccxResult(deck.job_id)
  await setImmediate()
  assert.match(target.innerHTML,/data-mode="6"/)
})

test('已存静力结果只核对指定网格，原始输出缺失或身份变化时拒显',async t=>{
  const {tickets,responses,calls}=await setup(t)
  calls.length=0
  const [job]=await tickets.staticJobs(digest)
  assert.equal(job.results.max_mises_mpa,8)
  assert.deepEqual(calls,[['/statics/job-summaries','GET'],[detail,'GET']])
  responses[detail]={...ticket,status:'incomplete',results:null}
  assert.deepEqual(await tickets.staticJobs(digest),[])
  responses[detail]={...ticket,ticket_id:'ticket-'+'9'.repeat(32)}
  await assert.rejects(tickets.staticJobs(digest),/票据与请求不匹配/)
  calls.length=0
  assert.deepEqual(await tickets.staticJobs(digest,()=>false),[])
  assert.deepEqual(calls,[['/statics/job-summaries','GET']])
})

test('主动重算先取原冻结条件，仅打开确认框，票据错配时阻断',async t=>{
  const {view,responses,calls}=await setup(t)
  view.s={nodes:[]}
  let confirmation='',failure=''
  view.modal=(_,html)=>{confirmation=html}
  view.toast=message=>{failure=message}
  const path='/contact/jobs/'+contact.job_id
  responses[path]={...contact,request_id:'other'}
  await view.actions.modelRerun(contact.job_id)
  assert.match(failure,/票据与请求不匹配/)
  assert.equal(confirmation,'')
  responses[path]={...contact,guide_x_faces:[1],guide_y_faces:[2],force_n:33}
  await view.actions.modelRerun(contact.job_id)
  assert.match(confirmation,/33 N/)
  assert.ok(calls.every(([,method])=>method==='GET'))
})

test('旧服务继续使用全量校验的列表',async t=>{
  const {tickets,calls}=await setup(t,false)
  const [job]=await tickets.staticJobs(digest)
  assert.equal(job.results.max_mises_mpa,8)
  assert.equal((await tickets.modelJobs(inp.model_id))[0].max_displacement,22)
  assert.ok(calls.some(([path])=>path==='/jobs'))
  assert.ok(calls.some(([path])=>path==='/model-jobs'))
  assert.ok(calls.every(([path])=>!path.endsWith('job-summaries')))
  assert.doesNotMatch(tickets.rows(),/输出待核验/)
})

test('四类队列仅允许撤销排队项，双击使用原票据且不发求解请求',async t=>{
  const {tickets,view,responses,posts}=await setup(t)
  view.session.hasJobCancel=true
  let body,button
  const notices=[]
  view.toast=msg=>notices.push(msg)
  view.close=()=>{body.isConnected=false}
  view.modal=(_,html,setup)=>{
    assert.match(html,/确认撤销/)
    button={}
    body={isConnected:true,querySelector:()=>button}
    setup(body)
  }
  for (const [prefix,summaryPath,original,full] of [
    ['/jobs/','/job-summaries',deck,deck],
    ['/model-jobs/','/model-job-summaries',inp,inp],
    ['/contact/jobs/','/contact/job-summaries',contact,contact],
    ['/statics/jobs/','/statics/job-summaries',summary,ticket],
  ]){
    const queued={...original,status:'queued',run_id:null}
    responses[summaryPath]={jobs:[queued]}
    await tickets.refresh()
    const path=prefix+queued.job_id+'/cancel'
    assert.ok(tickets.rows().includes('ccxCancel:'+queued.job_id))
    responses[path]={...full,status:'canceled',run_id:null}
    view.actions.ccxCancel(queued.job_id)
    const count=posts.length
    assert.ok(body.isConnected)
    responses[summaryPath]={jobs:[responses[path]]}
    await Promise.all([button.onclick(),button.onclick()])
    await setImmediate()
    assert.equal(posts.length,count+1)
    const {ticket_id,request_id,input_sha256}=queued
    assert.deepEqual(posts.at(-1),{path,workspace:'test',body:{ticket_id,request_id,input_sha256}})
    assert.match(notices.at(-1),/已撤销/)
    assert.equal(body.isConnected,false)
    assert.ok(!tickets.rows().includes('ccxCancel:'+queued.job_id))
  }
  assert.equal(posts.length,4)
})

test('已领取、旧服务、窗口关闭或回执不匹配时不可声称撤销成功',async t=>{
  const {tickets,view,responses,posts}=await setup(t)
  const queued={...inp,status:'queued',run_id:null}
  const path='/model-jobs/'+queued.job_id+'/cancel'
  const setStatus=async status=>{
    responses['/model-job-summaries']={jobs:[{...queued,status}]}
    await tickets.refresh()
  }
  await setStatus('queued')
  assert.doesNotMatch(tickets.rows(),/ccxCancel/)
  view.session.hasJobCancel=true
  const alert={},button={},body={isConnected:true,querySelector:s=>s.includes('alert')?alert:button}
  view.modal=(_,html,open)=>{button.disabled=false;open(body)}
  view.actions.ccxCancel(queued.job_id)
  await setStatus('running')
  await button.onclick()
  assert.match(alert.textContent,/状态已变化/)
  assert.equal(posts.length,0)
  await setStatus('queued')
  view.actions.ccxCancel(queued.job_id)
  body.isConnected=false
  await button.onclick()
  assert.equal(posts.length,0)
  body.isConnected=true
  view.actions.ccxCancel(queued.job_id)
  responses[path]={...queued,status:'canceled',request_id:'other'}
  await button.onclick()
  assert.match(alert.textContent,/票据与请求不匹配/)
  assert.equal(posts.length,1)
})
