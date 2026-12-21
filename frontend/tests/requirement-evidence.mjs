// 第 06 章 AC-041、055–058、061。隔离读数，不打开真实工作区。
import assert from 'node:assert/strict'
import {test} from 'node:test'

const V={esc:String,ico:()=>'',sys:()=>V.s.system,node:id=>V.s.nodes.find(n=>n.id===id),isExample:()=>false}
globalThis.window={VE:V}
await import('../src/v1/library.js')

function project(){
 const n={id:'A',name:'支架模态',type:'analysis',input:'P',parent:'P',rev:'V1',vtSnap:'G1',
  kind:'模态分析',solver:'CalculiX',value:'512.4 Hz',cases:[
   {id:'eight',name:'八孔固定',value:'512.4 Hz',rev:'V1'},
   {id:'four',name:'四孔固定',value:'486.2 Hz',rev:'V1',externalCase:true},
  ]}
 const metric={id:'mode',name:'一阶频率',unit:'Hz',mode:'下限',lo:500,scope:'第 1 阶',
  sources:n.cases.map((c,i)=>({id:'source'+i,key:'A',kind:'CAE',caseId:c.id,owner:'P',role:i?'参考':'必验'}))}
 const runs=n.cases.map((c,i)=>({
  id:i?'R4':'R8',node:'A',caseId:c.id,accepted:true,rev:'V1',vtSnap:'G1',solver:n.solver,value:c.value,
  input:{analysisId:'A',caseId:c.id,revision:'V1',object:'P',vtSnap:'G1',material:'steel',boundary:[1,2]},
 }))
 const s=V.s={system:'bracket',nodes:[{id:'engine',type:'assembly',name:'支架总成'},
  {id:'P',name:'支板',parent:'engine',type:'part',rev:'V1',vtSnap:'G1'},n,
  {id:'req',name:'安装验证',type:'req',parent:'P'},{id:'doc',name:'校核记录',type:'doc',parent:'P'}],
  lib:{req:{req:{list:[metric],desc:'安装模态'}},docs:{doc:{version:7,parent:'P',kind:'md',changes:[],
   body:'{{验证报告}}\n四孔读数 {{分析结果:A#four}}'}}},runs,jobs:[],activeCase:{A:'four'}}
 V.caseEvidence=()=>null
 return {n,s,metric,first:runs[0],second:runs[1]}
}

test('AC-055、056 多工况各自采信，参考与必验独立，阈值只比较原值',()=>{
 const {metric,s,first}=project()
 const status=()=>V.requirementStatus('req')
 const other=structuredClone(metric)
 other.sources[1].role='必验';other.lo=480
 s.lib.req.req.list.push(other)
 assert.equal(status(),'达标')
 const {rows}=V.evaluateMetric(metric)
 assert.deepEqual(rows.map(x=>[x.run.id,x.x,x.delta.toFixed(1)]),[['R8',512.4,'12.4'],['R4',486.2,'-13.8']])
 metric.sources[1].role='必验'
 assert.equal(status(),'未达标')
 assert.equal(V.evaluateMetric(other).rows[1].delta.toFixed(1),'6.2')
 assert.equal(V.evaluateMetric(other).status,'达标')
 metric.sources[1].role='参考';metric.lo=520
 assert.equal(V.evaluateMetric(metric).rows[0].delta.toFixed(1),'-7.6')
 metric.lo=512.4
 assert.equal(status(),'达标')
 first.rawValue=512.399999999
 assert.equal(status(),'未达标')
 metric.unit='kHz';metric.lo=.5124
 assert.equal(status(),'未达标')
 first.rawValue=512.4
 assert.equal(status(),'达标')
 metric.unit='mm'
 assert.equal(status(),'待验证')
 metric.unit='Hz';metric.mode='相对基线增幅';metric.hi=0
 assert.equal(status(),'待验证')
 assert.equal(V.evaluateMetric(metric).rows[0].delta,null)
 assert.deepEqual(s.jobs,[])
})

