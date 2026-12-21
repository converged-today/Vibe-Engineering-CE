import assert from 'node:assert/strict'
import {test} from 'node:test'
import {openSession} from '../src/v1/session.js'

globalThis.window = {addEventListener() {}}
globalThis.document = {getElementById() { return null }}
const state = () => ({
  index: 'a', systems: [['a','one'],['b','two']], catalog: [['one'],['two']],
  states: {a: {nodes:[{id:'root'}]}, b: {nodes:[{id:'root'}]}},
})

async function start({revision=3, legacy=false, save, headers={}, catalog}={}) {
  const writes = [], warnings = []
  globalThis.fetch = async (url, request) => {
    if (url.endsWith('/capabilities')) {
      assert.equal(request.headers['X-VE-Workspace'], 'test')
      return Response.json(catalog, {headers:{'X-VE-Workspace':'test'}})
    }
    if (!request.method) {
      return Response.json({revision,state:revision ? state() : null}, {headers:{
        'X-VE-Workspace':'test', 'X-VE-Mesh':'1', ...legacy ? {} : {'X-VE-Session-Patch':'1'}, ...headers,
      }})
    }
    writes.push({...request, data:JSON.parse(request.body)})
    return save ? save(writes.length) : Response.json({revision:revision+writes.length})
  }
  const session = await openSession({db:()=>db, toast:value=>warnings.push(value)})
  const db = session.state ?? state()
  return {session, db, writes, warnings}
}

test('新工作区先完整保存，再独立更新目录、当前页和已删除系统', async () => {
  const {session,db,writes} = await start({revision:0})
  assert.ok(await session.flush())
  assert.equal(writes[0].method, 'PUT')
  assert.deepEqual(writes[0].data.state, db)
  db.index = 'b'
  assert.ok(await session.flush())
  assert.equal(writes[1].method, 'PATCH')
  assert.deepEqual(writes[1].data,{expected_revision:1,index:'b',states:{},bases:{states:{}}})
  delete db.states.a
  db.systems.shift()
  assert.ok(await session.flush())
  assert.deepEqual(writes[2].data,{expected_revision:2,states:{a:null},bases:{states:{a:1},metadata:1},
    metadata:{catalog:db.catalog,systems:db.systems}})
  assert.ok(await session.flush())
  assert.equal(writes.length,3)
})

test('其他窗口推进修订后，未见过的系统和目录仍带原基版，冲突不自动覆盖', async () => {
  const {session,db,writes,warnings} = await start({save:i=>i===1
    ? Response.json({revision:7}) : new Response(null,{status:409})})
  db.states.a.note = 'a1'
  assert.ok(await session.flush())
  assert.deepEqual(writes[0].data.states, {a:db.states.a})
  db.states.a.note = 'a2'
  db.states.b.note = 'b1'
  db.config = {max:1}
  assert.equal(await session.flush(),false)
  assert.equal(writes[1].data.expected_revision,7)
  assert.deepEqual(writes[1].data.bases,{states:{a:7,b:3},metadata:3})
  assert.match(warnings[0],/版本冲突/)
  assert.equal(await session.flush(),false)
  assert.equal(writes.length,2)
})

test('请求丢失后重送原字节和编号，再提交后续编辑', async () => {
  const {session,db,writes} = await start({save:i=>{
    if (i===1) throw TypeError()
    return Response.json({revision:i+2})
  }})
  db.states.b.note='first'
  assert.equal(await session.flush(),false)
  db.states.b.note='last'
  assert.ok(await session.flush())
  assert.equal(writes[0].body,writes[1].body)
  const keys=writes.map(w=>w.headers['Idempotency-Key'])
  assert.ok(keys[0] && keys[0]===keys[1] && keys[1]!==keys[2])
  assert.deepEqual(writes[2].data.bases.states,{b:4})
  assert.equal(writes[2].data.states.b.note,'last')
})

test('保存期间排队的编辑以最近一次成功修订为准', async () => {
  const pause = Promise.withResolvers()
  const {session,db,writes} = await start({save:i=>i===1 ? pause.promise : Response.json({revision:6})})
  db.states.a.note = 'first'
  session.queue(db)
  db.states.a.note = 'second'
  session.queue(db)
  db.states.a.note = 'third'
  const done = session.flush()
  pause.resolve(Response.json({revision:5}))
  assert.ok(await done)
  assert.equal(writes.length,2)
  assert.equal(writes[1].data.states.a.note,'third')
  assert.equal(writes[1].data.bases.states.a,5)
})

