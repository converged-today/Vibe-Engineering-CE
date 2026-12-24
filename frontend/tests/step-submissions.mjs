import test from 'node:test'
import assert from 'node:assert/strict'
import {setImmediate} from 'node:timers/promises'
import {stepCaseView,comparisonScope,copyMeshCase} from '../src/v1/step-cases.js'
import {verifyConnectorModel} from '../src/v1/mechanics-state.js'
import {connectTickets} from '../src/v1/tickets.js'

const hash=k=>k.repeat(64)
const version=(key='a')=>({mesh_id:hash(key),mesh:{blob_sha256:hash('c')},topology:{blob_sha256:hash('d')},settings:{order:1}})
const frozen=(kind,v)=>({model_id:kind+'-'+hash('b'),mesh_id:v.mesh_id,candidate_sha256:hash('c'),input_sha256:hash('d')})
const modal=v=>({analysis:'frequency',name:'模态',model_id:'model-'+'a'.repeat(32),mesh_id:v.mesh_id,
  normalized_sha256:hash('a'),input_sha256:hash('b'),nodes:12,elements:4,modes:1})
const contact=v=>({...frozen('contact',v),master_face:1,slave_face:2,guide_x_faces:[1],guide_y_faces:[2],force_n:20})
function ticket(kind,model,link){
  const job={...model,analysis:kind,request_id:link.requestId,ticket_id:'ticket-'+'a'.repeat(32),
    job_id:'job-'+'b'.repeat(32),run_id:'run-'+'c'.repeat(32),submitted_at:'2026-01-01',status:'completed'}
  if(kind==='frequency')delete job.mesh_id
  return job
}
function fixture(){
  const v=version(),record={source:{blob_sha256:hash('e')},selected:0,versions:[v]}
  const node={id:'part',name:'同一零件',rev:'V2',meshCaseId:'A',meshStrategyId:'S1',stepMesh:record}
  const data={nodes:[node],projectId:'project',snaps:[structuredClone(node)]}
  let id=0
  const view={s:data,node:key=>view.s.nodes.find(n=>n.id===key),sys:()=>view.system,system:'system',
    session:{workspace:'test',projectId:'local',hasModels:true,hasScheduler:true,flush:async()=>true},
    save(){},open(){},uid:k=>k+(++id),toast(msg){view.message=msg},
    tickets:{confirmMechanics(...args){view.link=args.at(-1)},confirmModel(...args){view.link=args.at(-1)},
      confirmContact(...args){view.link=args.at(-1)},
      async stepHistory(matches,active){
        const result=[]
        for(const item of view.jobs)if(await matches(item)&&active())result.push(item)
        return result
      }}}
  const scoped=()=>stepCaseView(view,node,record,record.versions[record.selected]).tickets
  return {view,v,record,node,scoped}
}

for(const kind of ['frequency','contact','assembly','friction','spatial','multifriction','gap']){
  test('AC-041 '+kind+' 的回执与读取均绑定原系统、工况、方案、网格及冻结输入',async()=>{
    const {view,v,record,node,scoped}=fixture()
    const model=kind==='frequency'?modal(v):kind==='contact'?contact(v):frozen(kind,v)
    const tickets=scoped()
    if(kind==='frequency')await tickets.confirmModel(model,()=>{})
    else if(kind==='contact')await tickets.confirmContact(model,()=>{})
    else await tickets.confirmMechanics(kind,model,()=>{})
    const {link}=view
    assert.ok(link)
    const job=ticket(kind,model,link)
    view.jobs=[job,{...job,request_id:'legacy'},{...job,input_sha256:hash('6')},
      {...job,model_id:'other'},kind==='frequency'?{...job,normalized_sha256:hash('7')}:{...job,mesh_id:hash('8')}]
    await link.prepare()
    await assert.rejects(link.receipt(view.jobs[2]),/不匹配/)
    assert.deepEqual(await tickets.stepHistory(),[job])
    for(const [owner,key] of [[view,'system'],[node,'meshCaseId'],[node,'meshStrategyId'],[node,'vtSnap'],
      [record.source,'blob_sha256'],[v.mesh,'blob_sha256'],[v.topology,'blob_sha256']]){
      const prev=owner[key]
      owner[key]='other'
      await assert.rejects(link.prepare(),/变化/)
      assert.deepEqual(await scoped().stepHistory(),[])
      owner[key]=prev
    }
    record.versions.push(version('f'))
    record.selected=1
    const before=structuredClone(view.s)
    await link.receipt(job)
    assert.deepEqual(view.s,before)
    assert.deepEqual(await scoped().stepHistory(),[])
    record.selected=0
    assert.deepEqual(await scoped().stepHistory(),[job])
  })
}

