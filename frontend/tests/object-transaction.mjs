// 第 08、09 章 AC-013～017。模拟两个窗口、丢失的回执和旧客户端。
import assert from 'node:assert/strict'
import {test} from 'node:test'
import {objectTransaction} from '../src/v1/object-patch.js'
import {openSession} from '../src/v1/session.js'

const project='2486074b-fdac-455d-b78b-830ba6f11cf3'
const headers={'X-VE-Workspace':'test','X-VE-Project-Id':project,'X-VE-Event-Cursor':'3',
  'X-VE-Session-Patch':'1','X-VE-Session-Events':'1','X-VE-Session-Receipts':'1',
  'X-VE-Object-Patch':'1','X-VE-Object-Transactions':'1'}
const root={id:'engine',type:'assembly',parent:'',name:'装配'}
const part={id:'part',type:'part',parent:'engine',name:'零件'}
const analysis={id:'modal',type:'analysis',parent:'part',input:'part',rev:'V1'}
const link={id:'r',a:'part',b:'modal',kind:'reference',label:'说明'}
const state=()=>({index:'a',states:{a:{nodes:[root,part,analysis],edges:[],selected:'part',lib:{cached:'x'.repeat(1024*1024)}}}})
const reply=(data,status=200)=>Response.json(data,{status,headers})
globalThis.window={addEventListener(){}}
globalThis.document={getElementById(){return null}}

async function open(t) {
  const notices=[]
  t.mock.method(globalThis,'fetch',async()=>reply({state:state(),revision:3}))
  const session=await openSession({db:()=>db,toast:m=>notices.push(m)})
  const db=session.state
  return {session,db,system:db.states.a,notices}
}

test('新增、移动、改序与清理旧字段共同提交，无关的大型字段不随请求重传',()=>{
  const before=state().states.a
  const added={id:'other',type:'part',parent:'engine'}
  const after={...before,nodes:[root,added,{...part,parent:'other'},analysis],edges:[link]}
  delete after.selected
  const tx=objectTransaction(JSON.stringify(before),after,3)
  assert.deepEqual(tx,{base:3,upserts:{part:after.nodes[2],other:added},remove:[],fields:{edges:[link]},
    order:['engine','other','part','modal'],unset:['selected']})
  assert.ok(JSON.stringify(tx).length<500)
  const undo=objectTransaction(JSON.stringify(after),before,4)
  assert.deepEqual(undo.remove,['other'])
  assert.deepEqual(undo.fields,{edges:[],selected:'part'})
  assert.deepEqual(undo.upserts,{part})
  assert.equal(objectTransaction(JSON.stringify(before),{...before,selected:'engine'},4),null)
})

test('关联写入丢回执后先核对原始命令，重查不发送修改，下一次移动沿用回执基版',async t=>{
  const {system,session}=await open(t)
  const requests=[]
  globalThis.fetch=async(url,init)=>{
    requests.push({url,...init})
    if(requests.length===1)throw TypeError()
    if(url.endsWith('/receipt'))return reply({request_id:init.headers['Idempotency-Key'],project_id:project,method:'PATCH',revision:4,event_seq:4})
    return reply({revision:5})
  }
  system.edges.push(link)
  assert.equal(await session.flush(),false)
  system.graph={pos:{part:{x:1,y:2}}}
  assert.equal(await session.flush(),true)
  const [first,receipt,next]=requests
  assert.equal(receipt.method,'POST')
  assert.equal(receipt.headers['Idempotency-Key'],first.headers['Idempotency-Key'])
  assert.equal(receipt.body,first.body)
  assert.deepEqual(JSON.parse(first.body).transactions.a.fields,{edges:[link]})
  assert.deepEqual(JSON.parse(next.body).transactions.a,{base:4,upserts:{},remove:[],fields:{graph:system.graph},unset:[]})
  assert.equal(session.revision,5)
})

test('并发合并后只推进已写对象，未读节点和系统结构不能覆盖另一窗口',async t=>{
  const {session,db,system,notices}=await open(t)
  const writes=[]
  globalThis.fetch=async(url,init)=>{
    if(!init.method){
      const remote=structuredClone(db)
      remote.states.a.nodes[1].name='其他窗口'
      return reply({revision:7,state:remote})
    }
    writes.push(JSON.parse(init.body))
    return reply({revision:4+writes.length})
  }
  system.nodes.push({id:'new',type:'part',parent:'engine'})
  assert.ok(await session.flush())
  system.nodes[3].name='本窗口'
  assert.ok(await session.flush())
  assert.equal(writes[1].objects.a.new.base,5)
  system.nodes[2].name='分析'
  assert.ok(await session.flush())
  assert.equal(writes[2].objects.a.modal.base,3)
  system.edges.push(link)
  assert.equal(await session.flush(),false)
  assert.equal(writes.length,3)
  assert.match(notices.at(-1),/系统版本冲突/)
  assert.equal(system.nodes[1].name,'零件')
  assert.deepEqual(system.edges,[link])
})

test('其他系统的变更不阻止再次增量提交，跨窗通知不改变原来的基版',async t=>{
  const {session,db,system,notices}=await open(t)
  let original
  const writes=[]
  globalThis.fetch=async(url,init)=>{
    if(url.includes('/events?'))return reply({project_id:project,cursor:4,has_more:false,events:[
      {seq:4,request_id:'external',kind:'session.saved',systems:['b'],metadata_changed:false,
        relation_changes:[{}],movements:[{}]},
    ]})
    if(!init.method)return reply({revision:5,state:original})
    writes.push(JSON.parse(init.body))
    return reply({revision:4+writes.length})
  }
  await session.refreshEvents()
  assert.match(notices[0],/关联变更 1 项，移动 1 项/)
  assert.equal(session.revision,3)
  system.edges.push(link)
  assert.ok(await session.flush())
  original=structuredClone(db)
  system.edges=[]
  assert.ok(await session.flush())
  assert.equal(writes[1].transactions.a.base,5)
  assert.deepEqual(writes[1].transactions.a.fields,{edges:[]})
  assert.deepEqual(writes[1].states,{})
})

test('重置示例时整系统核对基版，保留旧版内置连线',async t=>{
  const {db,session}=await open(t)
  const writes=[]
  globalThis.fetch=async(_,init)=>{
    writes.push(JSON.parse(init.body))
    return reply({revision:4})
  }
  db.states.a={nodes:[root,part,analysis],edges:[{kind:'data',a:'part',b:'modal',label:'几何输入'}]}
  assert.ok(await session.flush())
  assert.equal(writes[0].transactions,undefined)
  assert.deepEqual(writes[0].states,db.states)
  assert.equal(writes[0].bases.states.a,3)
})