test('旧服务沿用兼容头和整份会话写入', async () => {
  const {session,db,writes} = await start({legacy:true})
  assert.ok(session.hasMesh && !session.supportsPatch)
  db.states.b.note='value'
  assert.ok(await session.flush())
  assert.equal(writes[0].method,'PUT')
  assert.deepEqual(writes[0].data,{expected_revision:3,state:db})
})

test('新能力清单覆盖旧开关，未声明的能力保持关闭，错误版本拒绝打开', async () => {
  const headers={'X-VE-Capabilities':'1'}
  const catalog={schema_version:1,features:{'mechanics-v4':{available:true},
    'job-summaries':{available:true},'session-patch':{available:true}},deck:null,replay_sources:['sample']}
  const {session}=await start({headers,catalog})
  assert.ok(session.hasMechanicsV4 && session.supportsPatch && session.hasJobSummaries)
  assert.equal(session.hasMesh,false)
  assert.deepEqual(session.replaySources,['sample'])
  await assert.rejects(start({headers,catalog:{...catalog,schema_version:2}}),/能力清单无效/)
})

const project = '2486074b-fdac-455d-b78b-830ba6f11cf3'
const responseHeaders = {'X-VE-Workspace':'test','X-VE-Project-Id':project}
const answer = (data,status=200) => Response.json(data,{status,headers:responseHeaders})

async function connected() {
  const headers = {...responseHeaders,'X-VE-Event-Cursor':'1','X-VE-Capabilities':'1'}
  const features = Object.fromEntries(['session-patch','session-receipts','session-events']
    .map(name=>[name,{available:true}]))
  return start({headers,catalog:{schema_version:1,features,deck:null,replay_sources:[]}})
}

test('新服务回执丢失后先核对载荷，确认成功后只写后续编辑', async () => {
  const {session,db} = await connected()
  const calls=[]
  globalThis.fetch=async (path,options)=>{
    calls.push({path,...options})
    if(calls.length===1)throw TypeError()
    if(path.endsWith('/receipt'))return answer({request_id:options.headers['Idempotency-Key'],
      project_id:project,method:'PATCH',revision:5,event_seq:3})
    return answer({revision:6})
  }
  db.states.a.note='first'
  assert.equal(await session.flush(),false)
  db.states.a.note='second'
  assert.ok(await session.flush())
  assert.deepEqual(calls.map(c=>c.method),['PATCH','POST','PATCH'])
  assert.equal(calls[0].body,calls[1].body)
  assert.equal(calls[0].headers['Idempotency-Key'],calls[1].headers['Idempotency-Key'])
  assert.ok(calls.every(c=>c.headers['X-VE-Project-Id']===project))
  assert.equal(JSON.parse(calls[2].body).bases.states.a,5)
  assert.equal(session.revision,6)
})

test('查询回执失败不能替代明确未登记，重送保留原请求号',async()=>{
  const {session,db}=await connected()
  const calls=[]
  globalThis.fetch=async (path,options)=>{
    calls.push(options)
    if(calls.length===1)throw TypeError()
    if(calls.length===2)return answer({},404)
    if(calls.length===3)return answer({detail:{code:'RECEIPT_NOT_FOUND'}},404)
    return answer({revision:4})
  }
  db.states.b.note='test'
  assert.equal(await session.flush(),false)
  assert.equal(await session.flush(),false)
  assert.equal(calls.length,2)
  assert.ok(await session.flush())
  assert.deepEqual(calls.map(c=>c.method),['PATCH','POST','POST','PATCH'])
  assert.equal(new Set(calls.map(c=>c.headers['Idempotency-Key'])).size,1)
  assert.equal(new Set(calls.map(c=>c.body)).size,1)
})

