// 第 05、06 章 AC-041、055–058。合成输入与票据，不启动求解。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {externalSubmission} from '../src/v1/external-analysis.js'
import {caseEvidence,reviewCase} from '../src/v1/external-evidence.js'

function fixture(rev='V1',analysis='static'){
  const source='a'.repeat(64)
  const model={analysis,model_id:'model-'+'c'.repeat(32),input_sha256:'b'.repeat(64),normalized_sha256:'c'.repeat(64)}
  const externalBinding={analysis,source_sha256:source,unit:'mm',model}
  const externalMesh={name:'网格.inp',unit:'mm',source:{blob_sha256:source}}
  const part={id:'part',type:'part',rev,vtSnap:'v1',name:'安装板'}
  const other={id:'four',name:'四孔',rev,externalCase:true,externalMesh,externalBinding:structuredClone(externalBinding)}
  const n={id:'a',name:'安装板验证',rev,vtSnap:'v1',parent:'part',input:'part',type:'analysis',
    kind:analysis==='static'?'静力分析':'模态分析',solver:'CalculiX',externalBinding,externalMesh,
    cases:[{id:'eight',name:'八孔',rev},other]}
  const jobs=[]
  const view={s:{nodes:[part,n],activeCase:{a:'eight'}},session:{projectId:'p',flush:async()=>true},
    active:()=>({id:n.id,k:'cae'}),sys:()=>'system',node:id=>view.s.nodes.find(n=>n.id===id),flowCases:n=>n.cases}
  const read=async ref=>jobs.find(j=>j.request_id===ref.request_id)
  async function submit(value=0.04){
    const target=view.s.activeCase.a==='eight'?n:other
    const link=await externalSubmission(view,n,target.externalBinding,()=>{})
    await link.prepare()
    const id=kind=>kind+'-'+String(jobs.length+1).padStart(32,'0')
    const finished_at='2026-12-21T00:00:00Z',extraction_id=id('extract')
    const job={...model,job_id:id('job'),request_id:link.requestId,run_id:id('run'),ticket_id:id('ticket'),
      extraction_id,extractions:[{extraction_id,finished_at,status:'completed'}],finished_at,
      outputs_sha256:{'mod.dat':source,'mod.frd':source,'ccx.log':source},solver_sha256:source,exit_code:0,
      status:'completed',previous_job_id:jobs.at(-1)?.job_id||null,max_displacement:value,reaction_force:[0,1,0],
      modes:2,frequencies_hz:[value,900]}
    await link.receipt(job)
    jobs.push(job)
    return job
  }
  return {view,n,part,submit,review:(load=read)=>reviewCase(view,n,()=>true,load),
    value:(id='eight')=>caseEvidence(view,n,id),read}
}

test('同一冻结模型的两个工况独立核验，读取只用本次复核的原值，重开须再验',async()=>{
  const {view,n,submit,review,value}=fixture('V2','frequency')
  const a=await submit(513)
  assert.equal(value().run,null)
  await review()
  assert.equal(value().value,513)
  assert.equal(value().unit,'Hz')
  view.s.activeCase.a='four'
  const b=await submit(486)
  assert.equal(b.previous_job_id,a.job_id)
  assert.equal(value('four').run,null)
  await review()
  assert.equal(value('four').run.id,b.run_id)
  assert.equal(value().run.id,a.run_id)
  const other=n.cases[1]
  n.cases[1]=structuredClone(other)
  assert.equal(value('four').run,null)
  await review()
  assert.equal(value('four').run.history.length,1)
  view.sys=()=>'new'
  assert.equal(value().run,null)
  assert.equal(value('four').run,null)
})

test('同工况重试不能覆盖首份，须复核原件与替换理由，旧报告保留',async()=>{
  const {submit,review,value}=fixture()
  await submit()
  await review()
  const snapshot=value().run
  const retry=await submit(.08)
  assert.equal(value().value,.04)
  const result=await review()
  assert.equal(value().run.id,snapshot.id)
  assert.equal(value().candidates[0].run.id,retry.run_id)
  await assert.rejects(result.decide(result.items[1],'  '),/理由/)
  retry.max_displacement=.09
  await assert.rejects(result.decide(result.items[1],'复核后选用'),/变化/)
  retry.max_displacement=.08
  await result.decide(result.items[1],'复核后选用')
  assert.equal(value().value,.08)
  assert.equal(value().run.history.length,2)
  assert.equal(value().run.reason,'复核后选用')
  assert.equal(snapshot.history.length,1)
  assert.equal(snapshot.value,'0.04 mm')
  assert.deepEqual(value().candidates,[])
  retry.status='failed'
  const bad=await review()
  assert.equal(bad.warnings.length,1)
  assert.equal(value().run,null)
})

test('试算与历史不可采信，输入切换和版本变化拒绝沿用原读数',async()=>{
  const {view,n,review,submit,value}=fixture('V1-T1')
  await submit()
  const result=await review()
  assert.equal(result.canUse,false)
  await assert.rejects(result.decide(result.items[0],'手工'),/正式工况/)
  assert.equal(value().run,null)
  view.active=()=>({id:n.id,k:'cae',vtLook:true})
  await assert.rejects(review(),/可编辑/)
  const f=fixture()
  await f.submit()
  await assert.rejects(f.review(async ref=>{f.view.s.activeCase.a='four';return f.read(ref)}),/变化|不符/)
  f.view.s.activeCase.a='eight'
  await f.review()
  f.view.flowInputIssue=()=> '上游已更新'
  assert.equal(f.value().run,null)
  f.view.flowInputIssue=()=> ''
  f.part.rev='V2'
  assert.equal(f.value().run,null)
})

test('失败保存撤销采信，重试可再核对，篡改决定与原件拒绝显示',async()=>{
  const {view,n,review,submit,value}=fixture()
  await submit()
  view.session.flush=async()=>false
  await assert.rejects(review(),/保存失败/)
  const ref=n.externalSubmissions[0]
  assert.equal(ref.decisions,undefined)
  view.session.flush=async()=>true
  await review()
  ref.decisions[0].proof.value=7
  assert.equal(value().run,null)
  assert.equal((await review()).selected,undefined)
  delete ref.archive
  assert.equal((await review()).warnings.length,1)
  assert.equal(value().run,null)
})

test('不能跨票据拼接，不完整的提取、缺失输出、浮点异常和报告子项不得使用',async()=>{
  for(const patch of [{request_id:'other'},{extractions:[]},{outputs_sha256:{}},{exit_code:1},
    {normalized_sha256:'x'},{solver_sha256:null},{pending_extraction:{}},{max_displacement:NaN},
    {reaction_force:[]},{report_plan_sha256:'c'.repeat(64)},{ticket_id:'ticket-'+'2'.repeat(32)}]){
    const {review,submit,value}=fixture()
    Object.assign(await submit(),patch)
    assert.equal((await review()).warnings.length,1)
    assert.equal(value().run,null)
  }
})
