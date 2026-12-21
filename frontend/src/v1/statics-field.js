import {decodeMesh,sideKey} from './step-geometry'
import {checkSaved,candidateFaces,checkFrozen,digest,vector,close} from './statics-conditions.js'
import {same} from './mechanics-state.js'

const fail=()=>{throw Error('静力结果不完整，或运行、冻结输入、FRD 场与面映射不符。已停止显示。')}
const length=(a,n)=>Array.isArray(a) && a.length===n
export const components=['U','Ux','Uy','Uz','Mises','Sxx','Syy','Szz','Sxy','Syz','Szx']
export const unit=key=>key.startsWith('U')?'mm':'MPa'

export function readField(job,f) {
  const m=job?.model,r=job?.results
  if ((job?.kind??job?.analysis)!=='statics' || job.status!=='completed' || !job.job_id || !job.run_id ||
      !m?.settings || !r || !f || !digest(f.frd_sha256) || f.frd_sha256!==r.frd_sha256 ||
      f.frd_sha256!==job.outputs_sha256?.['mod.frd'] || !digest(m.mesh_sha256) || !digest(m.topology_sha256) ||
      !['model_id','input_sha256','mesh_id','candidate_sha256'].every(k=>m[k]===job[k]) ||
      !['nodes','elements','element_type'].every(k=>m[k]===f[k]) ||
      !same(r.applied_n,m.applied_n) || !vector(r.reaction_n) || !Number.isFinite(r.balance_error) ||
      r.balance_error<0 || r.balance_error>.001 || !Number.isFinite(r.strain_energy_j) || r.strain_energy_j<=0) fail()
  const {confirmed,...settings}=m.settings
  if (confirmed!==true || !['C3D4','C3D10'].includes(f.element_type) ||
      !['points','displacement_mm','stress_mpa','mises_mpa'].every(k=>length(f[k],m.nodes)) ||
      !length(f.cells,m.elements) || !f.triangles?.length ||
      !['triangle_sides','triangle_faces'].every(k=>length(f[k],f.triangles.length))) fail()

  // 场只带冻结时的单元连接，按原节点号与侧号重建 TetMesh，不读取当前工作区。
  const quadratic=f.element_type==='C3D10',perSide=quadratic?4:1
  const inp=['*NODE'],U=[]
  let peak=0,maxStress=0
  for (let i=0;i<m.nodes;i++) {
    const p=f.points[i],u=f.displacement_mm[i],stress=f.stress_mpa[i],vm=f.mises_mpa[i]
    if (!vector(p,4) || p[0]!==i+1 || !vector(u) || !vector(stress,6) || !Number.isFinite(vm) || vm<0) fail()
    const [x,y,z,xy,yz,zx]=stress
    const equivalent=Math.sqrt(((x-y)**2+(y-z)**2+(z-x)**2)/2+3*(xy*xy+yz*yz+zx*zx))
    if (!close(vm,equivalent)) fail()
    U.push(Math.hypot(...u))
    peak=Math.max(peak,U[i])
    maxStress=Math.max(maxStress,vm)
    inp.push(p.join(','))
  }
  if (!close(r.max_displacement_mm,peak) || !close(r.max_mises_mpa,maxStress) ||
      !close(U[r.max_displacement_node-1],peak) || !close(f.mises_mpa[r.max_mises_node-1],maxStress)) fail()
  inp.push('*ELEMENT,TYPE='+m.element_type)
  f.cells.forEach((cell,i)=>{
    if (!length(cell,quadratic?10:4) || cell.some(x=>!Number.isSafeInteger(x))) fail()
    inp.push((i+1)+','+cell.join(','))
  })
  const cad=new Map(m.faces.map(({id,body,kind})=>[id,{id,body,kind,sides:[]}]))
  for (let t=0;t<f.triangles.length;t+=perSide) {
    const face=cad.get(f.triangle_faces[t]),side=f.triangle_sides[t]
    if (!face || !length(side,2)) fail()
    face.sides.push(side)
  }
  const mesh=decodeMesh(inp.join('\n'),m,{schema:1,mesh_sha256:m.mesh_sha256,faces:[...cad.values()]})
  if (mesh.triangles.length!==f.triangles.length) fail()
  for (let t=0;t<f.triangles.length;t++) {
    const side=f.triangle_sides[t]
    if (!length(side,2)) fail()
    const patch=mesh.bySide.get(sideKey(side))
    if (!patch || patch.cadId!==f.triangle_faces[t] || !same(patch.sides[0],side) ||
        !same(mesh.triangles[patch.firstTriangle+t%perSide],f.triangles[t])) fail()
  }
  const v={...m,mesh:{blob_sha256:m.mesh_sha256},topology:{blob_sha256:m.topology_sha256}}
  const faces=candidateFaces(m,v,mesh,true)
  checkSaved(settings,m,faces)
  checkFrozen(v,mesh,{},faces,m.settings,m)
  function valuesOf(key) {
    if (key==='U') return U
    if (key==='Mises') return f.mises_mpa
    const k=components.indexOf(key)
    if (k<0) fail()
    return k<4?f.displacement_mm.map(u=>u[k-1]):f.stress_mpa.map(s=>s[k-5])
  }
  return {valuesOf,bounds:mesh.bounds,frame:mesh.frame}
}

