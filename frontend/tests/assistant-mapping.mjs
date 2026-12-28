// AC-065。面板只读证据与临时授权；不访问实际插件或队列。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {assistantPanel} from '../src/v1/assistant-panel.js'
import {assistantClient} from '../src/v1/assistant-client.js'

async function panel(){
  const geometry={id:'block',type:'part',rev:'V2',stepMesh:{
    selected:0,source:{blob_sha256:'a'.repeat(64)},versions:[{mesh_id:'b'.repeat(64),
      mesh:{blob_sha256:'c'.repeat(64)},topology:{blob_sha256:'d'.repeat(64)}}]}}
  const node={id:'mode',type:'analysis',kind:'模态分析',input:'block',rev:'V2',mesh:'M5',
    cases:[{id:'first',name:'整件'}]}
  const mesh={id:'M5',input:{size:3,label:'local-value'}}
  const s={selected:node.id,nodes:[node,geometry],messages:[],cae:{mode:{key:'modeKey'}},
    ceData:{configs:{modeKey:{mesh:'M5',version:1}},meshes:[mesh]}}
  let dialog
  const calls=[],toast=[],result={text:'请人工复核。',reference:{
    node_id:'mode',case_id:'first',rev:'V2',revision:3,evidence:'e'.repeat(64),mesh_digest:'f'.repeat(64)
  },proposal:{node_id:'mode',case_id:'first',token:crypto.randomUUID(),evidence:'proof',before:6,after:8,mesh:'M5'}}
  const v={s,node:id=>s.nodes.find(row=>row.id===id),session:{flush:async()=>true},
    actions:{},button:(k,label)=>k+' '+label,esc:String,active:()=>({k:'flow'}),save(){},toast:t=>toast.push(t),
    assist:{available:()=>true,scope:()=>'scope',async request(op,body){
      calls.push({op,body})
      if(op==='list')return {plugins:[{tested:true,enabled:true,manifest:{kind:'cli'},id:'cli',digest:'digest'}]}
      if(op==='ask')return result
      if(op==='grant')return {grant:'one'}
      if(op==='revoke')return {}
      throw Error('不应调用 '+op)
    }},
    close(){dialog.isConnected=false},
    modal(title,html,open){
      const fields={}
      dialog={title,html,isConnected:true,querySelector(k){return fields[k]??={querySelectorAll:()=>[fields.choice??={}]}}}
      dialog.done=open(dialog)
    }}
  const ui=assistantPanel(v,()=>{},()=>{},()=>{})
  v.actions.cliServices()
  await dialog.done
  dialog.querySelector('choice').onclick()
  return {v,ui,s,node,geometry,mesh,result,calls,toast,get dialog(){return dialog},
    confirm:()=>dialog.querySelector('#cliConfirm').onclick()}
}

test('当前工况歧义经明确外发确认，显示原孔位和网格证据，禁止执行返回的建议',async()=>{
  const h=await panel()
  h.node.cases[0].mappingIssue='H04'
  h.s.chatDraft='稍后核对材料'
  Object.assign(h.result.reference,{mapping_source:'当前工况',mapping_position:'H04',mapping:'映射有歧义，需人工复核'})
  assert.match(h.ui.controls(),/cliMapping/)
  h.v.actions.cliMapping()
  assert.match(h.dialog.html,/映射待人工复核 · 当前工况 · H04/)
  assert.ok(h.dialog.html.includes('c'.repeat(64))&&h.dialog.html.includes('d'.repeat(64)))
  assert.deepEqual(h.calls.map(c=>c.op),['list'])
  await h.confirm()
  const sent=h.calls.at(-1)
  assert.equal(sent.op,'ask')
  assert.match(sent.body.question,/映射歧义/)
  assert.equal(sent.body.confirmed,true)
  assert.equal(h.s.chatDraft,'稍后核对材料')
  assert.doesNotMatch(JSON.stringify(sent.body),/local-value|mesh_id|stepMesh/)
  assert.match(h.s.messages[1].text,/当前工况 · H04/)
  assert.match(h.s.messages[1].text,/阻断/)
  assert.doesNotMatch(JSON.stringify(h.s.messages),/local-value|transient/)
  h.v.actions.cliReference(1)
  assert.ok(h.dialog.html.includes('f'.repeat(64))&&h.dialog.html.includes('e'.repeat(64)))
  await h.v.actions.cliGrant()
  await h.v.actions.cliApply()
  assert.deepEqual(h.calls.map(c=>c.op),['list','ask'])
})

test('同名网格重划、面拓扑换版或上游新增歧义均自动撤回旧授权',async()=>{
  for(const change of [
    h=>h.mesh.input.size++,
    h=>h.geometry.stepMesh.versions[0].topology.blob_sha256='1'.repeat(64),
    h=>h.geometry.mappingIssue='待核对',
    h=>h.node.externalMesh={source:{blob_sha256:'7'.repeat(64)}},
  ]){
    const h=await panel()
    h.ui.preview('改为 8 阶')
    await h.confirm()
    await h.v.actions.cliGrant()
    change(h)
    await h.v.actions.cliApply()
    assert.deepEqual(h.calls.map(c=>c.op),['list','ask','grant','revoke'])
    assert.match(h.toast.at(-1),/旧建议失效/)
  }
})

test('外发前切换网格及返回引用错配时不追加授权',async()=>{
  const h=await panel()
  h.geometry.mappingIssue='private content'
  h.v.actions.cliMapping()
  assert.doesNotMatch(h.dialog.html,/private content/)
  h.geometry.stepMesh.versions[0].mesh_id='9'.repeat(64)
  await h.confirm()
  assert.deepEqual(h.calls.map(c=>c.op),['list'])
  h.v.actions.cliMapping()
  h.result.reference.topology_digest='1'.repeat(64)
  await h.confirm()
  assert.equal(h.s.messages.length,1)
  assert.match(h.toast.at(-1),/引用与提问来源不符/)
})

test('等待提问展示消息落盘时换网格，外发前最后一次检查仍能拦截', async t=>{
  const h=await panel()
  const sent=t.mock.method(globalThis,'fetch',()=>assert.fail('不应发送'))
  const {v}=h
  v.db=()=>({index:'ice',systems:[['ice','A']]})
  let saves=0
  Object.assign(v.session,{hasAssistant:true,projectId:'project',workspace:'workspace',async flush(){
    if (++saves===2) h.mesh.input.size++
    return true
  }})
  v.assist.request=assistantClient(v).request
  v.actions.cliMapping()
  await h.confirm()
  assert.equal(saves,2)
  assert.equal(sent.mock.callCount(),0)
  assert.match(h.toast.at(-1),/未发送/)
})
