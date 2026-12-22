// 第 06 章 AC-059/061。合成装配位置、材料记录与分析工况。
import assert from 'node:assert/strict'
import test from 'node:test'
import {massLedger,registerMass,massReport} from '../src/v1/mass-ledger.js'
const V={node:id=>V.s.nodes.find(n=>n.id===id),isExample:()=>false,esc:String,ico:()=>''}
globalThis.window={VE:V}
await import('../src/v1/library.js')

function setup(){
 const metric={id:'weight',name:'总成质量',lo:23.10,mode:'上限',unit:'kg',
  sources:[{id:'mass',kind:'CAD',key:'engine',owner:'engine',role:'必验'}]}
 const s=V.s={nodes:[
  {type:'assembly',id:'engine',name:'总成',rev:'V1',mass:1},
  {type:'assembly',id:'kit',parent:'engine',name:'支架组',rev:'V2',mass:5},
  {type:'part',name:'支架',code:'T',id:'left',parent:'kit',rev:'V3',mass:21.54},
  {type:'part',name:'支架',code:'T',id:'right',parent:'kit',rev:'V3'},
  {type:'part',name:'备用',id:'spare',parent:'kit',standalone:true,mass:2},
  {type:'analysis',name:'校核',id:'A',parent:'kit',input:'right',rev:'V3',cases:[{id:'a'},{id:'b'}]},
  {type:'analysis',name:'校核',id:'B',parent:'kit',input:'right',rev:'V3'},
  {type:'req',name:'设计要求',id:'R',parent:'engine'},
  {type:'doc',name:'报告',id:'D',parent:'engine'},
 ],lib:{req:{R:{list:[metric]}},docs:{D:{kind:'md',version:1,parent:'engine',body:'{{验证报告}}'}}}}
 delete V.vt
 return {s,metric,ledger:()=>massLedger(V,'engine'),snapshot:()=>V.requirementSnapshot('D')}
}
const steel={material:'合金',source:'质量表 Q1',volume_mm3:200000,density_kg_m3:7090}

test('重复编号的不同实例独立登记，缺密度时设计质量不可判定，附加质量只用于对应工况',()=>{
 const {ledger,s,metric,snapshot}=setup()
 assert.equal(ledger().kg,null)
 assert.equal(ledger().knownKg,21.54)
 assert.equal(ledger().rows.length,2)
 assert.equal(ledger().analyses.length,3)
 assert.equal(V.requirementStatus('R'),'待验证')
 const entry=ledger(),{density_kg_m3,...missing}=steel
 registerMass(V,entry,entry.rows[1],missing)
 const next=ledger()
 assert.match(next.rows[1].reason,/密度/)
 assert.match(snapshot().body,/数据不全/)
 assert.equal(V.evaluateMetric(metric).rows[0].x,null)
 const before=JSON.stringify(s.nodes)
 registerMass(V,next,next.analyses[1],{extra_kg:4,source:'工况 b 补偿'})
 assert.equal(JSON.stringify(s.nodes),before)
 assert.deepEqual(ledger().analyses.map(r=>r.extra_kg),[undefined,4,undefined])
 const partial=ledger()
 registerMass(V,partial,partial.rows[1],steel)
 const report=snapshot()
 assert.equal(V.requirementStatus('R'),'达标')
 assert.equal(ledger().kg,22.958)
 assert.equal(report.evidence.readings[0].ledger.kg,22.958)
 for(const message of ['22.958 kg','1.418 kg','7090 kg/m³','质量表 Q1','集中质量 4 kg','工况 b 补偿'])
  assert.ok(report.body.includes(message),message)
 V.node('right').rev='V4'
 assert.equal(ledger().kg,null)
 assert.equal(ledger().analyses.length,0)
 assert.equal(report.evidence.readings[0].ledger.rows[1].kg,1.418)
 V.node('right').rev='V3'
 V.node('A').inputVersion=3
 assert.equal(ledger().analyses[1].extra_kg,undefined)
 assert.equal(ledger().kg,22.958)
 V.node('right').parent='engine'
 assert.equal(ledger().kg,null)
})

test('单件看当前版，总成只计采用版，缺失、未存版和历史登记不借用别的读数',()=>{
 const {ledger}=setup()
 const part={adopted:'V1',active:'V3'}
 const designs={V1:{key:'V1',snap:'s1',mass:1},V3:{key:'V3',snap:'s3',mass:5}}
 V.vt={part:id=>id==='right'?part:null,current:(id,k)=>id==='right'?designs[k]:undefined}
 assert.equal(ledger().kg,22.54)
 assert.equal(massLedger(V,'right').kg,5)
 designs.V3.dirty=true
 assert.equal(massLedger(V,'right').kg,null)
 assert.equal(ledger().kg,22.54)
 part.adopted='V2'
 assert.equal(ledger().kg,null)
 part.adopted='V1'
 delete designs.V1.mass
 const current=ledger()
 registerMass(V,current,current.rows[1],steel)
 assert.equal(ledger().kg,22.958)
 designs.V1.snap='s4'
 assert.equal(ledger().kg,null)
 assert.throws(()=>registerMass(V,current,current.rows[1],steel),/已变化/)
})

test('材料记录拒绝非正值，空装配和缺件不补零，十进制边界不因浮点相加判超限',()=>{
 const {s,metric,ledger}=setup()
 const entry=ledger()
 for(const density_kg_m3 of [0,-1,NaN,Infinity])assert.throws(()=>registerMass(V,entry,entry.rows[1],{...steel,density_kg_m3}))
 V.node('left').mass=.1
 V.node('right').mass=.2
 metric.lo=.3
 assert.equal(V.evaluateMetric(metric).status,'达标')
 assert.equal(ledger().kg,.3)
 s.nodes.push({id:'empty',name:'缺件',type:'assembly',parent:'engine',mass:5})
 assert.equal(ledger().kg,null)
 assert.match(massReport(ledger()).join(' '),/缺少装配成员/)
 assert.equal(massLedger(V,'empty').knownKg,null)
})
