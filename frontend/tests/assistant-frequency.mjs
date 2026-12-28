// 第 07 章 AC-063–065。只模拟咨询与服务回执，不启动 CLI 或作业。
import test from 'node:test'
import assert from 'node:assert/strict'
import {assistantPanel} from '../src/v1/assistant-panel.js'
import {pendingReceipts, confirmedReceipt} from '../src/v1/assistant-receipts.js'

async function fixture() {
  const node = {id:'harm',name:'试件',input:'part',rev:'V1',type:'analysis',kind:'谐响应分析',
    cases:[{id:'A'}],value:'0.1 mm'}
  const control = {scope:'单频',frequency:10,modes:8}
  const cfg = {mesh:'M1',version:4,nodes:[{id:'control',uid:'control',v:control}]}
  const s = {messages:[],selected:'harm',cae:{harm:{key:'cfg'}},ceData:{configs:{cfg}}}
  const identity = {node_id:'harm',case_id:'A'}
  const answer = {text:'请复核激励。',reference:{...identity,rev:'V1',kind:node.kind,frequency_hz:10},
    proposal:{...identity,revision:'V1',mesh:'M1',field:'frequency_hz',version:4,unit:'Hz',
      before:10,after:12.5,token:crypto.randomUUID(),evidence:'b'.repeat(64)}}
  const calls = [],notices=[]
  let dialog
  const view = {s,session:{flush:async()=>true,hasAssistantReceipts:true},
    active:()=>({k:'cae'}),node:id=>id==='harm'?node:null,actions:{},save(){},button:(k,v)=>k+' '+v,
    esc:String,toast:t=>notices.push(t),close(){dialog.isConnected=false},
    modal(title,html,open) {
      const elements={}
      dialog={html,isConnected:true,querySelector(k){return elements[k]??={querySelectorAll:()=>[elements.button??={}]}}}
      dialog.done=open(dialog)
    },
    assist:{scope:()=>'project',available:()=>true,async request(op,body,check){
      if (check && !check()) throw Error('已失效')
      calls.push({op,body})
      if(op==='list')return {plugins:[{tested:true,enabled:true,id:'cli',digest:'cli1',manifest:{kind:'cli'}}]}
      if(op==='ask')return answer
      if(op==='grant')return {grant:'once'}
      if(op==='apply')return {...answer.proposal,revision:9,applied_version:5,
        message_id:calls.find(c=>c.op==='ask').body.request_id}
      if(op==='reject'||op==='revoke')return {}
      throw Error(op)
    }}}
  const ui=assistantPanel(view,()=>{},()=>{},()=>{})
  view.actions.cliServices()
  await dialog.done
  dialog.querySelector('button').onclick()
  return {view,node,control,cfg,ui,answer,calls,notices,actions:view.actions,
    ask:async()=>{
      ui.preview('激励频率改为 12.5 Hz')
      const text=dialog.html
      await dialog.querySelector('#cliConfirm').onclick()
      return text
    }}
}

test('单频只预览当前 Hz 原值，放弃时销毁令牌，改动表单撤权',async()=>{
  const f=await fixture()
  const preview=await f.ask()
  assert.match(preview,/单频激励 10 Hz/)
  assert.doesNotMatch(preview,/8 阶/)
  assert.match(f.ui.controls(),/单频激励 10 → 12.5 Hz/)
  assert.match(f.ui.controls(),/计算须另行确认/)
  f.actions.cliRevoke()
  assert.deepEqual(f.calls.at(-1),{op:'reject',body:{token:f.answer.proposal.token}})
  await f.ask()
  await f.actions.cliContinuous()
  f.actions.cliPause()
  f.view.hasCaeEdits=()=>true
  await f.actions.cliApply()
  assert.equal(f.calls.at(-1).op,'revoke')
  assert.match(f.notices.at(-1),/未应用/)
  assert.equal(f.node.value,'0.1 mm')
  assert.equal(f.control.frequency,10)
  assert.ok(!JSON.stringify(f.view.s).includes(f.answer.proposal.token))
})

test('单频拒绝错单位、非单频、越界、旧版本、网格变化和未应用表单',async()=>{
  for (const change of [
    f=>f.answer.proposal.unit='kHz',f=>f.answer.proposal.field='modes',f=>f.answer.proposal.before=9,
    f=>f.answer.proposal.version=2,f=>f.answer.proposal.mesh='M2',f=>f.answer.proposal.after=-1,
    f=>f.answer.reference.frequency_hz=11,f=>f.control.scope='频率列表',f=>f.node.frozen=true,
    f=>f.view.hasCaeEdits=()=>true
  ]) {
    const f=await fixture()
    change(f)
    await f.ask()
    await f.actions.cliGrant()
    assert.equal(f.ui.controls(),'')
    assert.equal(f.calls.at(-1).op,'ask')
  }
  for (const change of [f=>f.node.cases[0].id='B', f=>f.cfg.version++, f=>f.control.frequency++]) {
    const f=await fixture()
    await f.ask()
    await f.actions.cliGrant()
    change(f)
    await f.actions.cliApply()
    assert.equal(f.calls.at(-1).op,'revoke')
  }
})

test('单频回执按字段、Hz、版本及网格回读，重开只留核对字段', async t=>{
  const cache=new Map()
  globalThis.sessionStorage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)}
  t.after(()=>{delete globalThis.sessionStorage})
  const f=await fixture()
  const pending={command:crypto.randomUUID(),request_id:crypto.randomUUID(),before:10,after:12.5,field:'frequency_hz',
    origin:{node_id:'harm',case_id:'A',configVersion:4,mesh:'M1'}}
  const row=pendingReceipts(f.view).remember(pending)
  assert.deepEqual(pendingReceipts(f.view).read(),row)
  const receipt={...f.answer.proposal,message_id:pending.request_id,revision:9,applied_version:5}
  assert.equal(confirmedReceipt(row,receipt),true)
  for(const patch of [{field:undefined},{unit:'kHz'},{version:2},{applied_version:6},{mesh:'M8'},{after:12}])
    assert.equal(confirmedReceipt(row,{...receipt,...patch}),false)
  pendingReceipts(f.view).clear(row)
  await f.ask()
  await f.actions.cliGrant()
  f.view.s.chatDraft='保留这段文字'
  await Promise.all([f.actions.cliApply(),f.actions.cliApply()])
  assert.deepEqual(f.calls.map(c=>c.op),['list','ask','grant','apply'])
  assert.match(f.notices.at(-1),/保存点 9/)
  assert.equal(f.view.s.chatDraft,'保留这段文字')
  assert.equal(cache.size,0)
})

test('单频授权到期后不发送写入请求，可从当前设置重新提问',async t=>{
  t.mock.timers.enable({apis:['Date'],now:0})
  const f=await fixture()
  await f.ask()
  await f.actions.cliGrant()
  t.mock.timers.tick(300001)
  await f.actions.cliApply()
  assert.match(f.notices.at(-1),/过期/)
  assert.equal(f.ui.controls(),'')
  assert.equal(f.calls.at(-1).op,'grant')
  await f.ask()
  assert.match(f.ui.controls(),/cliGrant/)
})
