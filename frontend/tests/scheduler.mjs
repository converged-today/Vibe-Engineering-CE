import assert from 'node:assert/strict'
import {test} from 'node:test'
import {connectScheduler,measurementHint} from '../src/v1/scheduler.js'

const session = {workspace:'workspace', hasScheduler:true}
const state = {running:1, queued:2, paused:false, max_running:1, token:'a'.repeat(32)}
const update = {paused:true, max_running:2, token:state.token}
const reply = (body, status=200, workspace=session.workspace) =>
  Response.json(body,{status, headers:{'X-VE-Workspace':workspace}})

test('未配置时不请求实算队列，旧轮询不会覆盖新设置', async t => {
  let stale
  const pending = new Promise(resolve => { stale=resolve })
  const calls = []
  t.mock.method(globalThis,'fetch', async (url,options) => {
    assert.equal(url,'/api/personal/scheduler')
    assert.equal(options.headers['X-VE-Workspace'],session.workspace)
    calls.push(options.method || 'GET')
    if (calls.length === 1) return pending
    if (!options.method) return reply(state)
    assert.deepEqual(JSON.parse(options.body), update)
    return reply({...state,...update,token:'b'.repeat(32)})
  })
  assert.equal(connectScheduler({session:{}}),null)
  const scheduler = connectScheduler({session})
  const old = scheduler.refresh()
  await scheduler.refresh()
  await scheduler.apply(update)
  stale(reply(state))
  await old
  assert.equal(scheduler.status.paused,true)
  await assert.rejects(scheduler.apply(update),/核对/)
  assert.deepEqual(calls,['GET','GET','PATCH'])
})

test('冲突后不恢复派发，工作区或返回类型不符时不展示状态', async t => {
  const queue = [reply(state), reply({},409), reply(state,200,'other'), reply({...state,paused:1})]
  const fetch = t.mock.method(globalThis,'fetch',async () => queue.shift())
  const scheduler = connectScheduler({session})
  await scheduler.refresh()
  await assert.rejects(scheduler.apply(update),/变化/)
  assert.equal(scheduler.status,null)
  assert.equal(await scheduler.refresh(),null)
  assert.equal(await scheduler.refresh(),null)
  assert.equal(fetch.mock.callCount(),4)
})

const entry = n => ({
  job_id:'job-'+String(n).repeat(32), ticket_id:'ticket-'+String(n).repeat(32),
  cpu_threads:1, memory_mib:2048, disk_mib:256, reason:'尚缺 1 个线程。',
})
const budget = {...state, cpu_threads:4, memory_mib:8192, reserve_disk_mib:1024,
  used_cpu_threads:6, used_memory_mib:10240, pending:[entry(1),entry(2)]}
const resourceSession = {...session,hasSchedulerResources:true}

test('调低预算后保留真实申请量，拒绝重复身份、缺项、负值和未知单位',async t=>{
  let data=budget
  t.mock.method(globalThis,'fetch',async()=>reply(data))
  const scheduler=connectScheduler({session:resourceSession})
  assert.deepEqual(await scheduler.refresh(),budget)
  for (const bad of [
    {used_cpu_threads:-1},{memory_mib:'8192'},{reserve_disk_mib:null},{cpu_threads:0},
    {pending:[entry(1)]},{pending:[entry(2),entry(2)]},{pending:[entry(1),{...entry(2),ticket_id:entry(1).ticket_id}]},
    {pending:[entry(1),{...entry(2),job_id:'other'}]},{pending:[entry(1),{...entry(2),disk_mib:-1}]},
  ]) {
    data={...budget,...bad}
    assert.equal(await scheduler.refresh(),null)
    assert.equal(scheduler.status,null)
  }
})

test('排序只发送票据、作业、操作与当前调度版本，过期请求不重放',async t=>{
  const writes=[]
  const next={...budget,token:'b'.repeat(32),pending:[entry(2),entry(1)]}
  t.mock.method(globalThis,'fetch',async(url,opts)=>{
    if (!opts.method) return reply(budget)
    assert.equal(url,'/api/personal/scheduler/priority')
    assert.equal(opts.method,'POST')
    assert.equal(opts.headers['X-VE-Workspace'],session.workspace)
    writes.push(JSON.parse(opts.body))
    return writes.length===1?reply(next):reply({},409)
  })
  const scheduler=connectScheduler({session:resourceSession})
  await scheduler.refresh()
  const job={...entry(2),status:'queued'}
  for (const invalid of [{...job,status:'running'},{...job,ticket_id:entry(1).ticket_id}])
    await assert.rejects(scheduler.prioritize(invalid,'top'),/等待队列/)
  await assert.rejects(scheduler.prioritize(job,'run'),/等待队列/)
  await scheduler.prioritize(job,'top')
  assert.deepEqual(scheduler.status,next)
  await assert.rejects(scheduler.prioritize({...entry(1),status:'queued'},'up'),/变化/)
  assert.equal(scheduler.status,null)
  assert.deepEqual(writes,[
    {job_id:job.job_id,ticket_id:job.ticket_id,token:budget.token,action:'top'},
    {job_id:entry(1).job_id,ticket_id:entry(1).ticket_id,token:next.token,action:'up'},
  ])
})

test('实测单列受管范围，过量需重新确认，缺测不补零',()=>{
  const m={sampled:1,threads:3,rss_mib:8,peak_rss_mib:9,pressure:true}
  const hint=changes=>measurementHint({...state,paused:true,measurements:{...m,...changes}})
  assert.match(hint(),/暂停新派发.*常驻内存 8 MiB.*峰值 9 MiB/)
  assert.match(hint({sampled:0,rss_mib:null,threads:null}),/暂无实时样本/)
  for (const bad of [{sampled:0},{sampled:2},{rss_mib:10},{threads:'3'},{pressure:1}]) assert.throws(()=>hint(bad))
})
