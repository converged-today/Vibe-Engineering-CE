// 第 04、12 章 AC-052，正式票据形状的合成记录，无本机服务。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {staticComparison} from '../src/v1/statics-comparison.js'
import {sample,part} from './statics-fixture.js'

async function fixture(){
  const node=part()
  const view={s:{nodes:[node],systemKey:'sys'},session:{workspace:'local',projectId:'project'},
    node:id=>view.s.nodes.find(row=>row.id===id)}
  const [{job:a},second]=await Promise.all([sample(view,node,1),sample(view,node,2)])
  const jobs=[structuredClone(a),second.job],reads=[]
  const reply=structuredClone(second)
  view.tickets={staticJobs:async()=>jobs,staticField:async(...ids)=>{reads.push(ids);return reply}}
  return {view,node,jobs,reads,reply,a,b:second.job,open:()=>staticComparison(view,a,()=>true)}
}

test('核对原工况而非当前激活版，用户选择后才读第二张票据和原始场',async()=>{
  const {view,node,jobs,reads,reply,b,open}=await fixture()
  const other=part()
  other.meshCaseId='other'
  const copy=await sample(view,other,3)
  const foreign=await sample({...view,s:{systemKey:'elsewhere'}},node,4)
  const strategy=await sample(view,{...other,meshCaseId:node.meshCaseId,meshStrategyId:'copy'},5)
  jobs.push(copy.job,foreign.job,strategy.job)
  const pair=await open()
  assert.equal(pair.scope.index,0)
  assert.equal(node.stepMesh.selected,1)
  assert.deepEqual(pair.choices,[b])
  await assert.rejects(pair.read(copy.job.run_id),/请选择/)
  assert.deepEqual(reads,[])
  assert.deepEqual(await pair.read(b.run_id),reply)
  assert.deepEqual(reads,[[b.job_id,b.run_id]])
})

test('旧请求缺失、身份复用、求解器与模型不符均不作为候选',async()=>{
  for(const key of ['ticket_id','run_id','job_id','request_id']){
    const {a,b,open}=await fixture()
    b[key]=a[key]
    await assert.rejects(open(),/重复身份/)
  }
  for(const change of [j=>j.request_id='legacy',j=>j.model.settings.poisson=.2,
    j=>j.solver_sha256='0'.repeat(64),j=>j.status='incomplete',j=>delete j.outputs_sha256['mod.dat']]){
    const {b,open}=await fixture()
    change(b)
    assert.deepEqual((await open()).choices,[])
  }
  const {jobs,open}=await fixture()
  jobs[0].ticket_id='ticket-'+'0'.repeat(32)
  await assert.rejects(open(),/原票据/)
})

test('读取前后逐项锁定票据、输入、FRD、提取号和极值，拒绝串用',async()=>{
  for(const change of [j=>j.ticket_id='ticket-'+'0'.repeat(32),j=>j.request_id='other',
    j=>j.input_sha256='a'.repeat(64),j=>j.extraction_id='extract-'+'c'.repeat(32),
    j=>j.results.max_mises_mpa=99,j=>j.outputs_sha256['mod.dat']='a'.repeat(64),j=>j.model.nodes++,
    (_,f)=>f.frd_sha256='a'.repeat(64)]){
    const {open,b,reply}=await fixture(),pair=await open()
    change(reply.job,reply.field)
    await assert.rejects(pair.read(b.run_id),/原票据|FRD/)
  }
})

test('工况、工程、系统和来源发生变化，拒绝迟到的第二次读取',async()=>{
  for(const change of [(v,n)=>n.stepMesh.versions[0].statics.loads[0].force_n[0]++,
    (v,n)=>n.stepMesh.source.blob_sha256='a'.repeat(64),v=>v.session.projectId='other',
    v=>v.s.systemKey='other',v=>v.s={...v.s},(v,n)=>n.meshCaseId='copy']){
    const {open,view,node,b}=await fixture(),pair=await open()
    const result=pair.read(b.run_id)
    change(view,node)
    await assert.rejects(result,/已变化/)
  }
})

test('各场原值分别校验，FRD 内容损坏、张量或面号不符不接受',async()=>{
  const {registerHooks}=await import('node:module')
  // 仅为 Node 补齐 Vite 在运行时解析的 TypeScript 后缀。
  const hook=registerHooks({resolve(id,ctx,next){return next(id==='./step-geometry'?id+'.ts':id,ctx)}})
  try{
    const {readField}=await import('../src/v1/statics-field.js')
    const {view,node,reply}=await fixture()
    const a=await sample(view,node,1),b=reply
    const first=readField(a.job,a.field),second=readField(b.job,b.field)
    assert.equal(first.valuesOf('U')[3],.01)
    assert.equal(second.valuesOf('U')[3],.02)
    assert.equal(first.valuesOf('Sxx')[3],1)
    assert.equal(second.valuesOf('Sxx')[3],2)
    assert.throws(()=>readField(a.job,b.field))
    for(const change of [f=>f.stress_mpa[3][0]++,f=>f.displacement_mm[3][2]++,
      f=>f.triangle_faces[1]=3,f=>f.displacement_mm.pop()]){
      const field=structuredClone(b.field)
      change(field)
      assert.throws(()=>readField(b.job,field))
    }
  }finally{hook.deregister()}
})
