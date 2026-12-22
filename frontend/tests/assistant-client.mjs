import {test} from 'node:test'
import assert from 'node:assert/strict'
import {assistantClient} from '../src/v1/assistant-client.js'

test('AC-064 回执查询只读，绑定工作区、工程、项目、系统与原请求号',async t=>{
  const id=crypto.randomUUID()
  const db={index:'ice',systems:[['ice','A +'],['other','B']]}
  const session={workspace:'ws',projectId:'p',hasAssistant:true,hasAssistantReceipts:true,
    flush:()=>assert.fail('只读查询不可保存')}
  const client=assistantClient({session,db:()=>db})
  const record={request_id:id,project_id:'p',system:'ice',catalog:'A +',status:'not_found',receipt:null}
  let extra={},workspace='ws',switchTo
  t.mock.method(globalThis,'fetch',async(url,params)=>{
    assert.equal(params.method||'GET','GET')
    const u=new URL(url,'http://localhost')
    assert.equal(u.pathname,'/api/personal/agent/receipt')
    assert.deepEqual(Object.fromEntries(u.searchParams),{system:'ice',catalog:'A +',request_id:id})
    assert.equal(params.headers['X-VE-Workspace'],'ws')
    assert.equal(params.headers['X-VE-Project-Id'],'p')
    assert.equal(params.body,undefined)
    if(switchTo)db.index=switchTo
    return Response.json({...record,...extra},{headers:{'X-VE-Workspace':workspace}})
  })
  const lookup=()=>client.request('receipt',{request_id:id})
  assert.deepEqual(await lookup(),record)
  for(extra of [{system:'other'},{project_id:'q'},{catalog:'other'},{request_id:'other'},{status:'applied'},
    {status:'bad'},{receipt:{revision:1}}])await assert.rejects(lookup(),/无法核对/)
  extra={}
  workspace='another'
  await assert.rejects(lookup(),/无法核对/)
  workspace='ws'
  switchTo='other'
  await assert.rejects(lookup(),/无法核对/)
  session.hasAssistantReceipts=false
  await assert.rejects(lookup(),/无法核验/)
})