test('静力确认期间新增连接器或模态支承时，明确指出冲突并阻止派发',async()=>{
  const {view,v,scoped}=fixture()
  v.statics={young_mpa:200000}
  await scoped().confirmMechanics('statics',frozen('statics',v),()=>{})
  const {link}=view
  await link.prepare()
  v.connectors=[{enabled:true}]
  await assert.rejects(link.prepare(),/连接器/)
  assert.throws(()=>link.sending(),/连接器/)
  delete v.connectors
  v.support={ids:[1]}
  await assert.rejects(link.prepare(),/模态支承/)
  delete v.support
  v.statics.young_mpa=100000
  await assert.rejects(link.prepare(),/变化/)
})

function connector(kind,v){
  const clamp=kind==='clamp'
  const item={mesh_id:v.mesh_id,id:'bolt',enabled:true,type:'bolt',behavior:'RBE2',head:1,nut:2,
    preload:clamp,...clamp?{force:800}:{}}
  const inactive={...item,id:'off',enabled:false}
  v.connectors=[item,inactive]
  v[kind]={mesh_id:v.mesh_id,candidate_sha256:hash('c'),force_n:[0,0,-3]}
  return {...frozen(kind,v),settings:{...v[kind],confirmed:true,connectors:structuredClone(v.connectors)},
    nodes:12,elements:4,equations:18,auxiliary_nodes:clamp?9:8,spring_elements:6,
    active:[{id:item.id,selection_sha256:hash('a'),faces:[1,2],side_count:2,node_count:6}],
    links:[{id:item.id,first:[1,2,3],second:[4,5,6],stiffness:[1,2,3,4,5,6],spring_nodes:[15,16,17,18,19,20]}],
    ...clamp?{lock_nodes:{bolt:21}}:{}}
}
for(const kind of ['joint','clamp']){
  test('AC-027、041 '+kind+' 保留停用配置，检查选区、方程、弹簧和预紧，改动后禁止沿用确认',async()=>{
    const {view,node,v,scoped}=fixture(),model=connector(kind,v)
    const origin=structuredClone(node)
    const copy=await copyMeshCase(view,node,'新方案',true,async()=>0,()=>true)
    assert.deepEqual(copy.stepMesh.versions[0].connectors,v.connectors)
    copy.stepMesh.versions[0].connectors[0].enabled=false
    assert.deepEqual(node,origin)
    const checks=[m=>m.settings.connectors.pop(),m=>m.active[0].faces.reverse(),m=>m.active[0].node_count++,
      m=>m.links[0].id='other',m=>m.equations++,m=>m.spring_elements++,m=>m.links[0].spring_nodes[0]=17]
    if(kind==='clamp')checks.push(m=>delete m.lock_nodes.bolt)
    for(const change of checks){
      const other=structuredClone(model)
      change(other)
      assert.throws(()=>verifyConnectorModel(kind,v,other),/连接器/)
    }
    await scoped().confirmMechanics(kind,model,()=>{})
    await view.link.prepare()
    const job=ticket(kind,model,view.link)
    view.jobs=[job]
    assert.deepEqual(await scoped().stepHistory(),[job])
    v.connectors[1].enabled=true
    await assert.rejects(view.link.prepare(),/变化/)
    assert.deepEqual(await scoped().stepHistory(),[])
    await view.link.receipt(job)
    assert.equal(v.connectors[1].enabled,true)
  })
}
test('AC-041 收敛比较只接收同工况和同方案的另一档网格，错版或已改条件拒绝',async()=>{
  const {view,node,v,record,scoped}=fixture()
  const run=async mesh=>{
    const model=frozen('gap',mesh)
    await scoped().confirmMechanics('gap',model,()=>{})
    return ticket('gap',model,view.link)
  }
  const first=await run(v)
  const fine=version('e')
  record.versions.push(fine)
  record.selected=1
  const second=await run(fine)
  node.meshStrategyId='other'
  const other=await run(fine)
  node.meshStrategyId='S1'
  const matches=await comparisonScope(view,first)
  assert.equal(await matches(second),true)
  assert.equal(await matches(other),false)
  fine.gap={mesh_id:fine.mesh_id}
  assert.equal(await matches(second),false)
  view.system='other'
  await assert.rejects(matches(first),/变化/)
})

test('AC-027 分布耦合接地销逐项核验自由度与轴向、扭转弹簧单位',()=>{
  const {v}=fixture(),model=connector('joint',v)
  const pin={id:'pin',mesh_id:v.mesh_id,enabled:true,type:'pin',behavior:'RBE3',interaction:'ground',
    faces:[7],axial:'spring',stiffness:2000,rotation:'spring',torsion:3}
  v.connectors=[pin]
  model.settings.connectors=structuredClone(v.connectors)
  Object.assign(model,{equations:6,spring_elements:2,auxiliary_nodes:2,
    active:[{id:'pin',faces:[7],side_count:2,node_count:4,selection_sha256:hash('e')}],
    links:[{id:'pin',first:[],second:[1,2,3,4],stiffness:[null,null,2,null,null,3000],spring_nodes:[13,14]}]})
  verifyConnectorModel('joint',v,model)
  model.links[0].stiffness[5]=3
  assert.throws(()=>verifyConnectorModel('joint',v,model),/弹簧/)
  model.links[0].stiffness[5]=3000
  model.links[0].first=[5]
  assert.throws(()=>verifyConnectorModel('joint',v,model),/连接器/)
})

