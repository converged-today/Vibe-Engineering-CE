import {test} from 'node:test'
import {sampleOptions} from './bundle/sample-input.js'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {readFileSync} from 'node:fs'
import {parseExternalMesh} from '../src/v1/external-mesh-check.js'
import {prepareExternal,verifyExternalModel} from '../src/v1/external-mesh-deck.js'

const fixture=name=>readFileSync(new URL('../../examples/personal-v1/'+name+'.inp',import.meta.url),'utf8')
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,a+' ≠ '+b)
const material=(elset,young_mpa=200000)=>({elset,young_mpa,poisson:0})
const left=material('LEFT'),right=material('RIGHT',100000)
const dual=[left,right]
const loads=deck=>deck.content.split('*CLOAD\n')[1].split('*')[0].trim().split('\n').map(s=>s.split(',').map(Number))
function setup(text,materials=dual,unit='mm') {
  const mesh=parseExternalMesh(Buffer.from(text),unit)
  assert.equal(mesh.report.errors,0,JSON.stringify(mesh.report.issues))
  const common={schema:2,source_sha256:createHash('sha256').update(text).digest('hex'),unit,fixed:'NSET:FIXED'}
  const statics={...common,analysis:'static',materials,load:'SURFACE:TIP',force_n:[10000,0,0]}
  const modal={...common,analysis:'frequency',modes:3,
    materials:materials.map((m,i)=>({...m,density_kg_m3:i?2700:8000}))}
  return {mesh,statics,modal,solve:patch=>prepareExternal(mesh,{...statics,...patch}),
    modes:patch=>prepareExternal(mesh,{...modal,...patch})}
}

test('C3D8 六个单元侧方向与原编号，按梯形重心复核面力和力矩',async()=>{
  const shape='*NODE\n11,0,0,0\n12,4,0,0\n13,2,2,0\n14,0,2,0\n15,0,0,2\n16,4,0,2\n17,2,2,2\n18,0,2,2\n'+
    '*ELEMENT,TYPE=C3D8,ELSET=H\n1234,11,12,13,14,15,16,17,18\n'
  const faces=[[11,12,13,14],[15,16,17,18],[11,12,16,15],[12,13,17,16],[13,14,18,17],[14,11,15,18]]
  for (const [i,ids] of faces.entries()) {
    const opposite=[2,1,5,6,3,4][i]
    const {mesh,solve}=setup(shape+'*SURFACE,NAME=FIX\nH,S'+opposite+'\n*SURFACE,NAME=TIP\n1234,S'+(i+1),[material('H')])
    const deck=await solve({fixed:'SURFACE:FIX',force_n:[0,0,-90]})
    assert.deepEqual([...deck.applied.weights.keys()],ids)
    assert.deepEqual([...deck.support.weights.keys()],faces[opposite-1])
    assert.equal(deck.dofs,12)
    close(deck.applied.total,[6,6,8,4*Math.SQRT2,4,4][i])
    if (i!==1) continue
    // 梯形底长 4，顶长 2，高 2。形心坐标为 (14/9,8/9)，等分四点会产生错误的力矩。
    let force=0,mx=0,my=0
    for (const [n,d,f] of loads(deck)) {
      const [x,y]=mesh.nodes.get(n).xyz
      assert.equal(d,3)
      close(f,y?-20:-25)
      force+=f
      mx+=y*f
      my-=x*f
    }
    close(force,-90)
    close(mx,-80)
    close(my,140)
  }
})

test('C3D10 四面各六节点固定，均布面力只加载该面的三个中点，角点不能与支承重叠',async()=>{
  const tet='*NODE\n1,0,0,0\n2,2,0,0\n3,0,2,0\n4,0,0,2\n5,1,0,0\n6,1,1,0\n7,0,1,0\n8,0,0,1\n9,1,0,1\n10,0,1,1\n'+
    '*ELEMENT,TYPE=C3D10,ELSET=SOLID\n45,1,2,3,4,5,6,7,8,9,10\n'
  const faces=[[1,2,3,5,6,7],[1,2,4,5,9,8],[2,3,4,6,10,9],[1,3,4,7,10,8]]
  for (const [i,ids] of faces.entries()) {
    const fixed=Array.from({length:10},(_,j)=>j+1).filter(n=>!ids.includes(n))
    const {solve,modes}=setup(tet+'*SURFACE,NAME=TIP\nSOLID,S'+(i+1)+'\n*NSET,NSET=FIXED\n'+fixed+
      '\n*NSET,NSET=CONFLICT\n'+fixed+','+ids[0],[material('SOLID')],'cm')
    const support=await modes({fixed:'SURFACE:TIP'})
    assert.equal(support.dofs,18)
    assert.deepEqual([...support.support.weights.keys()],ids)
    close(support.support.total,i===2?200*Math.sqrt(3):200)
    const deck=await solve({force_n:[30,-12,0]})
    assert.deepEqual(loads(deck).map(([n,d,f])=>[n,d,Math.round(f)]),ids.slice(3).flatMap(n=>[[n,1,10],[n,2,-4]]))
    await assert.rejects(solve({fixed:'NSET:CONFLICT'}),/重叠/)
  }
})

