import assert from 'node:assert/strict'
import {test} from 'node:test'

const V = {
  esc: String,
  ico: () => '',
  node: key => V.s.nodes.find(n => n.id === key),
  isExample: () => Boolean(V.s.systemKey),
}
globalThis.window = {VE:V}
await import('../src/v1/parts.js')
await import('../src/v1/catalog.js')
await import('../src/v1/library.js')

function bracket() {
  const s = V.s = V.projectCatalog.seed(['A','P','支架','SYS-A','blank',0,'user'])
  for (const suffix of ['1','2']) {
    const parent='part'+suffix
    s.nodes.push({id:parent,name:'支板',parent:'engine',type:'part',rev:'V1'})
    s.nodes.push({id:'analysis'+suffix,name:'强度校核',parent,input:parent,type:'analysis',kind:'静力分析',rev:'V1',value:''})
  }
  s.nodes.push({id:'req',name:'支板强度',type:'req',parent:'part1',rev:'V1'})
  s.nodes.push({id:'doc',name:'校核说明',type:'doc',parent:'part1',rev:'D1'})
  s.lib.req={req:{desc:'校核载荷',list:[{id:'m',name:'应力',mode:'上限',lo:150,unit:'MPa',sources:[
    {id:'source',kind:'CAE',key:'analysis1',role:'必验',owner:'part1'},
  ]}]}}
  s.lib.docs={doc:{parent:'part1',kind:'md',version:1,changes:[],body:'{{当前设计}} / {{分析结果:analysis1}}'}}
  return s
}

function render(kind,id) {
  const panel={querySelector:()=>({})}
  V[kind](panel,id)
  return panel.innerHTML
}

test('同名零件的引用只读取所属系统、装配位置和已采信运行', () => {
  const first=bracket()
  assert.notEqual(V.objectLabel(V.node('part1')),V.objectLabel(V.node('part2')))
  assert.notEqual(V.objectLabel(V.node('analysis1')),V.objectLabel(V.node('analysis2')))
  assert.equal(V.requirementStatus('req'),'待验证')
  assert.match(render('docs','doc'),/暂无正式读数/)
  assert.doesNotMatch(render('req','req'),/气缸体|620 Hz|<td>0 MPa/)
  const analysis=V.node('analysis1')
  analysis.value='135 MPa'
  const run={id:'R1',node:analysis.id,rev:'V1',accepted:true,value:analysis.value,input:{object:'part2'}}
  first.runs.push(run)
  assert.equal(V.requirementStatus('req'),'待验证')
  run.input.object='part1'
  assert.equal(V.requirementStatus('req'),'达标')
  assert.match(render('docs','doc'),/R1 · 135 MPa/)
  assert.doesNotMatch(render('docs','doc'),/气缸体|620 Hz/)
  const saved=JSON.stringify(first)
  bracket()
  assert.equal(V.requirementStatus('req'),'待验证')
  assert.doesNotMatch(render('docs','doc'),/135 MPa/)
  V.s=JSON.parse(saved)
  assert.equal(V.requirementStatus('req'),'达标')
  V.node('analysis1').input='part2'
  assert.equal(V.requirementStatus('req'),'待验证')
  assert.match(render('docs','doc'),/分析引用失效/)
})

test('草稿、候选、过期及其他工况的结果均不得用于判定', () => {
  const s=bracket(),analysis=V.node('analysis1')
  analysis.value='170 MPa'
  analysis.cases=[{id:'pressure'}]
  const run={id:'R2',node:analysis.id,rev:'V1',accepted:true,value:analysis.value,caseId:'pressure'}
  for (const change of [{trial:true},{accepted:false},{rev:'V2'},{caseId:'other'},{input:{trial:true}},{input:{revision:'V2'}},{input:{caseId:'other'}}]) {
    s.runs=[{...run,...change}]
    assert.equal(V.requirementStatus('req'),'待验证')
    assert.doesNotMatch(render('docs','doc'),/170 MPa/)
  }
  s.runs=[run]
  assert.equal(V.requirementStatus('req'),'未达标')
  s.lib.req.req.list[0].sources[0].role='参考'
  assert.equal(V.requirementStatus('req'),'待绑定')
  assert.deepEqual(s.jobs,[])
})

test('缺少设计质量时不补零，恢复示例的原始判据保持独立', () => {
  const s=bracket(),m=s.lib.req.req.list[0]
  Object.assign(m,{unit:'kg',lo:5,sources:[{id:'mass',key:'part1',kind:'CAD',owner:'part1',role:'必验'}]})
  V.node('part2').mass=2
  assert.equal(V.requirementStatus('req'),'待验证')
  V.node('part1').mass=6
  assert.equal(V.requirementStatus('req'),'未达标')
  const db=V.projectCatalog.create()
  V.s=db.states.ice
  assert.equal(V.requirementStatus('req1'),'达标')
  V.s=V.projectCatalog.seed(db.systems[1])
  assert.equal(V.requirementStatus('capModalReq'),'达标')
  assert.match(render('req','capModalReq'),/\+12\.4/)
  const rule=V.s.lib.req.capModalReq.list[0]
  rule.sources[1].role='必验'
  assert.equal(V.requirementStatus('capModalReq'),'未达标')
  assert.match(render('req','capModalReq'),/-13\.8/)
  rule.sources[1].role='参考'
  rule.lo=520
  assert.equal(V.requirementStatus('capModalReq'),'未达标')
  assert.match(render('req','capModalReq'),/-7\.6/)
  rule.lo=512.4
  assert.equal(V.requirementStatus('capModalReq'),'达标')
  rule.lo=512.4000001
  assert.equal(V.requirementStatus('capModalReq'),'未达标')
  assert.deepEqual(V.s.jobs,[])
})