async function mockTickets(t,kind){
  const ctx=fixture(),{view,v}=ctx,posts=[],records=[]
  const model=kind==='frequency'?modal(v):kind==='contact'?contact(v):{...connector(kind,v),bodies:[1,2],pairs:[]}
  Object.assign(view.session,{hasContact:true,hasJobSummaries:true,hasModelSummaries:true,
    hasMechanicsV2:true,hasMechanicsV3:true})
  globalThis.window={addEventListener(){}}
  globalThis.document={getElementById:()=>null}
  t.after(()=>{delete globalThis.window;delete globalThis.document})
  t.mock.method(globalThis,'setTimeout',()=>0)
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    assert.equal(options.headers['X-VE-Workspace'],'test')
    const list=kind==='frequency'?'/model-job-summaries':'/'+kind+'/job-summaries'
    let data={jobs:url.endsWith(list)?records:[]}
    if(options.method==='POST'){
      const {request_id}=JSON.parse(options.body)
      posts.push({url,request_id})
      data=ticket(kind,model,{requestId:request_id})
      if(kind==='frequency')data.frequencies_hz=[123]
      if(['joint','clamp'].includes(kind))Object.assign(data,{kind,model})
      const old=records.find(r=>r.request_id===request_id)
      if(!old)records.push(data)
      if(posts.length===1)throw Error('回执丢失')
      await ctx.reply?.()
    }
    return Response.json(data,{headers:{'X-VE-Workspace':'test'}})
  })
  Object.assign(view,{actions:{},jobRender(){},button:k=>k,esc:String,close(){view.body.isConnected=false},
    modal(title,html,setup){
      const go={disabled:false},alert={}
      view.body={go,html,alert,isConnected:true,querySelector:k=>k==='#ccx-confirm'?go:alert}
      setup(view.body)
    }})
  view.tickets=connectTickets(view)
  await setImmediate()
  const open=async frozen=>{
    const api=ctx.scoped()
    if(kind==='frequency')await api.confirmModel(frozen,()=>{})
    else if(kind==='contact')await api.confirmContact(frozen,()=>{})
    else await api.confirmMechanics(kind,frozen,()=>{})
    return view.body
  }
  return Object.assign(ctx,{posts,model,open,records})
}
for(const kind of ['frequency','contact','joint','clamp']){
  test('AC-041 '+kind+' 仅确认后派发，回执丢失后重开复用原请求和模型，主动重算换号',async t=>{
    const {view,open,scoped,model,posts,records}=await mockTickets(t,kind)
    const first=await open(model)
    assert.match(first.html,/工况 A · 方案 S1/)
    assert.equal(posts.length,0)
    await Promise.all([first.go.onclick(),first.go.onclick()])
    assert.equal(posts.length,1)
    assert.match(first.alert.textContent,/回执丢失/)
    view.close()
    const second=await open(kind==='frequency'?{...model,model_id:'model-'+'c'.repeat(32)}:model)
    assert.match(second.html,/重送原请求/)
    await second.go.onclick()
    assert.deepEqual(posts[0],posts[1])
    assert.equal(records.length,1)
    assert.equal(second.isConnected,false)
    const rows=await scoped().stepHistory()
    assert.equal(rows.length,1)
    assert.equal(rows[0].ticket,records[0].ticket_id)
    view.system='copy'
    await assert.rejects(rows[0].open(),/变化/)
    assert.deepEqual(await scoped().stepHistory(),[])
    view.system='system'
    const third=await open(model)
    await third.go.onclick()
    assert.notEqual(posts[2].request_id,posts[0].request_id)
    assert.equal(records.length,2)
    await view.actions.modelRerun(records[0].job_id)
    assert.match(view.message,/原分析/)
    assert.equal(posts.length,3)
  })
}
test('AC-041 等待落盘期间切换工况不发请求，等待回执期间改方案不打开新方案作业面板',async t=>{
  const ctx=await mockTickets(t,'frequency')
  const {node,view,open,model,posts}=ctx
  const dialog=await open(model)
  view.session.flush=async()=>{node.meshCaseId='changed';return true}
  await dialog.go.onclick()
  assert.equal(posts.length,0)
  assert.match(dialog.alert.textContent,/变化/)
  view.session.flush=async()=>true
  const again=await open(model)
  await again.go.onclick()
  ctx.reply=()=>{node.meshStrategyId='S2'}
  await again.go.onclick()
  assert.equal(posts.length,2)
  assert.deepEqual(posts[0],posts[1])
  assert.equal(view.jobsShown,undefined)
  assert.deepEqual(await ctx.scoped().stepHistory(),[])
})
