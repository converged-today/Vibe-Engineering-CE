// AC-027、033、037、041。仅合成工作区与票据，无真实求解器和网络。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {setImmediate} from 'node:timers/promises'
import {activeInput,addExternalCase,archivedInput,externalSubmission,checkReceipt,matchingSubmissions} from '../src/v1/external-analysis.js'
import {connectTickets} from '../src/v1/tickets.js'

const id=key=>key+'-'+'1'.repeat(32)
const model={model_id:id('model'),input_sha256:'2'.repeat(64),normalized_sha256:'3'.repeat(64),name:'试件.inp',analysis:'static'}
const job={...model,job_id:id('job'),ticket_id:id('ticket'),submitted_at:'2026-01-01T00:00:00Z',status:'queued'}
function fixture() {
  const part={id:'bracket',type:'part',name:'支架',rev:'V1',vtSnap:'snap'}
  const binding={model,analysis:'static',source_sha256:'a'.repeat(64),unit:'mm'}
  const node={id:'strength',name:'支架强度',type:'analysis',kind:'静力分析',solver:'CalculiX',input:part.id,parent:part.id,
    rev:part.rev,vtSnap:part.vtSnap,externalBinding:binding,externalMesh:{source:{blob_sha256:binding.source_sha256},unit:'mm',name:'网格.inp'}}
  const view={s:{nodes:[part,node],activeCase:{},cae:{}},uid:key=>key+crypto.randomUUID(),active:()=>({k:'cae',id:node.id}),
    sys:()=>'sys1',flowCases:n=>n.cases?.length?n.cases:[{name:'默认工况',id:'default'}],
    caeTemplate:()=>({nodes:[{id:'output'}],sets:[],scope:'original',vendor:{},mesh:'M1'}),node:key=>view.s.nodes.find(n=>n.id===key),
    session:{workspace:'test',projectId:crypto.randomUUID(),flush:async()=>true,hasModels:true,hasModelSummaries:true,hasScheduler:true}}
  const link=record=>externalSubmission(view,node,binding,()=>{},record)
  return {view,node,part,link}
}

test('只有明确确认后才登记请求，历史身份只读，恢复副本和同名对象不可冒用',async()=>{
  const {view,node,link}=fixture()
  const source=await link()
  assert.equal(node.externalSubmissions,undefined)
  await source.prepare()
  await source.prepare()
  assert.equal(node.externalSubmissions.length,1)
  const [record]=node.externalSubmissions
  const ack={...job,request_id:source.requestId}
  await source.receipt(ack)
  assert.equal(record.ticket_id,ack.ticket_id)
  const sorted=Object.fromEntries(Object.entries(record.scope).sort())
  record.scope=sorted
  const reopened=await link(record)
  await assert.rejects(reopened.prepare(),/历史确认/)
  const done={...ack,status:'completed',run_id:id('run')}
  await reopened.receipt(done)
  for(const field of ['request_id','ticket_id','job_id','run_id','model_id','input_sha256','normalized_sha256','analysis']){
    assert.throws(()=>checkReceipt(record,{...done,[field]:done[field].replace(/.$/,'9')+'0'}))
  }
  assert.equal(node.value,undefined)
  view.sys=()=>'restore1'
  await assert.rejects(link(record),/不属于/)
  view.sys=()=>'sys1'
  view.session.projectId=crypto.randomUUID()
  await assert.rejects(link(record),/不属于/)
  record.scope.project_id=view.session.projectId
  await assert.rejects(link(record),/确认范围/)
})

test('相同冻结模型只匹配当前系统、工况和版本，缺失回执不影响后续确认',async()=>{
  const {view,node,link}=fixture()
  const first=await link(),second=await link()
  await first.prepare()
  await second.prepare()
  await second.receipt({...job,request_id:second.requestId})
  const records=node.externalSubmissions
  for(const field of ['project_id','system_id','analysis_id','object_id','case_id','revision','snapshot_id',
    'unit','source_sha256','input_sha256','normalized_sha256']){
    const other=structuredClone(records[0])
    other.scope[field]='different'
    records.push(other)
  }
  const local=matchingSubmissions(view,node,node.externalBinding)
  assert.equal(local.length,2)
  assert.equal(local[0].job_id,undefined)
  assert.equal(local[1].job_id,job.job_id)
  assert.notEqual(first.requestId,second.requestId)
})

test('等待保存期间换页、切工况、换版或缺少工程标识均阻断派发',async()=>{
  for(const change of [
    ({view})=>{view.active=()=>({k:'flow'})},
    ({view})=>{view.s.activeCase.strength='other'},
    ({part})=>{part.rev='V2'},
    ({node})=>{node.externalMesh.unit='m'},
    ({node})=>{node.vtSnap='other'},
    ({view})=>{view.session.projectId=null},
  ]){
    const item=fixture(),source=await item.link()
    item.view.session.flush=async()=>{change(item);return true}
    await assert.rejects(source.prepare())
    await assert.rejects(item.link())
  }
})

