import {matched,same,verifyFrozen,checkConnectors} from './mechanics-state.js'
import {exact,hasCurve,materialError,materialIssues,resolveMaterial} from './statics-materials.js'
import {faceSelection, sideKey} from './step-geometry'

export const digest=v=>typeof v==='string' && /^[a-f0-9]{64}$/.test(v)
export const vector=(v,n=3)=>Array.isArray(v) && v.length===n && v.every(Number.isFinite)
export const close=(a,b)=>Math.abs(a-b)<=1e-9*Math.max(1,Math.abs(a),Math.abs(b))
const candidateFields=['mesh_id','mesh_sha256','topology_sha256','candidate_sha256','bodies','element_type','faces']
export const loadName=l=>l.kind==='pressure'?'压力':'合力'
export const valueOfLoad=l=>l.kind==='pressure'?l.pressure_mpa+' MPa':l.force_n.join(' / ')+' N'
export function exclusive(v) {
  checkConnectors(v,'statics')
  if (v.support?.ids?.length) throw Error('网格上还有模态支承。请返回网格页明确清除支承后再应用静力条件。')
  if (v.joint) throw Error('此版本仍有关联的连接器静力设置，请先回网格页核对。')
}

// 根据同版 INP 外侧验证候选的面积、面积形心和面覆盖。同时保留压力方向积分，核对冻结合力。
export function candidateFaces(c,v,mesh,fromFrozen=false) {
  const error=()=>new Error('候选与网格、面映射或离散面积不一致，请重新核对来源。')
  if (!matched(c,v) || (!fromFrozen && !exact(c,[...candidateFields])) ||
      !same(c.bodies,[...new Set(mesh.faces.map(f=>f.body))].sort((a,b)=>a-b)) ||
      (v.solids!=null && c.bodies.length!==v.solids) || c.element_type!==v.element_type ||
      !c.faces?.length || c.faces.length!==mesh.faces.length) throw error()
  const faces=new Map(),origins=new Map()
  if (!c.bodies.length) throw error()
  for (const f of c.faces) {
    const cad=mesh.byId.get(f.id)
    if (!exact(f,['id','body','kind','side_count','node_count','area_mm2','center_mm']) ||
        !cad || 'firstTriangle' in cad || faces.has(f.id) || cad.body!==f.body ||
        f.kind!==cad.kind || f.side_count!==cad.sides.length || f.node_count!==cad.nodes.length ||
        !vector(f.center_mm) || !(f.area_mm2>0) || !Number.isFinite(f.area_mm2)) throw error()
    const sum=[0,0,0],inward=[0,0,0]
    let area=0,volume=0
    for (const side of cad.sides) {
      const ids=mesh.bySide.get(sideKey(side)).nodes
      const [a,b,d]=ids.slice(0,3).map(row=>mesh.points[row])
      const x=b[1]-a[1],y=b[2]-a[2],z=b[3]-a[3],p=d[1]-a[1],q=d[2]-a[2],r=d[3]-a[3]
      const normal=[y*r-z*q,z*p-x*r,x*q-y*p]
      const weight=Math.hypot(...normal)/2
      // 用各体一个表面点作局部原点，对所有外侧有向三角形累加四面体有符号体积。
      if (!origins.has(f.body)) origins.set(f.body,a)
      const origin=origins.get(f.body)
      for (let k=0;k<3;k++) volume+=(a[k+1]-origin[k+1])*normal[k]/6
      for (let k=0;k<3;k++) {
        sum[k]+=(a[k+1]+b[k+1]+d[k+1])*weight/3
        inward[k]-=normal[k]/2
      }
      area+=weight
    }
    if (!close(f.area_mm2,area) || f.center_mm.some((x,i)=>!close(x,sum[i]/area))) throw error()
    faces.set(f.id,{...f,inward,volume})
  }
  return faces
}

