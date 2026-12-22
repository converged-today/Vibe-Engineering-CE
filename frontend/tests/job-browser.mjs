import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {jobBrowser,jobQuery} from '../src/v1/job-browser.js'

const filters={mode:'jobs',limit:'1',catalog:'A',system:'sys',node:'sim',case_id:'load'}
const ticket={job_id:'job-'+'a'.repeat(32),ticket_id:'ticket-'+'b'.repeat(32),
  request_id:'inp.'+crypto.randomUUID()+'.'+'f'.repeat(64),input_sha256:'c'.repeat(64),
  model_id:'model-'+'1'.repeat(32),normalized_sha256:'d'.repeat(64),name:'原件.inp',analysis:'static',
  status:'completed',run_id:'run-'+'2'.repeat(32),submitted_at:'2026-01-01T00:00:00Z'}
const origin={catalog:'A',system:'sys',node:'sim',case_id:'load',revision:'V1-T1',object_id:'piece',checkpoint:2}
const item={origin,source:'inp',ticket}
const data={project_id:'p',mode:'jobs',items:[item],cursor:null,revision:3}
const response=(body=data,workspace='w')=>Response.json(body,{headers:{'X-VE-Workspace':workspace}})
function setup(){
  const db={index:'sys',systems:[['sys','A','系统']]}
  const view={session:{projectId:'p',workspace:'w',hasJobBrowser:true},s:{},sys:()=>db.index,db:()=>db}
  return {db,view,query:jobQuery(view)}
}

test('仅 GET，原摘要、查询条件与工作区绑定，不携带输出，未声明能力不展示入口',async t=>{
  const {query}=setup()
  assert.equal(jobBrowser({session:{}},()=>{}).launch(),'')
  const fetch=t.mock.method(globalThis,'fetch',async(url,init)=>{
    assert.equal(init.method,undefined)
    assert.equal(init.body,undefined)
    assert.deepEqual(init.headers,{'X-VE-Workspace':'w','X-VE-Project-Id':'p'})
    assert.equal(url,'/api/personal/job-browser?'+new URLSearchParams(filters))
    return response({...data,items:[{...item,ticket:{...ticket,max_displacement:9}}]})
  })
  const page=await query.read(filters)
  assert.equal(fetch.mock.callCount(),1)
  assert.equal(page.items[0].row.summary,true)
  assert.equal(page.items[0].row.ticket_id,ticket.ticket_id)
  assert.ok(!('max_displacement' in page.items[0].row))
})

test('跨工作区、跨系统、工况、模型、游标或终态错配整页拒绝',async t=>{
  const {query}=setup()
  let result
  t.mock.method(globalThis,'fetch',async()=>result)
  for(const bad of [
    {...data,project_id:'q'}, {...data,cursor:'wrong'}, {...data,items:[{...item,origin:null}]},
    {...data,items:[{...item,ticket:{...ticket,run_id:null}}]},
    {...data,items:[{...item,source:'contact'}]},
    ...[{catalog:'B'},{system:'other'},{node:'other'},{case_id:'other'},{checkpoint:4}]
      .map(v=>({...data,items:[{...item,origin:{...origin,...v}}]}))
  ]){
    result=response(bad)
    await assert.rejects(query.read(filters),/核对/)
  }
  result=response(data,'other')
  await assert.rejects(query.read(filters),/核对/)
  result=response({...data,mode:'events',items:[{...item,event:{id:'a'.repeat(64),at:ticket.submitted_at,kind:'job.failed'}}]})
  await assert.rejects(query.read({...filters,mode:'events'}),/核对/)
})

test('翻页或工程、系统、目录、工作区切换后丢弃迟到回执',async t=>{
  let release
  t.mock.method(globalThis,'fetch',()=>new Promise(resolve=>{release=()=>resolve(response())}))
  for(const change of [x=>x.db.index='other',x=>x.db.systems[0][1]='other',
    x=>x.view.session.workspace='other',x=>x.view.session.projectId='q',x=>x.view.s={}]){
    const current=setup(),pending=current.query.read(filters)
    change(current)
    release()
    assert.equal(await pending,null)
  }
  const {query}=setup(),first=query.read(filters),prior=release,next=query.read(filters)
  release()
  assert.equal((await next).items.length,1)
  prior()
  assert.equal(await first,null)
})

