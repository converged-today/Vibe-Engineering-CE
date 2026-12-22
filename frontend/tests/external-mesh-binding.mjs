import {test} from 'node:test'
import {sampleOptions} from './bundle/sample-input.js'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {parseExternalMesh} from '../src/v1/external-mesh-check.js'
import {prepareExternal,verifyExternalModel} from '../src/v1/external-mesh-deck.js'

const barOptions=sampleOptions('external-bar.inp')
const barTest=(title,fn)=>test(title,barOptions,fn)
const bar=barOptions.skip?null:readFileSync(new URL('../../examples/personal-v1/external-bar.inp',import.meta.url),'utf8')
const tet='*NODE\n11,0,0,0\n22,2,0,0\n33,0,3,0\n44,0,0,4\n*ELEMENT,TYPE=C3D4,ELSET=BODY\n9,11,22,33,44\n'
const sha=text=>createHash('sha256').update(text).digest('hex')
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-9,a+' ≠ '+b)
function setup(text=bar,unit='mm') {
  const mesh=parseExternalMesh(Buffer.from(text),unit)
  const base={schema:1,source_sha256:sha(text),unit,elset:'BODY',young_mpa:200000,poisson:0,fixed:'NSET:FIXED'}
  const statics={...base,analysis:'static',load:'SURFACE:TIP',force_n:[10000,-400,0]}
  const modal={...base,analysis:'frequency',density_kg_m3:8000,modes:2}
  return {mesh,statics,modal,solve:patch=>prepareExternal(mesh,{...statics,...patch}),
    modes:patch=>prepareExternal(mesh,{...modal,...patch})}
}
const loads=deck=>deck.content.split('*CLOAD\n')[1].split('*')[0].trim().split('\n').map(l=>l.split(',').map(Number))

test('C3D4 各单元侧按实际连接解析，三角面选区保留源节点和单元号',async()=>{
  const faces=[[11,22,33],[11,22,44],[22,33,44],[11,33,44]]
  for (const [i,nodes] of faces.entries()) {
    const opposite=[11,22,33,44].find(n=>!nodes.includes(n))
    const {solve}=setup(tet+'*SURFACE,NAME=FIX\nBODY,S'+(i+1)+'\n*NSET,NSET=TIP\n'+opposite)
    const deck=await solve({fixed:'SURFACE:FIX',load:'NSET:TIP'})
    assert.deepEqual([...deck.support.faces],['9,S'+(i+1)])
    assert.deepEqual([...deck.support.weights.keys()].sort(),nodes)
    close(deck.support.total,[3,4,Math.sqrt(61),6][i])
    assert.equal(deck.dofs,9)
    assert.deepEqual(loads(deck),[[opposite,1,10000],[opposite,2,-400]])
  }
})

barTest('自带拉杆的节点集与表面集均守恒，载荷只分配到实际端面',async()=>{
  const {mesh,solve}=setup()
  const report=structuredClone(mesh.report)
  for (const load of ['NSET:END','SURFACE:TIP']) {
    const deck=await solve({load})
    assert.equal(deck.dofs,24)
    assert.equal(deck.applied.faces.size,load==='NSET:END'?0:10)
    const sum=[0,0,0],seen=new Set()
    for (const [n,dof,f] of loads(deck)) {
      assert.equal(mesh.nodes.get(n).xyz[0],100)
      close(f,[1250,-50][dof-1])
      sum[dof-1]+=f
      seen.add(n+','+dof)
    }
    assert.equal(seen.size,16)
    sum.forEach((f,i)=>close(f,[10000,-400,0][i]))
  }
  assert.deepEqual(mesh.report,report)
  assert.equal(mesh.report.mapped,false)
  assert.equal(mesh.report.bound,false)
})

barTest('不同面积单元面按面积积分，共用节点汇总后只写一次',async()=>{
  // 第一个三角形面积 50/3，第二个 25/2，分配比例 4:3。
  const {solve}=setup(bar+'\n*SURFACE,NAME=PAIR\n273,S1\n276,S1')
  const deck=await solve({load:'SURFACE:PAIR',force_n:[0,0,-210]})
  const expected=new Map([[1011,-40],[1067,-40],[1023,-70],[1037,-30],[1079,-30]])
  for (const [n,dof,f] of loads(deck)) {
    assert.equal(dof,3)
    close(f,expected.get(n))
    expected.delete(n)
  }
  assert.equal(expected.size,0)
})

test('单位换算和剩余自由度相互隔离',async()=>{
  for (const [unit,k] of [['mm',1],['cm',10],['m',1000]]) {
    const {modes,mesh}=setup(tet+'*NSET,NSET=FIXED\n11,22,33',unit)
    const deck=await modes()
    assert.ok(deck.content.includes('44,0,0,'+4*k+'\n'))
    assert.match(deck.content,/\*DENSITY\n8e-9\n/)
    assert.match(deck.content,/\*FREQUENCY\n2\n/)
    assert.doesNotMatch(deck.content,/\*CLOAD|\*STATIC/)
    assert.deepEqual(mesh.nodes.get(44).xyz,[0,0,4])
    await assert.rejects(modes({modes:3}),/阶数/)
    await assert.rejects(modes({unit:unit==='mm'?'cm':'mm'}),/单位/)
  }
})

