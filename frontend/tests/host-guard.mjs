// 第 05 章 §7、AC-040。模拟窗口事件与本机 API，不启动外部程序。
import assert from 'node:assert/strict'
import {test} from 'node:test'
import {setImmediate} from 'node:timers/promises'
import {connectTickets} from '../src/v1/tickets.js'
import {connectScheduler} from '../src/v1/scheduler.js'

const running={
  job_id:'job-'+'a'.repeat(32),ticket_id:'ticket-'+'b'.repeat(32),run_id:'run-'+'c'.repeat(32),
  input_sha256:'d'.repeat(64),request_id:'local-1',submitted_at:'2026-01-01T00:00:00Z',status:'running',
}
const idle={running:0,queued:0,paused:true,max_running:1,token:'1'.repeat(32)}
function setup(t,options={}) {
  const elements={jlayer:{},vejobstatus:{}},calls=[],toasts=[]
  globalThis.window=new EventTarget()
  globalThis.document={getElementById:k=>elements[k]||null,querySelector:()=>null}
  t.after(()=>{delete globalThis.window;delete globalThis.document})
  t.mock.method(globalThis,'setTimeout',()=>0)
  const api={jobs:[],state:idle,workspace:'here'}
  t.mock.method(globalThis,'fetch',async(path,opts)=>{
    calls.push([path,opts.method||'GET'])
    assert.equal(opts.headers['X-VE-Workspace'],'here')
    const data=path.endsWith('/scheduler')?api.state:path.endsWith('summaries')?{jobs:api.jobs}:api.detail
    if (api.wait)await api.wait
    return Response.json(data,{headers:{'X-VE-Workspace':api.workspace}})
  })
  const target={isConnected:true,dataset:{id:running.job_id},querySelector:()=>null}
  const view=window.VE={
    s:{jobs:[{status:'running',demo:true}],jobsConfig:{max:1}},all:()=>({s:view.s}),
    session:{workspace:'here',deck:running.input_sha256,hasDeckSummaries:true,hasJobCancel:true,hasJobStop:true,...options},
    actions:{},esc:String,button:k=>k,jobRender(){},toast:text=>toasts.push(text),
    modal:(_,html,render)=>render({querySelector:()=>target}),
  }
  const connect=()=>{
    view.scheduler=connectScheduler(view)
    view.tickets=connectTickets(view)
    return setImmediate()
  }
  function protectedClose(){
    // 用可取消事件模拟浏览器的系统确认，Node Event.returnValue 默认只读。
    const e=new Event('beforeunload',{cancelable:true})
    Object.defineProperty(e,'returnValue',{value:false,writable:true})
    window.dispatchEvent(e)
    assert.equal(e.returnValue,e.defaultPrevented)
    return e.defaultPrevented
  }
  return {view,connect,api,calls,protectedClose,target,toasts,footer:elements.vejobstatus}
}

test('演示独立，实算排队、运行到终态按原票据增减关闭保护，返回页面只读核对',async t=>{
  const {view,api,connect,protectedClose,calls,footer}=setup(t)
  await import('../src/v1/jobs.js')
  await connect()
  view.jobRender()
  assert.match(footer.textContent,/演示 1 运行/)
  assert.equal(protectedClose(),false)
  api.jobs=[{...running,status:'queued',run_id:null}]
  await view.tickets.refresh()
  assert.equal(protectedClose(),true)
  assert.match(footer.textContent,/保持本机服务运行/)
  assert.match(view.tickets.rows(),/无系统托盘/)
  api.jobs=[running]
  window.dispatchEvent(Object.assign(new Event('pageshow'),{persisted:true}))
  await setImmediate()
  assert.match(footer.textContent,/实算 1 运行/)
  assert.equal(protectedClose(),true)
  api.jobs=[{...running,status:'completed'}]
  window.dispatchEvent(new Event('focus'))
  await setImmediate()
  assert.equal(protectedClose(),false)
  assert.doesNotMatch(footer.textContent,/保持本机服务/)
  assert.ok(calls.every(([path,method])=>path.endsWith('job-summaries')&&method==='GET'))
})

