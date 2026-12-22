import test from 'node:test'
import assert from 'node:assert/strict'
import {activityClient} from '../src/v1/project-activity.js'

const event={seq:1,id:'a'.repeat(64),at:'2026-01-01T00:00:00Z',kind:'session.saved',checkpoint:1,systems:['s']}
const page={after:0,head:1,cursor:1,anchor:event.id,revision:1,session_cursor:1,events:[event],has_more:false,project_id:'p'}
const view=()=>({session:{workspace:'w',projectId:'p',revision:1,hasProjectActivity:true}})
const reply=(data,workspace='w')=>Response.json(data,{headers:{'X-VE-Workspace':workspace}})
const endpoint='/api/personal/project-events'

test('连接只读，工作区与工程分别保存最后已展示的游标，不存事件正文',async t=>{
  const storage=new Map()
  globalThis.sessionStorage={setItem:(k,v)=>storage.set(k,v),getItem:k=>storage.get(k)}
  t.after(()=>delete globalThis.sessionStorage)
  const v=view(),client=activityClient(v)
  const fetch=t.mock.method(globalThis,'fetch',async(url,init)=>{
    assert.equal(init.method,undefined)
    assert.equal(init.body,undefined)
    assert.deepEqual(init.headers,{'X-VE-Workspace':'w','X-VE-Project-Id':'p'})
    return reply(url.includes('after=')?{...page,after:1,events:[]}:page)
  })
  const first=await client.read()
  assert.deepEqual(client.saved(),{})
  client.remember(first)
  const resumed=activityClient(v)
  assert.deepEqual(resumed.saved(),{after:1,anchor:event.id})
  assert.equal((await resumed.read(resumed.saved())).events.length,0)
  assert.equal(fetch.mock.calls[1].arguments[0],endpoint+'?limit=30&after=1&anchor='+event.id)
  for(const changed of [{workspace:'b'},{projectId:'other'}]){
    assert.deepEqual(activityClient({session:{...v.session,...changed}}).saved(),{})
  }
})

test('游标错位、重复事件、状态冲突与跨窗口迟到响应整页拒绝',async t=>{
  let data=page,workspace='w'
  const v=view(),client=activityClient(v)
  t.mock.method(globalThis,'fetch',async()=>reply(data,workspace))
  for(const bad of [{project_id:'q'},{anchor:'b'.repeat(64)},{cursor:2},{has_more:true},
    {events:[{...event,checkpoint:2}]},{events:[{...event,kind:'job.started'}]},
    {events:[event,{...event,seq:2}],head:2,cursor:2}]){
    data={...page,...bad}
    await assert.rejects(client.read(),/不一致/)
  }
  data=page
  workspace='b'
  await assert.rejects(client.read(),/不一致/)
  workspace='w'
  const late=client.read()
  v.session={...v.session}
  await assert.rejects(late,/不一致/)
  assert.throws(()=>client.remember(page),/不一致/)
})

test('显式登记先预检，丢回执重查原号，已登记即停止，不发起第二次执行',async t=>{
  const v=view(),client=activityClient(v)
  let receipt
  const fetch=t.mock.method(globalThis,'fetch',async(url,init)=>{
    assert.equal(init.method,'POST')
    assert.deepEqual(JSON.parse(init.body),{command:'project.events.sync',expected_revision:1})
    const request_id=init.headers['Idempotency-Key']
    if(receipt)assert.equal(request_id,receipt.request_id)
    const info={request_id,project_id:'p',checkpoint:1}
    if(url===endpoint+'/validate')return reply(receipt??{...info,evidence_count:1})
    assert.equal(url,endpoint+'/sync')
    receipt={...info,seq:2,id:'b'.repeat(64),kind:'project.synced',added:1}
    throw Error('断线')
  })
  await assert.rejects(client.sync(),/断线/)
  assert.deepEqual(await client.sync(),receipt)
  assert.equal(fetch.mock.callCount(),3)
})

test('预检期间关闭窗口、保存点升版或工作区切换绝不发送命令',async t=>{
  let change,visible=true
  const fetch=t.mock.method(globalThis,'fetch',async(url,init)=>{
    assert.equal(url,endpoint+'/validate')
    change()
    return reply({project_id:'p',request_id:init.headers['Idempotency-Key'],checkpoint:1,evidence_count:1})
  })
  for(const update of [v=>v.session.revision++,v=>v.session.workspace='other',()=>{visible=false}]){
    const v=view()
    change=()=>update(v)
    await assert.rejects(activityClient(v,()=>visible).sync(),/不一致/)
  }
  assert.equal(fetch.mock.callCount(),3)
})