barTest('自带拉杆静力与模态密度及阶数相互隔离',async()=>{
  const {solve,modes}=setup()
  assert.doesNotMatch((await solve()).content,/\*DENSITY|\*FREQUENCY/)
  for (const density_kg_m3 of [undefined,0,-1,NaN,Infinity,'8000']) await assert.rejects(modes({density_kg_m3}),/密度/)
  for (const n of [0,1.1,25,'2']) await assert.rejects(modes({modes:n}),/阶数/)
})

barTest('非法物性、缺漏分量、错选集合、部分赋材、内部面和重叠约束在冻结前拒绝',async()=>{
  const {solve}=setup(bar+'\n*ELSET,ELSET=PART\n273\n*SURFACE,NAME=DOUBLE\nPART,S1\n273,S1'+
    '\n*SURFACE,NAME=INTERNAL\n1,S2\n*NSET,NSET=LINE\n11,111,211')
  for (const patch of [{young_mpa:0},{young_mpa:NaN},{poisson:-1},{poisson:.5},{poisson:'0'}])
    await assert.rejects(solve(patch),/弹性模量/)
  for (const force_n of [[0,0,0],[1,2],[0,1,NaN],null]) await assert.rejects(solve({force_n}),/分量/)
  for (const elset of ['PART','MISSING','FIXED','']) await assert.rejects(solve({elset}),/覆盖/)
  for (const load of ['','ELSET:BODY','NSET:BAD']) await assert.rejects(solve({load}),/节点集/)
  await assert.rejects(solve({load:'SURFACE:DOUBLE'}),/重复引用/)
  await assert.rejects(solve({load:'SURFACE:INTERNAL'}),/内部面/)
  await assert.rejects(solve({fixed:'NSET:LINE'}),/支承不足/)
  await assert.rejects(solve({fixed:'NSET:END'}),/重叠/)
  await assert.rejects(solve({analysis:'dynamic'}),/分析/)
})

test('独立实体必须分别支承，孤立节点不得进入求解输入',async()=>{
  const solid=tet+'*NSET,NSET=FIXED\n11,22,33\n'
  await assert.rejects(setup(solid+'*NODE\n55,0,0,10').modes(),/孤立节点/)
  const second='*NODE\n55,0,0,10\n66,2,0,10\n77,0,3,10\n88,0,0,14\n*ELEMENT,TYPE=C3D4,ELSET=BODY\n10,55,66,77,88'
  await assert.rejects(setup(solid+second).modes(),/支承不足/)
})

barTest('原件换版和等值集合改名各自改变输入摘要，原始注释不透传',async()=>{
  const text=bar+'\n*NSET,NSET=OTHER\n11,23,37,41,53,67,79,83'
  const {solve}=setup(text)
  const versions=[await solve(),await solve({fixed:'NSET:OTHER'}),await setup(text+'\n** different revision').solve()]
  assert.equal(new Set(versions.map(d=>d.input)).size,3)
  assert.equal(new Set(versions.map(d=>d.content.split('*NODE\n')[1])).size,1)
  for (const deck of versions) {
    assert.equal(sha(deck.content),deck.input)
    assert.doesNotMatch(deck.content,/different revision|External bar mesh/)
  }
  await assert.rejects(solve({source_sha256:'wrong'}),/原件/)
})

barTest('禁止任意外部卡片和缺失集合成员，摘要有误时不能重建',async()=>{
  for (const line of ['*INCLUDE,INPUT=x.inp','*STEP','*MATERIAL,NAME=X','*CLOAD\n11,1,100',
    '*SURFACE,NAME=X\n999,S1','*NSET,NSET=X\n999','*ELSET,ELSET=X\n999']) {
    const {mesh,solve}=setup(bar+'\n'+line)
    assert.ok(mesh.report.errors>0)
    await assert.rejects(solve(),/原件/)
  }
})

barTest('冻结回执须匹配模型名称、原文摘要、网格、分析类型、阶数和支承',async()=>{
  const {mesh,statics,modal}=setup()
  for (const spec of [statics,modal]) {
    const deck=await prepareExternal(mesh,spec)
    const model={model_id:'model-'+'a'.repeat(32),name:deck.name,input_sha256:deck.input,
      normalized_sha256:'b'.repeat(64),nodes:88,elements:300,element_types:['C3D4'],
      analysis:spec.analysis,modes:spec.modes??0,constrained_dofs:24}
    verifyExternalModel(deck,mesh,spec,model)
    for (const patch of [{model_id:'bad'},{name:'other'},{input_sha256:'0'.repeat(64)},
      {normalized_sha256:''},{nodes:89},{elements:299},{element_types:['C3D8']},
      {analysis:spec===modal?'static':'frequency'},{modes:3},{constrained_dofs:21}])
      assert.throws(()=>verifyExternalModel(deck,mesh,spec,{...model,...patch}),/冻结模型/)
  }
})

barTest('AC-052 仅显式请求节点应力的静力模型加入输出卡，保留旧输入',async()=>{
  const {solve,modes}=setup()
  const legacy=await solve({}),stress=await solve({stress:true})
  assert.equal(stress.content,legacy.content.replace('*END STEP','*EL FILE\nS\n*END STEP'))
  assert.notEqual(stress.input,legacy.input)
  await assert.rejects(solve({stress:'true'}),/应力输出/)
  await assert.rejects(modes({stress:true}),/应力输出/)
})