test('旧来源仅在未关联列表可见，STEP 使用原力学或接触路由',async t=>{
  const {query}=setup()
  let result
  t.mock.method(globalThis,'fetch',async()=>response(result))
  result={...data,mode:'unassigned',items:[{source:'r05',origin:null,ticket:{
    ...ticket,request_id:'old',model_id:undefined,analysis:undefined}}]}
  assert.equal((await query.read({mode:'unassigned',limit:'1'})).items[0].origin,null)
  for(const kind of ['contact','joint','statics']){
    const mesh_id='a'.repeat(64)
    result={...data,items:[{source:kind,origin:{...origin,mesh_id,strategy_id:'s'},
      ticket:{...ticket,request_id:ticket.request_id.replace('inp.','step.'),analysis:undefined,
        model_id:kind+'-'+'c'.repeat(64),mesh_id,candidate_sha256:'b'.repeat(64)}}]}
    assert.equal((await query.read(filters)).items[0].row.analysis,kind)
  }
})

// 第 05、09 章 AC-037、040、042。用 Node 生成合成事件，浏览器按原票据独立复核。
const timeline={...filters,mode:'timeline',limit:'10'}
const execution={...ticket,started_at:'2026-01-01T08:00:00.000001+08:00',
  stop_requested_at:'2026-01-01T00:00:00.000002Z',finished_at:'2026-01-01T00:00:00.000003+00:00'}
function entry(kind,t=execution,source='inp',scope=origin){
  const at=t[({submitted:'submitted_at',started:'started_at',stop_requested:'stop_requested_at'})[kind]||'finished_at']
  const key=[source,t.job_id,t.ticket_id,t.request_id,t.input_sha256,kind==='submitted'?'':t.run_id||'',kind,at].join('\0')
  const id=createHash('sha256').update(key).digest('hex')
  return {source,origin:scope,ticket:t,event:{id,kind:'job.'+kind,at}}
}
function reader(t){
  const {query}=setup()
  let page
  t.mock.method(globalThis,'fetch',async(url,init)=>{
    assert.equal(init.body,undefined)
    assert.equal(init.method,undefined)
    assert.equal(url,'/api/personal/job-browser?'+new URLSearchParams(page.filters))
    return response({...data,mode:page.filters.mode,items:page.items,...page.extra})
  })
  return (items,filters=timeline,extra={})=>{
    page={items,filters,extra}
    return query.read(filters)
  }
}

test('时间线按阶段展开原票据，停止请求和最终结果分开，终态查询保留原接口',async t=>{
  const read=reader(t)
  for(const status of ['completed','failed','incomplete','canceled']){
    const run={...execution,status}
    const rows=[status,'stop_requested','started','submitted'].map(k=>entry(k,run))
    const {items}=await read(rows)
    assert.deepEqual(items.map(i=>i.event),rows.map(i=>i.event))
    for(const {row} of items)assert.deepEqual(row,{...run,summary:true,report_plan_sha256:undefined})
    for(const [i,stage] of ['terminal','stop_requested','started','submitted'].entries()){
      assert.deepEqual((await read([rows[i]],{...timeline,stage,status})).items,[items[i]])
    }
    const old=await read([rows[0]],{...filters,mode:'events'})
    assert.deepEqual(old.items[0].event,items[0].event)
    assert.ok(!Object.hasOwn(old.items[0].row,'finished_at'))
  }
  const queued={...ticket,status:'queued',run_id:null,started_at:null,finished_at:null}
  const initial=entry('submitted',queued)
  assert.equal((await read([initial])).items[0].event.id,entry('submitted').event.id)
  const withdrawn={...queued,status:'canceled',finished_at:execution.finished_at}
  assert.deepEqual((await read([entry('canceled',withdrawn),entry('submitted',withdrawn)])).items.map(i=>i.event.kind),
    ['job.canceled','job.submitted'])
  assert.equal((await read([],{...timeline,stage:'started'})).items.length,0)
})

test('时间线旧票据未登记结束时间保持缺失，待核实可查已登记的停止请求',async t=>{
  const read=reader(t)
  for(const status of ['running','completed','unknown']){
    const legacy={...execution,status,started_at:null,finished_at:null}
    const {items}=await read([entry('stop_requested',legacy),entry('submitted',legacy)])
    assert.equal(items[0].row.status,status)
    assert.equal(items[0].row.finished_at,null)
    assert.equal(items[0].event.kind,'job.stop_requested')
  }
  const unknown={...ticket,status:'unknown',run_id:null,started_at:null,finished_at:null}
  assert.equal((await read([entry('submitted',unknown)])).items[0].row.run_id,null)
  const mesh_id='b'.repeat(64)
  const job={...execution,request_id:execution.request_id.replace('inp.','step.'),model_id:'statics-'+'a'.repeat(64),
    candidate_sha256:'c'.repeat(64),mesh_id,analysis:undefined}
  const {items:[first]}=await read([entry('started',job,'statics',{...origin,mesh_id,strategy_id:'a'})])
  assert.equal(first.row.analysis,'statics')
  assert.equal(first.row.started_at,execution.started_at)
})