async function withService(t,scheduler=true) {
  const {view,node,link}=fixture()
  const calls=[],reads=[]
  let attempts=0,updates=0
  Object.assign(view.session,{hasScheduler:scheduler})
  globalThis.window={addEventListener(){}}
  globalThis.document={getElementById:()=>null}
  t.mock.method(globalThis,'setTimeout',()=>0)
  t.mock.method(globalThis,'fetch',async(path,options)=>{
    const data=JSON.parse(options.body||'{}')
    if(options.method==='POST'){
      calls.push(data)
      if(++attempts===1)throw Error('回执丢失')
    }else reads.push(path)
    const unrelated={...job,status:'running',request_id:'other'}
    const result=path.endsWith('summaries')?{jobs:[unrelated]}:{...job,request_id:data.request_id||'other'}
    return Response.json(result,{headers:{'X-VE-Workspace':'test'}})
  })
  const confirm={disabled:false},alert={}
  const body={isConnected:true,querySelector:key=>key==='#ccx-confirm'?confirm:alert}
  Object.assign(view,{esc:String,button:k=>k,actions:{},jobRender(){},toast(){},close(){body.isConnected=false},
    modal:(_,html,setup)=>setup(body),scheduler:{refresh(){updates++}}})
  const tickets=connectTickets(view)
  await setImmediate()
  assert.ok(updates)
  const source=await link()
  tickets.confirmModel(model,()=>{},source)
  return {confirm,view,node,source,tickets,calls,reads,body}
}

test('统一调度允许排队，双击和回执丢失重送仍使用一个请求号，按模型重名不认领',async t=>{
  const {confirm,node,source,tickets,calls}=await withService(t)
  await Promise.all([confirm.onclick(),confirm.onclick()])
  assert.equal(calls.length,1)
  const record=node.externalSubmissions[0]
  assert.equal(await tickets.modelTicket(record),undefined)
  await confirm.onclick()
  assert.deepEqual(calls,[{request_id:source.requestId},{request_id:source.requestId}])
  assert.equal(record.ticket_id,job.ticket_id)
  await assert.rejects(tickets.modelTicket(record),/不匹配/)
})

test('旧服务有运行中的作业时保留单任务限制',async t=>{
  const {confirm,calls}=await withService(t,false)
  assert.equal(confirm.onclick,undefined)
  assert.deepEqual(calls,[])
})

test('复制工况仅带已应用设置与原件，重新绑定相同模型后请求仍相互独立，旧冻结输入按模型去重',async()=>{
  const {view,node,link}=fixture()
  const first=await link()
  await first.prepare()
  const copy=await addExternalCase(view,node,'横向受力',true)
  assert.equal(node.externalCaseSchema,1)
  assert.equal(activeInput(view,node),copy)
  assert.equal(copy.value,'')
  assert.equal(copy.externalBinding,undefined)
  assert.equal(copy.externalSubmissions,undefined)
  assert.deepEqual(view.s.cae[node.id],{template:{nodes:[{id:'output'}],sets:[],scope:'original'}})
  assert.notEqual(copy.externalMesh,node.externalMesh)
  assert.deepEqual(copy.externalMesh,node.externalMesh)
  await assert.rejects(link(),/不符/)
  copy.externalBinding=structuredClone(node.externalBinding)
  assert.deepEqual(matchingSubmissions(view,node,copy.externalBinding),[])
  const second=await externalSubmission(view,node,copy.externalBinding,()=>{})
  await second.prepare()
  const [a,b]=node.externalSubmissions
  assert.equal(a.scope.case_id,'default')
  assert.equal(b.scope.case_id,copy.id)
  assert.notEqual(a.request_id,b.request_id)
  assert.equal(b.archive,undefined)
  assert.deepEqual(await archivedInput(view,node,b),a.archive)
  const blank=await addExternalCase(view,node,'无材料')
  assert.equal(blank.externalMesh,undefined)
  assert.equal(blank.externalBinding,undefined)
  await assert.rejects(addExternalCase(view,node,'横向受力',true),/重复/)
  view.s=structuredClone(view.s)
  const reopened=view.node(node.id)
  assert.deepEqual(activeInput(view,reopened),blank)
  view.s.activeCase[node.id]=copy.id
  const selected=activeInput(view,reopened)
  assert.deepEqual(selected,copy)
  assert.deepEqual(matchingSubmissions(view,reopened,selected.externalBinding),[b])
  selected.historic=true
  assert.equal(activeInput(view,reopened),null)
})

test('新增工况保存失败恢复旧表示，不隐式升级单工况工程',async()=>{
  const {view,node}=fixture()
  const original=structuredClone(view.s)
  view.session.flush=async()=>false
  await assert.rejects(addExternalCase(view,node,'横向受力',true),/保存失败/)
  assert.deepEqual(view.s,original)
})