test('断连、跨工作区响应、摘要缺件、重复行或同号异票都不能解除原作业保护',async t=>{
  const {api,view,connect,protectedClose}=setup(t)
  api.jobs=[running]
  await connect()
  const done={...running,status:'completed'}
  for (const patch of [{workspace:'other'},{jobs:[]},{jobs:[done,done]},
    ...['ticket_id','request_id','input_sha256','run_id'].map(key=>({jobs:[{...done,[key]:'f'.repeat(64)}]}))]){
    Object.assign(api,{workspace:'here',jobs:[done]},patch)
    await view.tickets.refresh()
    assert.equal(view.tickets.unavailable,true)
    assert.equal(protectedClose(),true)
    assert.doesNotMatch(view.tickets.rows(),/ccxResult|ccxCancel|data-real-job/)
  }
  api.jobs=[done]
  await view.tickets.refresh()
  assert.equal(view.tickets.unavailable,false)
  assert.equal(protectedClose(),false)
})

test('旧票据待核实时只展示核对入口，不能重算、停止、撤销或操作共享报告',async t=>{
  const {api,connect,view,calls,target,protectedClose}=setup(t)
  api.detail={...running,status:'unknown',can_stop:true,can_reextract:true}
  api.jobs=[api.detail]
  await connect()
  assert.equal(protectedClose(),false)
  assert.match(view.tickets.rows(),/待核实/)
  assert.doesNotMatch(view.tickets.rows(),/ccxCancel|ccxReport|ccxResult/)
  await view.actions.ccxMonitor(running.job_id)
  await setImmediate()
  assert.match(target.innerHTML,/不能接管/)
  assert.doesNotMatch(target.innerHTML,/ccxSubmit|modelRerun|data-stop-job|重提取/)
  api.detail=running
  await view.actions.ccxMonitor(running.job_id)
  await setImmediate()
  assert.match(target.textContent,/状态已变化/)
  assert.ok(calls.every(([,method])=>method==='GET'))
})

test('未知 INP 不能从旧按钮派生新作业或撤销共享报告',async t=>{
  const {api,view,connect,toasts,calls}=setup(t,{deck:null,hasModels:true,hasModelSummaries:true,hasModelReports:true})
  api.jobs=[{...running,status:'unknown',name:'INP',model_id:'model-'+'2'.repeat(32),
    report_plan_sha256:'1'.repeat(64),normalized_sha256:'a'.repeat(64),analysis:'static'}]
  await connect()
  assert.doesNotMatch(view.tickets.rows(),/ccxReport|ccxCancel/)
  await view.actions.modelRerun(running.job_id)
  view.actions.ccxReport(running.job_id)
  assert.match(toasts.at(-1),/尚未确认结束/)
  assert.equal(calls.length,1)
})

test('调度先返回也要保护，旧服务可用，启动隔离提示不自动修改暂停或预算',async t=>{
  const {view,connect,api,protectedClose,calls}=setup(t,{hasScheduler:true})
  api.state={...idle,queued:1}
  await connect()
  assert.equal(protectedClose(),true)
  api.state={...idle,startup_hold:'不可信'}
  assert.equal(await view.scheduler.refresh(),null)
  assert.equal(protectedClose(),true)
  for (const [hold,message] of [['unverified',/旧作业待核实/],['unreadable',/无法读取旧票据/]]){
    api.state={...idle,startup_hold:hold}
    const body={isConnected:true,querySelector:()=>({})}
    view.modal=(_,html,render)=>render(body)
    view.scheduler.open()
    await setImmediate()
    assert.match(body.innerHTML,message)
    assert.match(body.innerHTML,/不会重启或接管旧进程/)
    assert.match(view.tickets.rows(),message)
    assert.equal(view.scheduler.status.paused,true)
    assert.equal(protectedClose(),false)
  }
  api.state={...idle,startup_hold:null}
  assert.deepEqual(await view.scheduler.refresh(),api.state)
  assert.ok(calls.every(([,method])=>method==='GET'))
})

test('切换工作区后原窗口迟到的活动摘要与调度计数均不得生效',async t=>{
  const {view,api,connect,protectedClose,calls}=setup(t,{hasScheduler:true})
  let resolve
  api.wait=new Promise(done=>{resolve=done})
  api.jobs=[running]
  api.state={...idle,running:1}
  await connect()
  view.session={...view.session,workspace:'other'}
  resolve()
  await setImmediate()
  assert.equal(view.scheduler.status,null)
  assert.equal(view.tickets.count('running'),0)
  assert.equal(protectedClose(),false)
  const prior=calls.length
  window.dispatchEvent(new Event('focus'))
  await setImmediate()
  assert.equal(calls.length,prior)
})
