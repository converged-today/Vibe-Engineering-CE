import type {SurfaceModel} from '../ModalViewport'

export type Cell={
  id:number
  body:number
  nodes:number[]
  min_sicn:number
  det_jac_mm3:number
  edge_ratio:number|null
}
export type Report={
  schema:1
  status:'accepted'|'rejected'
  original_worst_element?:number
  original_min_quality?:number
  mesh_id:string|null
  input_sha256:string
  mesh_sha256:string|null
  reason:string
  element_type:'C3D4'|'C3D10'
  points:number[][]
  cells:Cell[]
}
export type Mode='all'|'focus'|'isolate'
export const limit=.01
export const failed=(c:Cell)=>c.min_sicn<limit || c.det_jac_mm3<=0
export const warning=(c:Cell,t:number)=>!failed(c) && c.min_sicn<t
export const bins=[.01,.1,.3,.5,.7,.9,Infinity]
export const binOf=(c:Cell)=>bins.findIndex(b=>c.min_sicn<b)
const positive=(n:number)=>Number.isSafeInteger(n) && n>0
const digest=(s:unknown)=>typeof s==='string' && /^[a-f0-9]{64}$/i.test(s)

// CalculiX S1–S4。每行依次为三角点及其 01、12、20 边中点。
const sides=[[0,2,1,6,5,4],[0,1,3,4,8,7],[1,2,3,5,9,8],[2,0,3,6,7,9]]
export const edges=[[0,1],[1,2],[2,0],[0,3],[1,3],[2,3]]

export function prepare(report:Report) {
  const {status,mesh_id,mesh_sha256,element_type,cells,points,reason}=report
  const accepted=status==='accepted'
  if (report.schema!==1 || !digest(report.input_sha256) || typeof reason!=='string' ||
      (accepted ? !digest(mesh_sha256) || typeof mesh_id!=='string' || !mesh_id.trim() || reason :
        status!=='rejected' || mesh_id!==null || mesh_sha256!==null || !reason.trim()))
    throw Error('网格状态、版本或摘要缺失或互相矛盾。')
  if (!['C3D4','C3D10'].includes(element_type) || !Array.isArray(cells) || !cells.length ||
      !Array.isArray(points) || points.length<4) throw Error('缺少有效的四面体网格。')
  const row=new Map<number,number>()
  points.forEach((p,i)=>{
    if (!Array.isArray(p) || p.length!==4 || !positive(p[0]) || row.has(p[0]) || !p.every(Number.isFinite))
      throw Error('节点编号重复、缺失或坐标无效。')
    row.set(p[0],i)
  })
  const second=element_type==='C3D10'
  let minJac=Infinity,maxRatio=0,zero=0,nonPositive=0
  const counts=bins.map(()=>0)
  const rows=cells.map((c,i)=>{
    if (c?.id!==i+1 || !positive(c.body) || !Array.isArray(c.nodes) || c.nodes.length!==(second?10:4) ||
        !c.nodes.every(id=>row.has(id)) || new Set(c.nodes).size!==c.nodes.length)
      throw Error('单元 '+(i+1)+' 编号、实体或节点连接无效。')
    if (!Number.isFinite(c.min_sicn) || !Number.isFinite(c.det_jac_mm3) ||
        (c.edge_ratio===null ? c.det_jac_mm3!==0 : !Number.isFinite(c.edge_ratio) || c.edge_ratio<1))
      throw Error('单元 '+c.id+' 质量指标无效。')
    if (accepted && failed(c)) throw Error('单元 '+c.id+' 未通过质量门限，与网格状态矛盾。')
    counts[binOf(c)]++
    minJac=Math.min(minJac,c.det_jac_mm3)
    if (c.det_jac_mm3<=0) nonPositive++
    if (c.edge_ratio===null) zero++
    else maxRatio=Math.max(maxRatio,c.edge_ratio)
    return c.nodes.map(id=>row.get(id)!)
  })

  // 只建一次同体邻接表。按编号而非坐标配对，保留相贴实体和筛选后露出的内表面。
  const other=new Uint32Array(4*cells.length)
  const pending=new Map<string,number>()
  rows.forEach((nodes,i)=>{
    sides.forEach((side,k)=>{
      const a=nodes[side[0]],b=nodes[side[1]],c=nodes[side[2]]
      const lo=Math.min(a,b,c),hi=Math.max(a,b,c)
      const key=[cells[i].body,lo,a+b+c-lo-hi,hi].join('/')
      const index=4*i+k,previous=pending.get(key)
      if (previous===undefined) pending.set(key,index)
      else {
        if (other[previous]) throw Error('单元 '+(i+1)+' 存在非流形共面关系。')
        other[index]=Math.floor(previous/4)+1
        other[previous]=i+1
      }
    })
  })
  const ordered=cells.slice().sort((a,b)=>a.min_sicn-b.min_sicn || a.id-b.id)
  return {report,rows,other,ordered,counts,minJac,maxRatio,zero,nonPositive}
}

export type Quality=ReturnType<typeof prepare>
export function surface(data:Quality,group:Cell[],local:Cell|null) {
  const {report:{points,cells},rows,other}=data
  const visible=local?[local]:group
  const include=new Uint8Array(cells.length+1)
  for (const cell of visible) include[cell.id]=1
  const triangles:number[][]=[],owners:number[]=[]
  const low=[Infinity,Infinity,Infinity],high=[-Infinity,-Infinity,-Infinity]
  for (const {id} of visible) {
    const nodes=rows[id-1]
    for (const row of nodes) {
      const p=points[row]
      for (let j=0;j<3;j++) {
        low[j]=Math.min(low[j],p[j+1])
        high[j]=Math.max(high[j],p[j+1])
      }
    }
    for (let k=0;k<4;k++) {
      if (include[other[4*(id-1)+k]]) continue
      const [a,b,c,u,v,w]=sides[k].map(n=>nodes[n])
      if (nodes.length===4) {
        triangles.push([a,b,c])
        owners.push(id)
      } else {
        triangles.push([a,u,w],[u,b,v],[w,v,c],[u,v,w])
        owners.push(id,id,id,id)
      }
    }
  }
  const center=low.map((v,i)=>(v+high[i])/2)
  const size=Math.hypot(...high.map((v,i)=>v-low[i]))
  const frame={center,scale:100/(size||1)}
  const model:SurfaceModel={points,triangles,frame,fields:[],supports:{}}
  return {model,owners,frame}
}

export function exportSet(data:Quality,threshold:number,filter:string,group:Cell[],selected:Cell|null) {
  const {cells,points,...source}=data.report
  const failedIds=cells.filter(failed).map(c=>c.id)
  const warningIds=cells.filter(c=>warning(c,threshold)).map(c=>c.id)
  const ids=new Set([...failedIds,...warningIds,...group.map(c=>c.id)])
  if (selected) ids.add(selected.id)
  const subset=cells.filter(c=>ids.has(c.id))
  const nodes=new Set(subset.flatMap(c=>c.nodes))
  return {...source,kind:'mesh-quality-selection',length_unit:'mm',total_cells:cells.length,
    limits:{min_sicn_lt:limit,det_jac_mm3_lte:0,warning_min_sicn_lt:threshold},
    failed_ids:failedIds,warning_ids:warningIds,filter,filtered_ids:group.map(c=>c.id),
    selected_id:selected?.id??null,cells:subset,points:points.filter(p=>nodes.has(p[0]))}
}
