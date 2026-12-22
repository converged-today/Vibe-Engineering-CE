// 第 06 章 AC-041、052、055–058、061。合成同一外部网格、两个工况和三张票据，经过真实核对和报告逻辑。
import assert from 'node:assert/strict'
import test from 'node:test'
import {externalSubmission} from '../src/v1/external-analysis.js'
import {caseEvidence,reviewCase} from '../src/v1/external-evidence.js'

const V={node:id=>V.s.nodes.find(n=>n.id===id),isExample:()=>false,esc:String,ico:()=>'',
 session:{projectId:'isolated-project',flush:async()=>true},sys:()=>'bracket',active:()=>({k:'cae',id:'A'}),
 flowCases:n=>n.cases,caseEvidence:(...args)=>caseEvidence(V,...args)}
globalThis.window={VE:V}
await import('../src/v1/library.js')

async function setup(){
 const sha='a'.repeat(64)
 const model={model_id:'model-'+'a'.repeat(32),analysis:'static',input_sha256:'b'.repeat(64),normalized_sha256:'c'.repeat(64)}
 const target={externalMesh:{source:{blob_sha256:sha},unit:'mm',name:'支架.inp'},
  externalBinding:{model,unit:'mm',analysis:'static',stress:true,source_sha256:sha}}
 const node={id:'A',name:'顶板强度',type:'analysis',kind:'静力分析',rev:'V1',vtSnap:'G1',parent:'P',input:'P',
  solver:'CalculiX',...target,cases:[{id:'eight',name:'八孔',rev:'V1'},
   {id:'four',name:'四孔',rev:'V1',externalCase:true,...structuredClone(target)}]}
 const source={key:node.id,kind:'CAE',owner:'P',role:'必验'}
 const stress={id:'strength',name:'强度',mode:'上限',unit:'MPa',lo:200,
  sources:[{...source,id:'s4',caseId:'four',field:'mises'},{...source,id:'s8',caseId:'eight',field:'mises'}]}
 const movement={id:'movement',name:'最大位移',mode:'上限',unit:'mm',lo:0.1,
  sources:[{...source,id:'u4',caseId:'four'},{...source,id:'u8',caseId:'eight'}]}
 const docs={doc:{kind:'md',version:1,parent:'P',body:'{{验证报告}}\n四孔应力 {{分析结果:A#four#mises}}\n八孔位移 {{分析结果:A#eight}}'}}
 V.s={nodes:[{id:'engine',type:'assembly',name:'支架总成'},{id:'P',name:'顶板',type:'part',parent:'engine',rev:'V1',vtSnap:'G1'},
  node,{id:'req',type:'req',name:'校核',parent:'P'},{id:'doc',type:'doc',name:'报告',parent:'P'}],
  activeCase:{A:'eight'},lib:{docs,req:{req:{desc:'应力与位移',list:[stress,movement]}}},jobs:[],runs:[]}
 const jobs=[]
 async function submit(index,max_displacement,max_mises){
  V.s.activeCase.A=node.cases[index].id
  const binding=(index?node.cases[index]:node).externalBinding
  const request=await externalSubmission(V,node,binding,()=>{})
  await request.prepare()
  const digit=String(jobs.length+1),key=digit.repeat(32),frd=digit.repeat(64)
  const finished_at='2026-12-21T00:00:0'+digit+'Z',extraction_id='extract-'+key
  const job={...model,status:'completed',job_id:'job-'+key,run_id:'run-'+key,ticket_id:'ticket-'+key,
   request_id:request.requestId,extraction_id,exit_code:0,finished_at,solver_sha256:sha,
   extractions:[{status:'completed',extraction_id,finished_at}],max_displacement,reaction_force:[0,0,10],
   outputs_sha256:{'mod.dat':sha,'mod.frd':frd,'ccx.log':sha},
   stress:{source:'mod.frd',frd_sha256:frd,region:'all_nodes',averaging:'ccx_nodal_components',max_mises,
    components:[max_mises,0,0,0,0,0],node_id:44,normalized_node_id:4,element_ids:[9],normalized_element_ids:[1]}}
  if(jobs.length)job.previous_job_id=jobs.at(-1).job_id
  await request.receipt(job)
  jobs.push(job)
 }
 const review=()=>reviewCase(V,node,()=>true,async ref=>jobs.find(j=>j.request_id===ref.request_id))
 await submit(0,0.4,115.5)
 await review()
 await submit(1,0.015,198.5)
 await submit(1,0.02,240.25)
 const decision=await review()
 return {node,jobs,stress,movement,decision,review,docs,snapshot:()=>V.requirementSnapshot('doc')}
}