// 中间节点将 C3D10 分成 4 个角四面体与中心八面体的 4 个子四面体。
// 视图剖面取当前显示坐标，按子四面体棱边线性插值标量。探针只读原始节点值。
const linear=[[0,1,2,3]]
const quadratic=[[0,4,6,7],[1,5,4,8],[2,6,5,9],[3,7,8,9],
  [4,9,5,6],[4,9,6,7],[4,9,7,8],[4,9,8,5]]
function cap(cells,data,clip) {
  const {points,triangles,fields:[{vectors}],sources}=data
  const {axis,at,sign}=clip
  const dist=i=>sign*(points[i][axis+1]-at)
  function edge(a,b) {
    const t=dist(a)/(dist(a)-dist(b))
    if (!t) return a
    const p=points[a],q=points[b]
    const i=points.push([0,...[1,2,3].map(k=>k===axis+1?at:p[k]+t*(q[k]-p[k]))])-1
    vectors.push([vectors[a][0]+t*(vectors[b][0]-vectors[a][0]),0,0])
    sources.set(i,[a,b])
    return i
  }
  function triangle(a,b,c) {
    if (a!==b && b!==c && c!==a) triangles.push([a,b,c])
  }
  for (const cell of cells) {
    if (cell.every(id=>dist(id-1)>0) || cell.every(id=>dist(id-1)<=0)) continue
    for (const tet of cell.length===4?linear:quadratic) {
      const kept=[],removed=[]
      for (const k of tet) {
        const i=cell[k]-1
        if (dist(i)>0) removed.push(i)
        else kept.push(i)
      }
      if (!kept.length || !removed.length) continue
      if (kept.length===2) {
        const [a,b]=kept,[c,d]=removed
        const ac=edge(a,c),bc=edge(b,c),ad=edge(a,d),bd=edge(b,d)
        triangle(ac,bc,ad)
        triangle(ad,bc,bd)
      } else {
        const ids=kept.length===1?removed.map(i=>edge(kept[0],i)):kept.map(i=>edge(i,removed[0]))
        triangle(...ids)
      }
    }
  }
}

export function contour(f,frame,values,factor,clip) {
  let low=0,high=0
  values.forEach((v,i)=>{
    if (v<values[low]) low=i
    if (v>values[high]) high=i
  })
  const min=values[low],max=values[high]
  const points=f.points.map(([id,x,y,z],i)=>{
    const [u,v,w]=f.displacement_mm[i]
    return [id,x+u*factor,y+v*factor,z+w*factor]
  })
  // ModalViewport 着色通道读取向量长度。标量先按真实最小、最大值映射至 [0,1]，
  // 几何已由原 U 独立变形，渲染器自身倍率始终为 0，避免将应力叠加到坐标。
  // CalculiX 2.24 ASCII FRD 的每个分量为 1 位整数 + 5 位小数的科学记数。
  // 例如等截面杆的节点平均张量转 Mises 后，舍入扰动不能拉伸成全色谱。
  const magnitude=Math.max(Math.abs(min),Math.abs(max))
  const resolution=magnitude?10**(Math.floor(Math.log10(magnitude))-5):0
  const uniform=max-min<resolution || min===max
  const vectors=values.map(x=>[uniform ? .5 : (x-min)/(max-min),0,0])
  const data={frame,points,triangles:[...f.triangles],fields:[{mode:1,vectors}],supports:{},
    low,high,min,max,uniform,resolution,sources:new Map()}
  if (clip) cap(f.cells,data,clip)
  return data
}
