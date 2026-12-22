// 第 05 章。按原计划创建独立空白工作页，合成摘要与下载，不访问服务。
import test from 'node:test'
import assert from 'node:assert/strict'
import {attachPrepared,checkPlan} from '../src/v1/step-plan.js'
import {fingerprint} from '../src/v1/portable.js'

const bytes=new TextEncoder().encode('synthetic')
const source=await fingerprint(bytes)
const id=await fingerprint(new TextEncoder().encode('["step-v3", "4.15.2", "'+source+'", 2.0, 1, 5]'))
const settings={size_mm:2,order:1,fineness:5}
const scope={project_id:'p',system_id:'s',node_id:'n',plan_id:crypto.randomUUID(),revision:3,
  source_sha256:source,source_mesh_id:'a'.repeat(64)}
const version={mesh_id:id,mesh:{blob_sha256:'b'.repeat(64)},topology:{blob_sha256:'c'.repeat(64)},
  settings,size_mm:2,element_type:'C3D4',strategy:'default',source_unit:'mm',gmsh_version:'4.15.2',solids:1}
const summary={...settings,requested_size_mm:2,mesh_id:id,input_sha256:source,mesh_sha256:version.mesh.blob_sha256,
  topology_sha256:version.topology.blob_sha256,gmsh_version:'4.15.2'}
const plan={...scope,source_revision:'V1',plan_sha256:'d'.repeat(64),scope_sha256:'e'.repeat(64),
  state_sha256:'f'.repeat(64),gmsh_version:'4.15.2',groups:{[id]:['frequency','static']},withdrawals:[],
  targets:['frequency','static'].map(target=>({target,...settings})),
  attempts:[{status:'completed',mesh_id:id,request_id:scope.plan_id,job_id:'job-'+'1'.repeat(32),
    ticket_id:'ticket-'+'2'.repeat(32),summary}]}

test('拒绝异工程、异票、异配方、摘要缺失和虚假的共享组',()=>{
  assert.equal(checkPlan(plan,scope),plan)
  for(const mutate of [p=>p.system_id='b',p=>p.project_id='q',p=>p.targets[1].order=2,
    p=>p.attempts[0].summary.mesh_id=source,p=>p.attempts[0].summary.topology_sha256='',
    p=>p.attempts.push(p.attempts[0]),p=>p.groups[id].pop(),p=>p.attempts[0].request_id='other']){
    const bad=structuredClone(plan)
    mutate(bad)
    assert.throws(()=>checkPlan(bad,scope))
  }
})

test('两条路径只共享不可变几何，原条件、授权和结果不会移植，重复打开不新增',async t=>{
  const original={id:'n',name:'原工况',parent:'root',rev:'V1',stepMesh:{selected:0,source:{blob_sha256:source},
    versions:[{mesh_id:scope.source_mesh_id,statics:{confirmed:true},support:{ids:[1]},connectors:[{}]}]},results:[1]}
  const s={nodes:[original]}
  const view={s,node:id=>s.nodes.find(n=>n.id===id),save(){},session:{workspace:'W',flush:async()=>true}}
  t.mock.method(globalThis,'fetch',async(path,opts)=>{
    assert.equal(path,'/api/personal/blobs/'+source)
    assert.equal(opts.method,'GET')
    return new Response(bytes,{headers:{'X-VE-Workspace':'W'}})
  })
  const add=(k,current=()=>true)=>attachPrepared(view,original,checkPlan(plan,scope),k,current,
    async()=>structuredClone({source:original.stepMesh.source,version}))
  const modal=await add('frequency')
  const statics=await add('static')
  assert.notEqual(modal.id,statics.id)
  assert.deepEqual(modal.stepMesh.versions,[version])
  assert.equal(modal.results,undefined)
  modal.stepMesh.versions[0].support={ids:[4]}
  assert.deepEqual(statics.stepMesh.versions,[version])
  assert.equal(await add('frequency'),modal)
  assert.equal(s.nodes.length,3)
  let open=true
  await assert.rejects(add('static',()=>{const previous=open;open=false;return previous}))
  assert.equal(s.nodes.length,3)
})
