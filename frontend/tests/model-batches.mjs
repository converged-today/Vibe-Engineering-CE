import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {modelBatches,batchChoices,verifyBatch} from '../src/v1/model-batches.js'

function example(){
  const part={type:'part',id:'part',rev:'V3',vtSnap:'T1'}
  const model={model_id:'model-'+'a'.repeat(32),analysis:'static',name:'原件.inp',
    normalized_sha256:'1'.repeat(64),input_sha256:'2'.repeat(64)}
  const source_sha256='3'.repeat(64)
  const node={id:'analysis',type:'analysis',kind:'静力分析',solver:'CalculiX',input:part.id,parent:part.id,
    rev:part.rev,vtSnap:part.vtSnap,externalMesh:{source:{blob_sha256:source_sha256},unit:'mm',name:'梁.inp'},
    externalBinding:{source_sha256,model,analysis:'static',unit:'mm'}}
  const other={...structuredClone(node),externalCase:true,name:'副本',id:'other'}
  node.cases=[{id:'default'},other]
  const view={s:{nodes:[part,node]},session:{projectId:'p'},sys:()=>'s',node:id=>view.s.nodes.find(n=>n.id===id),flowCases:n=>n.cases}
  const batch_id=crypto.randomUUID(),rows=batchChoices(view)
  const plan={batch_id,system_id:'s',project_id:'p',plan_sha256:'a'.repeat(64),solver_sha256:'b'.repeat(64),
    targets:rows.map(({scope})=>({analysis_id:node.id,case_id:scope.case_id})),
    members:rows.map(({scope})=>({scope,model,mesh_key:'c'.repeat(64),settings_sha256:'d'.repeat(64),
      request_id:'inp.'+batch_id+'.'+createHash('sha256').update(JSON.stringify([batch_id,scope])).digest('hex')}))}
  const receipt=structuredClone({...plan,revision:3,jobs:plan.members.map((m,i)=>({...model,
    ticket_id:'ticket-'+String(i).repeat(32),job_id:'job-'+String(i).repeat(32),
    submitted_at:'2026-02-03T11:11:11Z',request_id:m.request_id,status:'queued'}))})
  return {view,part,node,other,rows,plan,receipt}
}

test('AC-039 仅列出可追溯工况，未配置服务隐藏入口，副本仍需单独冻结',()=>{
  const {view,node,part,other,rows}=example()
  assert.equal(modelBatches(view).launch(),'')
  assert.deepEqual(rows.map(x=>x.scope.case_id),['default','other'])
  other.externalBinding.unit='m'
  assert.equal(batchChoices(view).length,1)
  assert.equal(rows[1].binding.unit,'mm')
  node.vtSnap='older'
  assert.equal(batchChoices(view).length,0)
  node.vtSnap=part.vtSnap
  part.readOnly=true
  assert.equal(batchChoices(view).length,0)
})

test('AC-037/041 重连核对整批和每张原票据，同一模型跨工况不得交叉',async()=>{
  const {plan,receipt}=example()
  await verifyBatch(plan,plan,'p')
  await verifyBatch(receipt,plan,'p',true)
  for(const mutate of [
    x=>{x.members[0].scope.snapshot_id='T2'},x=>{x.system_id='other'},x=>{x.project_id='other'},
    x=>{x.batch_id=crypto.randomUUID()},x=>{x.jobs.reverse()},x=>{x.jobs[0].ticket_id=x.jobs[1].ticket_id},
    x=>{x.jobs[0].job_id='job-'+'f'.repeat(32)},x=>{x.jobs[1].status='completed'},x=>{x.jobs.pop()},
    x=>{x.members[0].scope.case_id='other'},x=>{x.jobs[1].normalized_sha256='0'.repeat(64)},
    x=>{x.plan_sha256='1'.repeat(64)},x=>{x.revision++},x=>{x.jobs[1].status='ok'},
  ]){
    const result=structuredClone(receipt)
    mutate(result)
    await assert.rejects(verifyBatch(result,receipt,'p',true))
  }
})