test('时间线真值校验涵盖阶段、摘要、事件与票据对应关系及微秒顺序',async t=>{
  const read=reader(t),start=entry('started'),submit=entry('submitted'),finish=entry('completed')
  for(const row of [
    {...start,event:{...start.event,at:execution.finished_at}},
    {...start,event:{...start.event,id:'a'.repeat(64)}},
    {...submit,event:{...submit.event,kind:'job.unknown'}},
    {...start,ticket:{...execution,input_sha256:'0'.repeat(64)}},
    entry('failed'),entry('terminal'),entry('started',{...execution,started_at:null}),
    entry('started',{...execution,status:'queued'}),entry('started',{...execution,run_id:null}),
    entry('stop_requested',{...execution,stop_requested_at:null}),entry('completed',{...execution,status:'unknown'}),
    entry('completed',{...execution,finished_at:execution.started_at}),
    entry('started',{...execution,started_at:'2026-01-01T00:00:00'}),
    entry('submitted',{...execution,submitted_at:'2025-02-30T00:00:00Z'}),
    entry('completed',{...execution,finished_at:null}),
    entry('submitted',{...execution,status:'running'}),
    entry('submitted',{...execution,status:'unknown'}),
    entry('canceled',{...execution,status:'canceled',stop_requested_at:null}),
    entry('stop_requested',{...execution,status:'unknown',run_id:null,started_at:null,finished_at:null}),
    entry('stop_requested',{...execution,status:'canceled',stop_requested_at:null}),
  ])await assert.rejects(read([row]),/核对/)
  for(const rows of [[start,start],[submit,start],[start,finish],[finish,{...start,origin:{...origin,revision:'V2'}}],
    [finish,entry('started',{...execution,status:'incomplete'})],
    [finish,entry('started',{...execution,ticket_id:'ticket-'+'a'.repeat(32)})],
    [finish,entry('started',{...execution,model_id:'model-'+'0'.repeat(32)})]]){
    await assert.rejects(read(rows),/核对/)
  }
  await assert.rejects(read([submit],{...timeline,stage:'terminal'}),/核对/)
  await assert.rejects(read([finish],{...timeline,stage:'completed'}),/核对/)
  await assert.rejects(read([finish],{...filters,mode:'events',stage:'terminal'}),/核对/)
})

test('同刻按作业号倒序再按事件顺序，兼容不同 ISO 时区',async t=>{
  const read=reader(t)
  const at=ticket.submitted_at
  const a={...execution,started_at:'2026-01-01T08:00:00+08:00',stop_requested_at:at,finished_at:at}
  const b={...a,job_id:'job-'+'f'.repeat(32),ticket_id:'ticket-'+'f'.repeat(32),
    request_id:'inp.'+crypto.randomUUID()+'.'+'a'.repeat(64),run_id:'run-'+'f'.repeat(32)}
  const rows=[b,a].flatMap(j=>['completed','stop_requested','started','submitted'].map(k=>entry(k,j)))
  assert.equal((await read(rows)).items.length,8)
  await assert.rejects(read([rows[1],rows[0]]),/核对/)
  await assert.rejects(read([rows[4],rows[0]]),/核对/)
})

test('同票据允许跨页，来回翻页可重读原事件，快照错配、跨页重复与身份变化拒绝',async t=>{
  const read=reader(t),base={...timeline,limit:'2'},token='a'.repeat(32)
  const top=[entry('completed'),entry('stop_requested')],bottom=[entry('started'),entry('submitted')]
  const first={cursor:token+'.2'},last={previous_cursor:token+'.0'}
  const next={...base,cursor:first.cursor},prev={...base,cursor:last.previous_cursor}
  await read(top,base,first)
  await assert.rejects(read([top[1],bottom[1]],next,last),/核对/)
  await assert.rejects(read(bottom,next,{...last,revision:5}),/核对/)
  await assert.rejects(read(bottom,{...next,stage:'submitted'},last),/核对/)
  await assert.rejects(read(bottom.map(i=>({...i,origin:{...origin,object_id:'copy'}})),next,last),/核对/)
  assert.equal((await read(bottom,next,last)).items.length,2)
  assert.equal((await read(top,prev,first)).items.length,2)
  await assert.rejects(read([bottom[0]],next,last),/核对/)
  assert.equal((await read(bottom,next,last)).items.length,2)
})