test('不同命名单元集也必须完全覆盖且无交集，内部面和重复展开拒绝',sampleOptions('external-dual.inp'),async()=>{
  const extra='\n*ELSET,ELSET=PART\n5,6,7,8,9\n*ELSET,ELSET=ALL,GENERATE\n1,10\n'+
    '*SURFACE,NAME=INNER\n5,S2\n*ELSET,ELSET=TAIL\n10\n*SURFACE,NAME=TWICE\n10,S2\nTAIL,S2'
  const {solve,modes,modal}=setup(fixture('external-dual')+extra)
  await assert.rejects(solve({materials:[left,material('PART')]}),/重叠 · 单元 5/)
  await assert.rejects(solve({materials:[right]}),/遗漏单元 1/)
  await assert.rejects(solve({materials:[left,left]}),/重叠/)
  await assert.rejects(solve({materials:[left,{...right,poisson:0.5}]}),/RIGHT.*泊松比/)
  await assert.rejects(solve({materials:[left,{...right,young_mpa:0}]}),/RIGHT.*弹性模量/)
  await assert.rejects(solve({materials:Array(65).fill(left)}),/64/)
  await assert.rejects(solve({materials:[]}),/覆盖/)
  await assert.rejects(solve({load:'SURFACE:INNER'}),/内部面/)
  await assert.rejects(solve({load:'SURFACE:TWICE'}),/重复引用/)
  await assert.rejects(solve({elset:'ALL'}),/绑定版本/)
  await assert.rejects(solve({schema:1}),/绑定版本/)
  await assert.rejects(solve({materials:modal.materials}),/静力绑定/)
  for (const density_kg_m3 of [null,0,-2,1e-25,NaN,'2700'])
    await assert.rejects(modes({materials:[modal.materials[0],{...right,density_kg_m3}]}),/RIGHT.*密度/)
  const single=await solve({materials:[material('ALL')]})
  assert.equal(single.content.match(/\*MATERIAL,/g).length,1)
})

test('混合网格逐体支承、面积和单位，票据单元族须与原件一致',sampleOptions('external-dual-mixed.inp'),async()=>{
  const {mesh,statics,solve,modes}=setup(fixture('external-dual-mixed')+'\n*NSET,NSET=ONE\n1,2,3,4',dual,'m')
  await assert.rejects(modes({fixed:'NSET:ONE'}),/支承不足/)
  const deck=await solve()
  assert.equal(deck.dofs,51)
  close(deck.applied.total/1e6,300)
  assert.equal(deck.applied.weights.size,17)
  assert.equal(loads(deck).length,13)
  const reversed=await solve({materials:[right,left]})
  assert.notEqual(deck.input,reversed.input)
  assert.match(reversed.content,/\*ELEMENT,TYPE=C3D4,ELSET=BODY2\n1,/)
  assert.match(reversed.content,/\*MATERIAL,NAME=MAT1\n\*ELASTIC\n100000,0/)
  const model={model_id:'model-'+'b'.repeat(32),name:deck.name,input_sha256:deck.input,
    normalized_sha256:'c'.repeat(64),nodes:277,elements:130,element_types:['C3D10','C3D4','C3D8'],
    analysis:'static',modes:0,constrained_dofs:51}
  verifyExternalModel(deck,mesh,statics,model)
  for (const element_types of [['C3D8'],['C3D10','C3D10','C3D8'],['C3D8','C3D4','C3D10']])
    assert.throws(()=>verifyExternalModel(deck,mesh,statics,{...model,element_types}),/冻结模型/)
})
