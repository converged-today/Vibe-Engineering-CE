import {same} from './mechanics-state.js'
import {sideKey} from './step-geometry'

const digest=v=>typeof v==='string' && /^[0-9a-f]{64}$/.test(v)
const vector=p=>Array.isArray(p) && p.length===3 && p.every(Number.isFinite)
const metrics=(m,solids)=>m && m.solids===solids && Number.isFinite(m.volume_mm3) &&
  m.volume_mm3>0 && Array.isArray(m.bounds_mm) && m.bounds_mm.length===6 &&
  m.bounds_mm.every((v,i)=>Number.isFinite(v) && Math.abs(v)<=1e8 && (i>2 || v<m.bounds_mm[i+3]))
const dot=(a,b)=>a.reduce((sum,v,i)=>sum+v*b[i],0)
const inside=(p,b)=>p.every((v,i)=>v>=b[i]-1e-4 && v<=b[i+3]+1e-4)

// INP 单元侧使用 decodeMesh 的外向角点序。网格边界为离散近似，不拿网格面积驱动 OCC。
export function measure(mesh,id) {
  const face=mesh.byId.get(id)
  if (!face || 'firstTriangle' in face) return
  const sum=[0,0,0]
  let area=0
  for (const pair of face.sides) {
    const nodes=mesh.bySide.get(sideKey(pair)).nodes
    const [a,b,c]=nodes.slice(0,3).map(i=>mesh.points[i])
    const x=b[1]-a[1],y=b[2]-a[2],z=b[3]-a[3]
    const u=c[1]-a[1],v=c[2]-a[2],w=c[3]-a[3]
    const cross=[y*w-z*v,z*u-x*w,x*v-y*u]
    for (let i=0;i<3;i++) sum[i]+=cross[i]
    area+=Math.hypot(...cross)/2
  }
  const length=Math.hypot(...sum)
  const normal=face.kind==='Plane' && length>0 && Math.abs(length/2/area-1)<1e-6
    ? sum.map(v=>v/length) : undefined
  return {face,normal,area}
}

export function checkEdit(data,ref,steps,version,mesh) {
  const invalid=()=>{throw Error('重放回执与原件、选区或偏移参数不符。请重新核对。')}
  if (Object.keys(ref).some(k=>data[k]!==ref[k]) || data.source_unit!==version.source_unit ||
      data.kernel!=='Gmsh 4.15.2 / OpenCASCADE' || !Array.isArray(data.steps) ||
      data.steps.length!==steps.length || !metrics(data.before,version.solids) ||
      !inside(mesh.bounds.slice(0,3),data.before.bounds_mm) ||
      !inside(mesh.bounds.slice(3),data.before.bounds_mm) ||
      !(Math.abs(data.before.volume_mm3/version.volume_mm3-1)<1e-6)) invalid()
  let previous=data.before,hash=ref.input_sha256,failed=false
  const shifts=new Map()
  for (const [i,s] of data.steps.entries()) {
    const {face_id,offset_mm}=steps[i]
    if (s.index!==i+1 || s.operation!=='offset' || s.face_id!==face_id || s.offset_mm!==offset_mm ||
        typeof s.message!=='string' || !['done','failed','paused'].includes(s.status) ||
        (s.status==='paused')!==failed || !same(previous,s.before) || s.input_sha256!==hash) invalid()
    if (s.status==='failed') failed=true
    if (failed) {
      if (s.output_sha256!==null || s.after!==null) invalid()
    } else {
      const p=s.selection,m=measure(mesh,face_id)
      if (!digest(s.output_sha256) || s.output_sha256===hash || !metrics(s.after,version.solids) ||
          !m?.normal || p?.body!==m.face.body || !vector(p.center_mm) || !vector(p.normal) ||
          Math.abs(Math.hypot(...p.normal)-1)>1e-6 || dot(m.normal,p.normal)<1-1e-6 ||
          !Number.isFinite(p.area_mm2) || !(p.area_mm2>0)) invalid()
      const origin=mesh.points[m.face.nodes[0]].slice(1),shift=shifts.get(face_id)||0
      const distance=dot(p.center_mm.map((v,j)=>v-origin[j]),p.normal)
      const change=p.area_mm2*offset_mm,delta=s.after.volume_mm3-previous.volume_mm3
      const moved=p.center_mm.map((x,j)=>x+offset_mm*p.normal[j])
      if (!inside(p.center_mm,previous.bounds_mm) || !inside(moved,s.after.bounds_mm) ||
          Math.abs(distance-shift)>1e-4 || !Number.isFinite(change) || delta*offset_mm<=0 ||
          Math.abs(delta-change)>Math.max(1e-7,Math.abs(change)*1e-5,Math.abs(delta)*1e-5)) invalid()
      shifts.set(face_id,shift+offset_mm)
    }
    previous=s.after
    hash=s.output_sha256
  }
  if (!same(previous,data.after) || hash!==data.step_sha256 || data.status!==(failed?'blocked':'completed') ||
      (failed?data.step_base64!==null:typeof data.step_base64!=='string')) invalid()
}
