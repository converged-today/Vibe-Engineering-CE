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

test('授权和外发在保存前、返回后分别核对原会话与工作区，初次保存可获得工程号',async t=>{
  const db={index:'ice',systems:[['ice','A'],['other','B']]}
  let duringFlush=()=>{},duringReply=()=>{}
  const session={workspace:'ws',projectId:'p',hasAssistant:true,hasAssistantReceipts:true,revision:1,
    async flush(){duringFlush();return true}}
  const view={session,db:()=>db},client=assistantClient(view),sent=[]
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    sent.push([url,options.headers])
    return {ok:true,headers:new Headers({'X-VE-Workspace':session.workspace}),json:async()=>{
      duringReply()
      return {grant:'one'}
    }}
  })
  const changes=[()=>{view.session={...session}},()=>{session.workspace='elsewhere'},
    ()=>{session.projectId='another'},()=>{session.hasAssistant=false},()=>{db.index='other'},
    ()=>{db.systems[0][1]='B'}]
  const reset=()=>{
    view.session=session
    Object.assign(session,{workspace:'ws',projectId:'p',hasAssistant:true})
    db.index='ice'
    db.systems[0][1]='A'
    duringFlush=duringReply=()=>{}
    sent.length=0
  }
  for(const op of ['ask','grant','apply','codex-connect'])for(const change of changes){
    duringFlush=change
    await assert.rejects(client.request(op),/未发送/)
    assert.equal(sent.length,0)
    reset()
  }
  for(const op of ['ask','grant','apply','invoke','list','enable','codex-status','codex-connect'])for(const change of changes){
    duringReply=change
    await assert.rejects(client.request(op),/已切换/)
    assert.equal(sent.length,1)
    reset()
  }
  session.projectId=null
  duringFlush=()=>{session.projectId='created'}
  await client.request('list')
  assert.equal(sent[0][1]['X-VE-Project-Id'],'created')
})

test('工程号相同的工作区隔离，并兼容升级前待查回执的键',async t=>{
  const {pendingReceipts}=await import('../src/v1/assistant-receipts.js')
  const db={index:'ice',systems:[['ice','A']]}
  const view={db:()=>db,session:{workspace:'ws',projectId:'p',hasAssistant:true,hasAssistantReceipts:true}}
  view.assist=assistantClient(view)
  const oldKey='ve.pending-assistant.'+JSON.stringify(['ws',JSON.stringify(['p',{system:'ice',catalog:'A'}])])
  const row={request_id:crypto.randomUUID(),command:crypto.randomUUID(),node_id:'modal',case_id:'bare',before:6,after:8}
  const cache=new Map([[oldKey,JSON.stringify(row)]])
  globalThis.sessionStorage={getItem:k=>cache.get(k),removeItem:k=>cache.delete(k)}
  t.after(()=>{delete globalThis.sessionStorage})
  const history=pendingReceipts(view)
  assert.deepEqual(history.read(),row)
  const scope=view.assist.scope()
  view.session.workspace='other'
  assert.notEqual(scope,view.assist.scope())
  assert.equal(history.read(),undefined)
  view.session.workspace='ws'
  history.clear(row)
  assert.equal(cache.size,0)
})