test('T1 派发后切换工况、改型、切 T2，迟到回执仅更新原始登记，不改变设计、草稿及缓存',async()=>{
  const {view,part,node}=fixture()
  Object.assign(view.s,{cadLedger:{},log:[],runs:[],jobs:[]})
  Object.assign(view,{date:()=>'2026-01-01',render(){},close(){},save:()=>true,toast:assert.fail})
  globalThis.window={VE:view}
  await import('../src/v1/trials.js')
  view.vt.init()
  const t1=await view.vt.create(part.id,'原始方案')
  assert.equal(t1.key,'V1-T1')
  assert.ok(!node.externalBinding)
  node.externalBinding=structuredClone(view.vt.entry(part.id,'V1').states[node.id].externalBinding)
  const source=await externalSubmission(view,node,node.externalBinding,()=>{})
  await source.prepare()
  const [record]=node.externalSubmissions
  const snapshot=structuredClone(view.s)
  const copied=await addExternalCase(view,node,'偏置受力',true)
  view.vt.changed(part.id)
  assert.notEqual(node.vtSnap,t1.snap)
  assert.ok(!node.externalBinding)
  assert.ok(await view.vt.checkpoint(part.id))
  const t2=await view.vt.create(part.id,'改型')
  assert.equal(t2.key,'V1-T2')
  assert.equal(activeInput(view,node).id,copied.id)
  assert.equal(activeInput(view,node).externalBinding,undefined)
  const before=structuredClone(view.s)
  const ack={...job,request_id:source.requestId,status:'completed',run_id:id('run')}
  await source.receipt(ack)
  assert.equal(record.scope.revision,t1.key)
  assert.equal(record.scope.snapshot_id,t1.snap)
  assert.equal(record.scope.case_id,'default')
  assert.equal(record.run_id,ack.run_id)
  assert.ok(!JSON.stringify(view.s.vt).includes('externalSubmissions'))
  assert.equal(snapshot.nodes[1].externalSubmissions[0].ticket_id,undefined)
  const archive=await archivedInput(view,node,record)
  assert.deepEqual(archive.binding,snapshot.nodes[1].externalBinding)
  before.nodes[1].externalSubmissions[0]=structuredClone(record)
  assert.deepEqual(view.s,before)
  record.archive.binding.unit='cm'
  await assert.rejects(archivedInput(view,node,record),/不匹配/)
  record.archive.binding.unit='mm'
  view.sys=()=>'other'
  await assert.rejects(archivedInput(view,node,record),/不属于原工程/)
})

test('等待回执期间工作区状态被替换时，拒绝给副本和原对象补写运行身份',async()=>{
  const {view,node,link}=fixture()
  const source=await link()
  await source.prepare()
  const [record]=node.externalSubmissions
  view.s=structuredClone(view.s)
  await assert.rejects(source.receipt({...job,request_id:source.requestId}),/原工程/)
  assert.equal(record.ticket_id,undefined)
  assert.equal(view.node(node.id).externalSubmissions[0].ticket_id,undefined)
})

test('实际 CAE 配置在主工况、复制与空白工况间独立，切换和重开不覆盖其他工况的求解器或参数',async()=>{
  const {view,node,part}=fixture()
  part.rev=node.rev='V1-T1'
  Object.assign(view.s,{enabled:{},runs:[],jobs:[]})
  Object.assign(view,{save(){},esc:String})
  globalThis.window={VE:view}
  await import('../src/v1/cae.js')
  const read=()=>view.freezeAnalysis(node.id)
  read()
  const settings=()=>view.s.ceData.configs[view.s.cae[node.id].key]
  const root=()=>settings().nodes.find(x=>x.id==='root').v
  root().notes='原始设置'
  const originalKey=view.s.cae[node.id].key
  const original=structuredClone(settings())
  const copied=await addExternalCase(view,node,'复制',true)
  assert.equal(read().caseId,copied.id)
  assert.notEqual(view.s.cae[node.id].key,originalKey)
  assert.equal(root().notes,'原始设置')
  root().notes='仅复制工况'
  root().solver='Abaqus'
  assert.equal(read().solver,'Abaqus')
  assert.equal(node.solver,'CalculiX')
  assert.equal(copied.solver,'Abaqus')
  const notes=id=>view.caePriorTemplate(node.id,node.vtSnap,id).nodes.find(x=>x.id==='root').v.notes
  assert.equal(notes(copied.id),'仅复制工况')
  assert.equal(notes('default'),'原始设置')
  assert.deepEqual(view.s.ceData.configs[originalKey],original)
  await addExternalCase(view,node,'空白')
  assert.equal(read().solver,'CalculiX')
  assert.equal(root().notes,'')
  view.s=structuredClone(view.s)
  view.s.activeCase[node.id]=copied.id
  assert.equal(read().solver,'Abaqus')
  assert.equal(root().notes,'仅复制工况')
  view.s.activeCase[node.id]='default'
  assert.equal(read().solver,'CalculiX')
  assert.equal(view.s.cae[node.id].key,originalKey)
  assert.deepEqual(settings(),original)
})
