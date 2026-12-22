// 合成的单个四面体，只用于核对浏览器原场与运行隔离，不代表真实求解。
import {caseIdentity} from '../src/v1/step-cases.js'

const sha=n=>String(n).repeat(64)
const id=(type,n)=>type+'-'+String(n).repeat(32)
const points=[[1,0,0,0],[2,1,0,0],[3,0,1,0],[4,0,0,1]]
const triangles=[[0,2,1],[0,1,3],[1,2,3],[2,0,3]]
const settings={mesh_id:sha(1),candidate_sha256:sha(2),young_mpa:210000,poisson:.3,
  support_faces:[1],loads:[{kind:'force',faces:[2],force_n:[0,0,1]}]}
const frozen={mesh_id:sha(1),candidate_sha256:sha(2),input_sha256:sha(3),model_id:'statics-'+sha(4)}
const size={nodes:4,elements:1,element_type:'C3D4'}
export function part(){
  const version={...size,mesh_id:sha(1),mesh:{blob_sha256:sha(5)},topology:{blob_sha256:sha(6)},
    statics:structuredClone(settings)}
  return {id:'fixture-part',name:'试件',rev:'V2',type:'part',meshCaseId:'load',meshStrategyId:'strategy',
    stepMesh:{source:{blob_sha256:sha(7)},versions:[version,{mesh_id:sha(8)}],selected:1}}
}
export async function sample(view,node,n){
  const record=node.stepMesh
  const request_id=await caseIdentity(view,node,record,record.versions[0]).request('statics',frozen,crypto.randomUUID())
  const model={...size,...frozen,settings:{...structuredClone(settings),confirmed:true},bodies:[1],
    mesh_sha256:sha(5),topology_sha256:sha(6),support_nodes:3,loaded_nodes:3,constrained_dofs:9,applied_n:[0,0,1],
    faces:triangles.map((triangle,i)=>({id:i+1,body:1,kind:'Plane',side_count:1,node_count:3,
      area_mm2:i===2?Math.sqrt(3)/2:.5,center_mm:[1,2,3].map(k=>triangle.reduce((s,p)=>s+points[p][k],0)/3)}))}
  const field={...size,frd_sha256:sha(n),points,triangles,cells:[[1,2,3,4]],
    triangle_sides:[[1,1],[1,2],[1,3],[1,4]],triangle_faces:[1,2,3,4],
    displacement_mm:points.map((_,i)=>[0,0,i===3?n/100:0]),mises_mpa:[0,0,0,n],
    stress_mpa:points.map((_,i)=>[i===3?n:0,0,0,0,0,0])}
  const results={max_displacement_mm:n/100,max_displacement_node:4,max_mises_mpa:n,max_mises_node:4,
    applied_n:[0,0,1],reaction_n:[0,0,-1],balance_error:0,strain_energy_j:.001,frd_sha256:sha(n)}
  const time='2026-12-21T00:00:0'+n+'Z'
  const job={...frozen,request_id,kind:'statics',analysis:'statics',job_id:id('job',n),ticket_id:id('ticket',n),
    run_id:id('run',n),status:'completed',submitted_at:time,started_at:time,finished_at:time,exit_code:0,
    solver_sha256:sha(9),outputs_sha256:{'mod.frd':sha(n),'mod.dat':sha(1),'ccx.log':sha(2)},model,results}
  return {job,field}
}