test('同一外部静力工况的应力、位移按各自量纲判定和冲突，替换与其他工况隔离',async()=>{
 const {jobs,stress,movement,decision,node}=await setup()
 const rows=metric=>V.evaluateMetric(metric).rows.map(r=>[r.x,r.u,r.status,r.run.id,r.candidates.map(c=>c.x)])
 assert.deepEqual(rows(stress),[[198.5,'MPa','结果冲突',jobs[1].run_id,[240.25]],[115.5,'MPa','达标',jobs[0].run_id,[]]])
 assert.deepEqual(rows(movement),[[.015,'mm','达标',jobs[1].run_id,[.02]],[.4,'mm','未达标',jobs[0].run_id,[]]])
 assert.equal(V.evaluateMetric({...stress,unit:'Pa',lo:200000000}).rows[0].value,198500000)
 assert.equal(V.evaluateMetric({...stress,unit:'mm'}).rows[0].status,'单位待核对')
 assert.equal(V.evaluateMetric({...movement,unit:'MPa'}).rows[0].status,'单位待核对')
 assert.equal(V.caseEvidence(node,'four',1,'mises').run,null)
 await decision.decide(decision.items[1],'复核四孔节点分量与原件')
 assert.deepEqual(rows(stress),[[240.25,'MPa','未达标',jobs[2].run_id,[]],[115.5,'MPa','达标',jobs[0].run_id,[]]])
 assert.deepEqual(rows(movement),[[.02,'mm','达标',jobs[2].run_id,[]],[.4,'mm','未达标',jobs[0].run_id,[]]])
 assert.deepEqual(V.s.jobs,[])
})

test('静力共享运行只保存原始字段与 FRD，锁定后重排、重选和重开均保留两种指标原值',async()=>{
 const {jobs,snapshot,decision,docs}=await setup()
 const fixed=snapshot(),{runs,readings}=fixed.evidence
 assert.equal(runs.length,3)
 for(const job of jobs){
  const run=runs.find(r=>r.id===job.run_id)
  assert.equal(run.max_displacement,job.max_displacement)
  assert.deepEqual(run.stress,job.stress)
  assert.equal(run.outputs_sha256['mod.frd'],job.stress.frd_sha256)
  assert.equal(run.ticket_id,job.ticket_id)
  for(const k of ['field','unit','value','quantity'])assert.equal(Object.hasOwn(run,k),false,k)
 }
 assert.deepEqual(readings.map(r=>[r.field,r.x,r.u,runs[r.runIndex].id]),[
  ['mises',198.5,'MPa',jobs[1].run_id],['mises',115.5,'MPa',jobs[0].run_id],
  [undefined,.015,'mm',jobs[1].run_id],[undefined,.4,'mm',jobs[0].run_id],
  ['mises',198.5,'MPa',jobs[1].run_id],[undefined,.4,'mm',jobs[0].run_id]])
 for(const i of [0,2])assert.equal(runs[readings[i].candidates[0].runIndex].id,jobs[2].run_id)
 for(const token of ['全模型节点 Mises 峰值 198.5 MPa','原节点 44','相邻单元 9','平均','非积分点峰值','0.015 mm',jobs[1].stress.frd_sha256])
  assert.ok(fixed.body.includes(token),token)
 V.s.lib.req.req.list.reverse()
 const reverse=snapshot().evidence.runs
 for(const run of runs)assert.deepEqual(reverse.find(r=>r.id===run.id),run)
 await decision.decide(decision.items[1],'核对四孔运行')
 assert.notEqual(snapshot().body,fixed.body)
 Object.assign(docs.doc,structuredClone(fixed),{locked:true})
 V.s=structuredClone(V.s)
 assert.deepEqual(snapshot(),fixed)
})

test('原 FRD、区域、平均方法或分量变化时不借用另一工况和候选，固定证据不变',async()=>{
 const {jobs,review,snapshot,stress,movement}=await setup()
 const accepted=jobs[1],stored=structuredClone(accepted.stress),fixed=snapshot()
 for(const patch of [{frd_sha256:jobs[0].stress.frd_sha256},{averaging:'integration_points'},{region:'surface'},
    {components:[0,0,0,0,0,0]}]){
  accepted.stress={...stored,...patch}
  assert.equal((await review()).warnings.length,1)
  for(const m of [stress,movement]){
   const {rows}=V.evaluateMetric(m)
   assert.equal(rows[0].x,null)
   assert.equal(rows[0].status,'待验证')
   assert.equal(rows[1].run.id,jobs[0].run_id)
  }
 }
 const saved=fixed.evidence.runs.find(r=>r.id===accepted.run_id)
 assert.deepEqual(saved.stress,stored)
})
