import test from 'node:test'
import assert from 'node:assert/strict'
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