test('AC-041 切换浏览工况不改绑定，迟到、失效和删除的工况不能借用首条记录',()=>{
 const {s,n,metric,second}=project()
 s.activeCase.A='eight'
 assert.equal(V.evaluateMetric(metric).rows[1].run.id,'R4')
 for(const change of [{caseId:'eight'},{vtSnap:'G2'},{accepted:false},{rev:'V1-T2'},{trial:true},{status:'failed'},
  {input:{...second.input,caseId:'eight'}},{input:{...second.input,object:'other'}},{input:{...second.input,vtSnap:'G2'}}]){
  s.runs[1]={...second,...change}
  assert.equal(V.evaluateMetric(metric).rows[1].x,null)
 }
 s.runs[1]=second
 n.cases[1].id='different'
 assert.equal(V.evaluateMetric(metric).rows[1].x,null)
 const body=V.requirementSnapshot('doc').body
 assert.match(body,/原工况已失效/)
 assert.doesNotMatch(body,/486\.2/)
})

test('AC-057、058 可比重算相反时保留当前采信，边界变化或缺失输入只并列',()=>{
 const {s,metric,first}=project()
 const candidate={...first,id:'R9',accepted:false,value:'498.6 Hz',input:structuredClone(first.input)}
 s.runs.unshift(candidate)
 const read=()=>V.evaluateMetric(metric)
 assert.equal(read().status,'结果冲突')
 assert.equal(read().rows[0].run.id,'R8')
 assert.equal(read().rows[0].candidates[0].x,498.6)
 candidate.input.boundary=[2,1]
 assert.equal(read().status,'达标')
 assert.equal(read().rows[0].candidates[0].status,'仅并列')
 delete candidate.input
 assert.equal(read().rows[0].candidates[0].delta,null)
 assert.equal(candidate.accepted,false)
})

test('外部票据只读独立工况，未核验时不回退旧的已采信 s.runs',()=>{
 const {metric,first}=project()
 const view=()=>V.evaluateMetric(metric)
 const current={...first,id:'actual',ticket_id:'ticketA',run_id:'actual',scope:{case_id:'eight',input_sha256:'a'}}
 const evidence={value:null,unit:'Hz',run:null,reason:'服务重开后需核对'}
 V.caseEvidence=(_n,cid)=>cid==='eight'?evidence:null
 assert.equal(view().status,'待验证')
 assert.equal(view().rows[0].x,null)
 assert.equal(view().rows[1].run.id,'R4')
 assert.doesNotMatch(V.requirementSnapshot('doc').body,/512\.4|R8/)
 Object.assign(evidence,{value:500,unit:'Hz',run:current,reason:'已采信'})
 assert.equal(view().status,'达标')
 evidence.candidates=[{value:498.6,unit:'Hz',run:{...current,id:'second',accepted:false},comparable:true}]
 assert.equal(view().status,'结果冲突')
 evidence.candidates[0].run.scope={case_id:'eight',input_sha256:'b'}
 assert.equal(view().status,'达标')
 current.caseId='four'
 assert.equal(view().status,'待验证')
})

test('AC-061 固定快照引用实际证据，跨指标去重，超过十条旧记录也不丢失',()=>{
 const {s,metric,n,first}=project()
 s.runs.unshift(...Array.from({length:14},(_,i)=>({id:'unrelated'+i,node:'other',accepted:true})))
 first.rawValue=499.99999991
 s.lib.req.req.list.push({...structuredClone(metric),id:'m2',lo:490})
 const locked=V.requirementSnapshot('doc')
 assert.deepEqual(locked.evidence.runs.map(r=>r.id),['R8','R4'])
 assert.equal(locked.evidence.readings[0].runIndex,locked.evidence.readings[2].runIndex)
 assert.equal(locked.evidence.readings[0].x,499.99999991)
 assert.equal(locked.evidence.requirements[0].metrics[0].rule.lo,500)
 assert.match(locked.body,/499\.99999991 Hz · 未达标/)
 assert.match(locked.body,/四孔读数.*R4 · 486\.2 Hz/)
 assert.doesNotMatch(locked.body,/unrelated/)
 first.input.material='changed';metric.lo=600;n.rev='V2'
 assert.notEqual(V.requirementSnapshot('doc').body,locked.body)
 assert.equal(locked.evidence.runs[0].input.material,'steel')
 assert.equal(locked.evidence.requirements[0].metrics[0].rule.lo,500)
 Object.assign(s.lib.docs.doc,{locked:true},locked)
 V.s=JSON.parse(JSON.stringify(s))
 assert.deepEqual(V.requirementSnapshot('doc'),locked)
})
