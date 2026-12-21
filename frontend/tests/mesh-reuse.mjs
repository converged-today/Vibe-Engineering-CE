// node --test frontend/tests/mesh-reuse.mjs
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {findReusable} from '../src/v1/mesh-reuse.js'

const settings={size_mm:2,order:'1',fineness:'5'}
const source={blob_sha256:'d0fccf1c39ca515d66a92c990bd01b68849427e3773b265b672c95f1a2478208'}
// examples/personal-v1/cube.step，Gmsh 4.15.2 实测回执。这里仅断言身份和索引，不替代原件复核。
const version={
  mesh_id:'5fc6ecd80e5da3baad68fe3580aa167571d57ea004abadcbeb083125fe1ba259',
  mesh:{blob_sha256:'a9bf4cd2051e4de2ecc2b6ac36852181afa8c7ea7d932ff9420e470729e1ca4e'},
  topology:{blob_sha256:'5a4bb61fa2d094e309c4ec6041aaa150bd3d482fef70e7b64b630c39e2d71f90'},
  nodes:279,elements:844,solids:1,size_mm:2,strategy:'default',element_type:'C3D4',
  gmsh_version:'4.15.2',source_unit:'mm',settings
}
const create=()=>structuredClone({source,versions:[version],selected:0})

test('同件两工况仅比较离散条件，归一化表单值，不改变任何条件或选择',async()=>{
  const a=create(),b=create()
  a.versions[0].statics={loads:[{force_n:[10,0,0]}]}
  b.versions[0].statics={loads:[{force_n:[5,0,0]}]}
  b.versions.unshift({...version,mesh_id:'e'.repeat(64)})
  const original=structuredClone([a,b])
  assert.equal(await findReusable(a,settings),0)
  assert.equal(await findReusable(b,{order:1,fineness:5,size_mm:'2.0'}),1)
  assert.deepEqual([a,b],original)
})

test('不同 STEP、阶次、尺寸、局部策略、未知设置以及无效旧版本均不得复用',async()=>{
  const record=create()
  for (const change of [{size_mm:0},{size_mm:2.1},{size_mm:'1e-999'},{size_mm:Infinity},
    {size_mm:'2mm'},{order:2},{order:3},{fineness:6},{fineness:0},{fineness:11},
    {profile:'clamp-refined'},{profile:'other'},{transform:[1,2,3]},{domains:[1]}]) {
    assert.equal(await findReusable(record,{...settings,...change}),-1)
  }
  for (const change of [{gmsh_version:'4.15.3'},{mesh_id:'e'.repeat(64)},{source_unit:'unknown'},
    {size_mm:1.8},{element_type:'C3D10'},{topology:undefined},{mesh:{blob_sha256:'broken'}},
    {strategy:'unknown'},{settings:{...settings,order:2}}]) {
    assert.equal(await findReusable({...record,versions:[{...version,...change}]},settings),-1)
  }
  assert.equal(await findReusable({...record,source:{blob_sha256:'f'.repeat(64)}},settings),-1)
  assert.equal(await findReusable({...record,versions:[version,version]},settings),-1)
  assert.equal(await findReusable(null,settings),-1)
})

test('等待摘要期间切换源件或设置时旧响应失效',async()=>{
  const record=create(),pending=findReusable(record,settings)
  record.source.blob_sha256='b'.repeat(64)
  assert.equal(await pending,-1)
  const params={...settings},second=findReusable(create(),params)
  params.order=2
  assert.equal(await second,-1)
})

test('后端 step-v3 至 step-v6 的自动、局部算法及 Python 浮点序列化',async()=>{
  for (const [schema,profile] of [['step-v3',''],['step-v4-gap-refined','gap-refined'],
    ['step-v4-clamp-refined','clamp-refined'],['step-v5-clamp-graded','clamp-graded'],
    ['step-v5-gap-graded','gap-graded'],['step-v6-clamp-balanced','clamp-balanced']]) {
    for (const size of ['2.0','2.5','1e-05','1.25e-08',...(profile?[]:['0.0'])]) {
      const record=create(),v=record.versions[0]
      const encoded='["'+schema+'", "4.15.2", "'+source.blob_sha256+'", '+size+', 1, 5]'
      v.mesh_id=createHash('sha256').update(encoded).digest('hex')
      v.size_mm=+size||1.5
      v.settings.size_mm=+size
      v.strategy=profile||'cone-rings'
      v.solids=2
      if (profile) v.settings.profile=profile
      assert.equal(await findReusable(record,{...v.settings}),0,schema+' '+size)
      if (profile) {
        v.solids=1
        assert.equal(await findReusable(record,v.settings),-1)
      }
    }
  }
})