export function volumesOf(faces) {
  const volumes=new Map()
  for (const {body,volume} of faces.values()) volumes.set(body,(volumes.get(body)??0)+volume)
  for (const v of volumes.values()) if (!Number.isFinite(v) || v<=0) throw Error('无法按实体核对网格体积。')
  return volumes
}
export function resolved(s,faces) {
  if (!s.materials) return []
  const volumes=volumesOf(faces)
  return s.materials.map(m=>resolveMaterial(m,s.temperature_c,volumes.get(m.body),s.gravity)).sort((a,b)=>a.body-b.body)
}
export function faceError(ids,faces) {
  if (!Array.isArray(ids) || !ids.length) return '请至少选一个 CAD 面。'
  if (new Set(ids).size!==ids.length || ids.some(id=>!faces.has(id))) return '有重复面或面不属于本版网格。'
}
export function loadError(l,faces) {
  const error=faceError(l?.faces,faces)
  if (error) return error
  if (l.kind==='force' && exact(l,['kind','faces','force_n'])) {
    if (!vector(l.force_n)) return '请明确填写全局 X、Y、Z 分量，零分量也须填写。'
    const n=Math.hypot(...l.force_n)
    if (n<1e-6 || n>1e9) return '合力幅值范围为 10⁻⁶ 至 10⁹ N。'
  } else if (l.kind==='pressure' && exact(l,['kind','faces','pressure_mpa'])) {
    if (!Number.isFinite(l.pressure_mpa) || l.pressure_mpa<1e-9 || l.pressure_mpa>1e6)
      return '请填写沿内法线的正压力，范围为 10⁻⁹ 至 10⁶ MPa。'
  } else return '存在不支持的载荷类型或多余字段，请重新设置。'
}
function materialsMatch(s,c) {
  const common=['mesh_id','candidate_sha256','support_faces','loads']
  if (!Object.hasOwn(s,'materials')) {
    return same(c.bodies,[1]) && exact(s,[...common,'young_mpa','poisson']) &&
      !materialError({body:1,name:'',source:'已存工程参数',young_mpa:s.young_mpa,poisson:s.poisson},true)
  }
  if (!Array.isArray(s.materials) || s.materials.length!==c.bodies.length ||
      s.materials.some(m=>materialError(m)) ||
      !same(s.materials.map(m=>m.body).sort((a,b)=>a-b),c.bodies)) return false
  if (hasCurve(s)) common.push('temperature_c')
  if (s.gravity) common.push('gravity')
  return exact(s,[...common,'materials']) && !materialIssues(s,c.bodies).length
}
export function checkSaved(s,c,faces) {
  if (!s || !materialsMatch(s,c) || s.mesh_id!==c.mesh_id || s.candidate_sha256!==c.candidate_sha256 ||
      faceError(s.support_faces,faces) || c.bodies.some(b=>!s.support_faces.some(id=>faces.get(id).body===b)) ||
      !Array.isArray(s.loads) || (!s.loads.length && !s.gravity) || s.loads.length>64 ||
      s.loads.some(l=>loadError(l,faces) || l.faces.some(id=>s.support_faces.includes(id))))
    throw Error('已存静力设置失配或含不支持的字段，未套用。请核对网格或明确删除后重设。')
}
export function totalForce(s,faces,materials=resolved(s,faces)) {
  const total=[0,0,0]
  for (const m of materials) m.gravity_n.forEach((x,i)=>total[i]+=x)
  for (const l of s.loads) {
    if (l.kind==='force') l.force_n.forEach((x,i)=>total[i]+=x)
    else for (const id of l.faces) faces.get(id).inward.forEach((x,i)=>total[i]+=x*l.pressure_mpa)
  }
  return total
}
export function checkFrozen(v,mesh,c,faces,s,m) {
  verifyFrozen('statics',v,c,s,m)
  if (!exact(m,[...candidateFields,'model_id','settings','input_sha256','nodes','elements','constrained_dofs',
    'applied_n','support_nodes','loaded_nodes',...(s.materials?['resolved_materials']:[])]))
    throw Error('冻结模型字段与本次静力工况不符。')
  const fixed=faceSelection(mesh,s.support_faces).nodes.length
  // 直边二次三角形一致载荷只作用于中间节点。多组载荷在共享节点上可能抵消。
  const loaded=new Set()
  for (const side of faceSelection(mesh,[...new Set(s.loads.flatMap(l=>l.faces))]).sides)
    for (const node of mesh.bySide.get(sideKey(side)).nodes.slice(-3)) loaded.add(node)
  const expected=resolved(s,faces)
  if (s.materials && (!Array.isArray(m.resolved_materials) || m.resolved_materials.length!==expected.length ||
      expected.some((material,i)=>{
        const actual=m.resolved_materials[i]
        return !exact(actual,Object.keys(material)) || !vector(actual.gravity_n) ||
          material.gravity_n.some((x,k)=>!close(x,actual.gravity_n[k])) ||
          Object.keys(material).some(k=>k!=='gravity_n' && (!Number.isFinite(actual[k]) || !close(material[k],actual[k])))
      })))
    throw Error('冻结材料与逐体复算的物性、体积或重力不符，已停止提交。')
  const force=totalForce(s,faces,expected)
  if (!/^statics-[a-f0-9]{64}$/.test(m.model_id) || !digest(m.input_sha256) ||
      m.support_nodes!==fixed || m.constrained_dofs!==3*fixed || !Number.isInteger(m.loaded_nodes) ||
      m.loaded_nodes<1 || m.loaded_nodes>(s.gravity?v.nodes:loaded.size) ||
      (s.gravity && !s.loads.length && m.loaded_nodes!==v.nodes) ||
      (!s.gravity && s.loads.length===1 && s.loads[0].kind==='force' && m.loaded_nodes!==loaded.size) ||
      !vector(m.applied_n) || force.some((x,i)=>!close(x,m.applied_n[i])))
    throw Error('冻结模型的选区、自由度、加载合力或来源不符，已停止提交。')
}
