import test from 'node:test'
import assert from 'node:assert/strict'
import {copyMeshCase,guardMesh,meshTemplate,staticCaseView} from '../src/v1/step-cases.js'

function fixture(){
  const v={mesh_id:'M',mesh:{blob_sha256:'mesh'},topology:{blob_sha256:'faces'},
    settings:{order:'2'},statics:{mesh_id:'M',loads:[{n:1}],confirmed:true},
    connectors:[{id:'bolt',enabled:true}],support:{mesh_id:'M',ids:[],sets:[]},
    contact:{mesh_id:'M',pairs:[{face:12,confirmed:true}]},run_id:'stale',results:[9]}
  const node={id:'part',name:'原件',rev:'V1',parent:'engine',type:'part',standalone:true,stepMesh:{
    source:{blob_sha256:'step'},versions:[{mesh_id:'old'},v],selected:1}}
  const state={nodes:[node],systemKey:'system',projectId:'project'}
  let i=0
  const view={s:state,session:{workspace:'test',projectId:'test-project',flush:async()=>true},
    save(){},uid:k=>k+(i++),node:id=>state.nodes.find(n=>n.id===id),
    open(...args){view.opened=args},toast(msg){view.warning=msg},
    tickets:{staticJobs:async()=>view.jobs,confirmMechanics(...args){view.dialog=args}}}
  return {view,state,node,v}
}
function staticFixture(){
  // 工况复制覆盖所有条件。确认独立静力时须清除接触并停用连接器。
  const ctx=fixture()
  delete ctx.v.contact
  ctx.v.connectors[0].enabled=false
  return ctx
}
function copy(view,node,name,strategy=false,verify=async(_,r)=>r.selected){
  return copyMeshCase(view,node,name,strategy,verify,()=>true)
}
const scope=(view,n)=>staticCaseView(view,n,n.stepMesh,n.stepMesh.versions[n.stepMesh.selected])
const model={mesh_id:'M',model_id:'static-id',input_sha256:'input',candidate_sha256:'candidate'}
test('AC-027 复制仅带本版条件和原件引用，工况独立、同工况方案独立，不触发求解',async()=>{
  const {view,node,v}=fixture(),before=structuredClone(node)
  const c=await copy(view,node,'副本')
  const t=await copy(view,c,'方案',true)
  assert.notEqual(c.meshCaseId,node.id)
  assert.equal(t.meshCaseId,c.meshCaseId)
  assert.notEqual(t.meshStrategyId,c.meshStrategyId)
  assert.equal(t.meshStrategyOf,c.id)
  assert.equal(t.stepMesh.versions.length,1)
  const [x]=t.stepMesh.versions
  assert.equal(x.mesh_id,v.mesh_id)
  assert.equal(x.run_id,undefined)
  assert.equal(x.results,undefined)
  assert.deepEqual(x.contact.pairs,[{face:12}])
  assert.deepEqual(x.statics,{mesh_id:'M',loads:[{n:1}]})
  x.statics.loads[0].n=44
  x.connectors[0].enabled=false
  assert.deepEqual(node,before)
  assert.equal(c.stepMesh.versions[0].statics.loads[0].n,1)
  assert.equal(view.dialog,undefined)
  assert.deepEqual(view.opened,['stepMesh',t.id])
})
test('AC-027 错版、原件缺失、异步切换或落盘失败均不得创建副本',async()=>{
  const {view,node,v}=fixture()
  v.support.mesh_id='other'
  assert.throws(()=>meshTemplate(node),/不属于/)
  v.support.mesh_id='M'
  await assert.rejects(copy(view,node,'副本',true,async()=>-1),/缺少/)
  await assert.rejects(copy(view,node,'副本',true,async()=>{v.statics.loads[0].n=7;return 1}),/变化/)
  view.session.flush=async()=>false
  await assert.rejects(copy(view,node,'副本'),/保存失败/)
  assert.equal(view.s.nodes.length,1)
  assert.equal(view.opened,undefined)
  assert.equal(view.dialog,undefined)
})
test('AC-041 相同网格、冻结输入和工况的不同方案按原身份读取，拒绝缺项与错配',async()=>{
  const {view,node}=staticFixture()
  const alternate=await copy(view,node,'方案',true)
  const first=scope(view,node),second=scope(view,alternate)
  await first.tickets.confirmMechanics('statics',model,()=>{})
  const link=view.dialog[3]
  assert.match(link.summary,/工况 part/)
  assert.match(link.requestId,/^step\..{36}\.[a-f0-9]{64}$/)
  await link.prepare()
  const job={...model,model,request_id:link.requestId,job_id:'job',ticket_id:'ticket',run_id:'run'}
  await link.receipt(job)
  await assert.rejects(link.receipt({...job,model_id:'other'}),/不匹配/)
  view.jobs=[job,{...job,request_id:'legacy'},{...job,input_sha256:'other'},{...job,run_id:null}]
  assert.deepEqual(await first.tickets.staticJobs('M'),[job])
  assert.deepEqual(await second.tickets.staticJobs('M'),[])
  const restored=scope(view,structuredClone(node))
  await assert.rejects(restored.tickets.staticJobs('M'),/变化/)
  alternate.meshStrategyId='changed'
  await assert.rejects(second.tickets.staticJobs('M'),/变化/)
})
test('AC-041 切换版本、工况或工作区后确认失效，迟到回执不写入当前草稿或工程快照',async()=>{
  for(const change of [({node})=>node.stepMesh.selected=0,({node})=>node.meshCaseId='other',
    ({view})=>view.session.workspace='elsewhere',({v})=>v.topology.blob_sha256='other',
    ({view})=>view.s={...view.s}]){
    const ctx=staticFixture(),{view,node,v}=ctx,initial=structuredClone(node)
    const active=guardMesh(view,node,node.stepMesh,v)
    const first=scope(view,node)
    await first.tickets.confirmMechanics('statics',model,()=>{})
    const link=view.dialog[3]
    await link.prepare()
    change(ctx)
    const changed=structuredClone(view.s)
    assert.equal(active(),false)
    await assert.rejects(link.prepare(),/变化/)
    await link.receipt({...model,request_id:link.requestId,job_id:'job',ticket_id:'ticket'})
    assert.deepEqual(view.s,changed)
    assert.equal(initial.stepMesh.selected,1)
  }
})

test('AC-041 同项目的自建系统即使节点、网格和冻结输入相同，也不能串用运行',async()=>{
  const {view,node}=staticFixture()
  delete view.s.systemKey
  let system='own-one'
  view.sys=()=>system
  const first=scope(view,node)
  await first.tickets.confirmMechanics('statics',model,()=>{})
  const link=view.dialog[3]
  await link.prepare()
  const job={...model,model,request_id:link.requestId,job_id:'job',ticket_id:'ticket',run_id:'run'}
  view.jobs=[job]
  system='own-two'
  await link.receipt(job)
  await assert.rejects(first.tickets.staticJobs('M'),/变化/)
  assert.deepEqual(await scope(view,node).tickets.staticJobs('M'),[])
  system='own-one'
  assert.deepEqual(await scope(view,node).tickets.staticJobs('M'),[job])
})