test('顺序重放并忽略本窗口事件，通知不推进基版或替换未保存内容', async()=>{
  const {session,db,warnings}=await connected()
  const pages=[]
  const event=(seq,key)=>({seq,kind:'session.saved',systems:['a'],metadata_changed:false,request_id:key})
  let own
  globalThis.fetch=async(path,options)=>{
    if(options.method) {
      own=options.headers['Idempotency-Key']
      return answer({revision:5})
    }
    const after=Number(new URL(path,'http://localhost').searchParams.get('after'))
    pages.push(after)
    const events=after===1?[event(2,'external')]:after===2?[event(3,own)]:[]
    return answer({events,project_id:project,cursor:after+events.length,has_more:after===1})
  }
  db.states.b.note='mine'
  assert.ok(await session.flush())
  db.states.a.note='draft'
  await Promise.all([session.refreshEvents(),session.refreshEvents()])
  await session.refreshEvents()
  assert.deepEqual(pages,[1,2,3])
  assert.equal(warnings.length,1)
  assert.match(warnings[0],/其他窗口/)
  assert.equal(session.eventCursor,3)
  assert.equal(session.revision,5)
  assert.equal(db.states.a.note,'draft')
})

test('事件断号、身份不符或游标越界时原位置保持不动',async()=>{
  const {session,warnings}=await connected()
  for(const page of [
    answer({project_id:project,events:[{seq:3,kind:'session.saved',systems:[],metadata_changed:false}],cursor:2,has_more:false}),
    answer({project_id:'other',events:[],cursor:1,has_more:false}),
    answer({detail:{code:'RESYNC_REQUIRED'}},409),
  ]){
    globalThis.fetch=async()=>page
    await session.refreshEvents()
    assert.equal(session.eventCursor,1)
  }
  assert.equal(warnings.length,3)
})

test('对象独立写入，更新所属对象或节点顺序时按系统校验',async()=>{
  const {session,db,writes}=await start({headers:{'X-VE-Object-Patch':'1'}})
  db.states.a.nodes[0].name='骨架'
  assert.ok(await session.flush())
  assert.deepEqual(writes[0].data.objects.a.root,{base:3,node:{id:'root',name:'骨架'}})
  assert.deepEqual(writes[0].data.states,{})
  db.states.a.nodes[0].parent='other'
  db.states.a.nodes.push({id:'other'})
  assert.ok(await session.flush())
  assert.deepEqual(writes[1].data.bases.states,{a:4})
  assert.deepEqual(writes[1].data.states.a,db.states.a)
  db.states.a.nodes.reverse()
  assert.ok(await session.flush())
  assert.equal(writes[2].data.objects,undefined)
})

test('对象重送沿用原编号与基版，跨窗口合并后不能覆盖未读内容',async()=>{
  const {session,db,writes,warnings}=await start({headers:{'X-VE-Object-Patch':'1'},
    save:i=>{if(i===1)throw TypeError();return Response.json({revision:i+4})}})
  db.states.a.nodes[0].name='first'
  assert.equal(await session.flush(),false)
  db.states.a.nodes[0].name='last'
  assert.ok(await session.flush())
  assert.equal(writes[0].body,writes[1].body)
  assert.equal(writes[0].headers['Idempotency-Key'],writes[1].headers['Idempotency-Key'])
  assert.equal(writes[2].data.objects.a.root.base,6)
  db.states.a.selected='root'
  assert.equal(await session.flush(),false)
  assert.match(warnings.at(-1),/无法核对工作区基版/)
  assert.equal(writes.length,3)
})

test('并发改动仅在其他系统时，核对原件后允许继续写入完整系统',async()=>{
  const project='01234567-0123-4123-a123-0123456789ab'
  const {session,db,writes}=await start({headers:{'X-VE-Object-Patch':'1','X-VE-Project-Id':project},
    save:i=>Response.json({revision:i+5})})
  db.states.a.nodes[0].name='a'
  assert.ok(await session.flush())
  const remote=structuredClone(db)
  remote.states.b.memory='other'
  const original=globalThis.fetch
  globalThis.fetch=async (url,options)=>options.method?original(url,options):
    Response.json({revision:6,state:remote},{headers:{'X-VE-Project-Id':project,'X-VE-Workspace':'test'}})
  db.states.a.selected='root'
  assert.ok(await session.flush())
  assert.deepEqual(writes[1].data.bases.states,{a:6})
  assert.equal(writes[1].data.states.b,undefined)
})
