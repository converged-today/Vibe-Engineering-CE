import type {SurfaceModel} from '../ModalViewport'

type Summary = {
  nodes:number, elements:number, element_type:string, solids?:number,
  mesh_sha256?:string, mesh?:{blob_sha256:string}, topology_sha256?:string|null, topology?:{blob_sha256:string},
}
type Side = [number,number]
type Topology = {
  schema:number, mesh_sha256:string,
  faces:{id:number,body:number,kind:string,sides:Side[]}[],
}
export type MeshFace = Topology['faces'][number] & {nodes:number[]}
export type FaceSelection = {ids:number[],nodes:number[],sides:Side[]}
type ElementFace = MeshFace & {cadId?:number, firstTriangle:number}

export type TetMesh = {
  points: number[][]
  triangles: number[][]
  frame: NonNullable<SurfaceModel['frame']>
  planes: {label:string, nodes:number[], faces:number, side:number, sides:Side[]}[]
  bounds: number[]
  faces: MeshFace[]
  elementFaces: ElementFace[]
  byId: Map<number,MeshFace>
  bySide: Map<number,ElementFace>
  trianglesPerSide: 1|4
}

// CalculiX S1–S4 连接顺序。前三列为面角点，后面依次为 01、12、20 边的中间节点。
const offsets = [[0,2,1,6,5,4],[0,1,3,4,8,7],[1,2,3,5,9,8],[2,0,3,6,7,9]]
const edges = [[0,1],[1,2],[2,0],[0,3],[1,3],[2,3]]
const invalid = () => new Error('网格连接、单元类型或数量与登记记录不符。')
const badTopology = () => new Error('拓扑与网格不匹配，请检查实体归属、面编号和单元外表面覆盖。')
const positive = (n:number) => Number.isSafeInteger(n) && n>0
export const sideKey = ([label,side]:Side) => (label-1)*4+side

function componentOf(parent:number[]) {
  return (i:number)=>{
    while (parent[i]!==i) {
      parent[i]=parent[parent[i]]
      i=parent[i]
    }
    return i
  }
}

// 每个实体单独连通。相贴或同坐标的节点始终按 INP 节点编号区分。
function connectivity(points:number[][]) {
  const parent:number[]=[], edgeNodes=new Map<string,number>(), midEdges=new Map<number,string>()
  const corners=new Set<number>(),root=componentOf(parent)
  function add(cell:number[]) {
    const [a,b,c,d]=cell.map(i=>points[i])
    const x=b[1]-a[1],y=b[2]-a[2],z=b[3]-a[3]
    const u=c[1]-a[1],v=c[2]-a[2],w=c[3]-a[3]
    const volume=(y*w-z*v)*(d[1]-a[1])+(z*u-x*w)*(d[2]-a[2])+(x*v-y*u)*(d[3]-a[3])
    if (!Number.isFinite(volume) || volume<=0) throw invalid()
    for (const i of cell) parent[i]??=i
    const first=root(cell[0])
    for (const i of cell) parent[root(i)]=first
    if (cell.length===4) return
    for (const i of cell.slice(0,4)) corners.add(i)
    // STEP 导出的是直边 C3D10。检查中点次序以及相邻单元的共享边。
    edges.forEach(([i,j],k)=>{
      const p=cell[i],q=cell[j],mid=cell[4+k]
      const key=Math.min(p,q)+','+Math.max(p,q)
      const left=points[p],right=points[q],node=points[mid]
      const length=Math.hypot(left[1]-right[1],left[2]-right[2],left[3]-right[3])
      const error=Math.hypot(...[1,2,3].map(n=>node[n]-(left[n]+right[n])/2))
      if (error>1e-7*length || (edgeNodes.has(key) && edgeNodes.get(key)!==mid) ||
          (midEdges.has(mid) && midEdges.get(mid)!==key)) throw invalid()
      edgeNodes.set(key,mid)
      midEdges.set(mid,key)
    })
  }
  return {root,add,check:()=>{
    if (points.some((_,i)=>parent[i]===undefined || (corners.has(i) && midEdges.has(i)))) throw invalid()
  }}
}

// 单元侧总数相同也可能交换了两个孔的片段。OCC 单个面的三角形必须经共享边连通。
function checkPatch(mesh:TetMesh,face:MeshFace) {
  if (face.sides.length<2) return
  const edgeOwner=new Map<number,number>()
  const groups=face.sides.map((_,i)=>i)
  const root=componentOf(groups)
  face.sides.forEach((pair,i)=>{
    const {nodes}=mesh.bySide.get(sideKey(pair))!
    for (let j=0;j<3;j++) {
      const a=nodes[j], b=nodes[(j+1)%3]
      const edge=Math.min(a,b)*mesh.points.length+Math.max(a,b)
      const other=edgeOwner.get(edge)
      if (other===undefined) edgeOwner.set(edge,i)
      else groups[root(i)]=root(other)
    }
  })
  const first=root(0)
  if (groups.some((_,i)=>root(i)!==first)) throw badTopology()
}

function bindFaces(mesh:TetMesh,info:Summary,root:(i:number)=>number,topology?:Topology) {
  const {elementFaces,bySide,byId}=mesh
  let maxCAD=0
  if (topology!=null) {
    const hash=info.mesh_sha256??info.mesh?.blob_sha256
    if (topology.schema!==1 || !hash || !/^[a-f0-9]{64}$/.test(hash) ||
        (info.mesh && info.mesh.blob_sha256!==hash) ||
        topology.mesh_sha256!==hash || !Array.isArray(topology.faces) ||
        !topology.faces.length || topology.faces.length>elementFaces.length) throw badTopology()
    const components=new Map<number,number>(), bodies=new Map<number,number>()
    for (const entry of topology.faces) {
      if (!entry || !positive(entry.id) || byId.has(entry.id) || !positive(entry.body) ||
          typeof entry.kind!=='string' || !entry.kind.trim() || !Array.isArray(entry.sides) ||
          !entry.sides.length) throw badTopology()
      const {id,body,kind}=entry
      const nodes=new Set<number>(), sides:Side[]=[]
      for (const pair of entry.sides) {
        if (!Array.isArray(pair) || pair.length!==2 || !positive(pair[0]) ||
            !positive(pair[1]) || pair[1]>4) throw badTopology()
        const face=bySide.get(sideKey(pair))
        if (!face || face.cadId) throw badTopology()
        const component=root(face.nodes[0])
        if ((components.get(component)??body)!==body || (bodies.get(body)??component)!==component) {
          throw badTopology()
        }
        components.set(component,body)
        bodies.set(body,component)
        face.cadId=id
        face.body=body
        sides.push(face.sides[0])
        for (const row of face.nodes) nodes.add(row)
      }
      const cad={id,body,kind,nodes:[...nodes],sides}
      checkPatch(mesh,cad)
      byId.set(id,cad)
      mesh.faces.push(cad)
      maxCAD=Math.max(maxCAD,id)
    }
    if ((info.solids!==undefined && bodies.size!==info.solids) ||
        [...bodies.keys()].some(id=>id>bodies.size) || elementFaces.some(f=>!f.cadId)) throw badTopology()
  } else if (info.topology_sha256!=null || info.topology!=null) throw badTopology()
  for (const face of elementFaces) {
    face.id=maxCAD+sideKey(face.sides[0])
    if (!positive(face.id)) throw invalid()
    byId.set(face.id,face)
  }
}

// 节点是 points 的行下标，单元面是 INP 原编号。面片高亮和支承必须复用同一映射。
export function faceSelection(mesh:TetMesh,ids:number[]):FaceSelection {
  const nodes=new Set<number>(), sides:Side[]=[], used=new Set<number>()
  if (!Array.isArray(ids)) throw badTopology()
  for (const id of ids) {
    const face=mesh.byId.get(id)
    if (!face) throw new Error('面编号不属于当前网格，请重新选择。')
    for (const pair of face.sides) {
      const key=sideKey(pair)
      if (used.has(key)) throw new Error('选区包含重复单元面，请核对 CAD 面与单元面。')
      used.add(key)
      sides.push([...pair])
    }
    for (const row of face.nodes) nodes.add(row)
  }
  return {ids:[...ids],nodes:[...nodes],sides}
}

export function decodeMesh(text:string, info:Summary, topology?:Topology):TetMesh {
  const quadratic = info.element_type==='C3D10'
  if ((!quadratic && info.element_type!=='C3D4') || !positive(info.nodes) ||
      !positive(info.elements) || info.nodes<4) throw invalid()
  const points:number[][]=[], index=new Map<number,number>(), labels=new Set<number>()
  const boundary=new Map<string,{nodes:number[],side:Side}|null>()
  const bodies=connectivity(points)
  const low=[Infinity,Infinity,Infinity], high=[-Infinity,-Infinity,-Infinity]
  let block=''
  for (const raw of text.split('\n')) {
    const line=raw.trim()
    if (!line || line.startsWith('**')) continue
    if (line.startsWith('*')) {
      block=line.split(',')[0].toUpperCase()
      if (block==='*ELEMENT' && !line.toUpperCase().split(',').map(s=>s.replace(/\s/g,'')).includes('TYPE='+info.element_type)) throw invalid()
      continue
    }
    if (block==='*HEADING') continue
    const values=line.replace(/,$/,'').split(',').map(s=>s.trim() ? Number(s) : NaN)
    const label=values[0]
    if (!positive(label) || !values.every(Number.isFinite)) throw invalid()
    if (block==='*NODE') {
      if (index.has(label) || values.length!==4) throw invalid()
      for(let i=0;i<3;i++){
        low[i]=Math.min(low[i],values[i+1])
        high[i]=Math.max(high[i],values[i+1])
      }
      index.set(label,points.length)
      points.push(values)
    } else if (block==='*ELEMENT') {
      if (labels.has(label) || values.length!==(quadratic ? 11 : 5)) throw invalid()
      labels.add(label)
      const cell=values.slice(1).map(id=>{
        const row=index.get(id)
        if (row===undefined) throw invalid()
        return row
      })
      if (new Set(cell).size!==cell.length) throw invalid()
      bodies.add(cell)
      offsets.forEach((order,i)=>{
        const nodes=order.slice(0,quadratic?6:3).map(j=>cell[j])
        const key=nodes.slice(0,3).sort((a,b)=>a-b).join(',')
        const previous=boundary.get(key)
        // 同一内面恰有两个方向相反的侧。相同方向说明单元重复或重叠。
        if (previous===null || (previous && previous.nodes[(previous.nodes.indexOf(nodes[0])+1)%3]!==nodes[2])) throw invalid()
        boundary.set(key,previous ? null : {nodes,side:[label,i+1]})
      })
    } else throw invalid()
  }
  if (points.length!==info.nodes || labels.size!==info.elements) throw invalid()
  bodies.check()
  const span=high.map((x,i)=>x-low[i])
  if (!span.every(v=>Number.isFinite(v)&&v>0)) throw invalid()
  const scale=124/Math.hypot(...span), center=low.map((v,i)=>v+span[i]/2)
  const bounds=[...low,...high]
  const extrema=bounds.map((x,i)=>({
    label:'XYZ'[i%3]+(i<3?' 最小':' 最大')+' · '+Number(x.toPrecision(7))+' mm',
    nodes:new Set<number>(),faces:0,side:i,sides:[] as Side[],
  }))
  const triangles:number[][]=[], elementFaces:ElementFace[]=[], bySide=new Map<number,ElementFace>()
  for (const entry of boundary.values()) {
    if (!entry) continue
    const {nodes,side}=entry
    const face={id:0,body:0,kind:'Element',nodes,sides:[side],firstTriangle:triangles.length}
    bySide.set(sideKey(side),face)
    elementFaces.push(face)
    // 二次单元的显示采用四个子三角形。约束仍按原始完整单元面选择。
    const [a,b,c,ab,bc,ca]=nodes
    if (quadratic) triangles.push([a,ab,ca],[ab,b,bc],[ca,bc,c],[ab,bc,ca])
    else triangles.push(nodes)
    bounds.forEach((x,i)=>{
      const axis=i%3
      if (nodes.every(row=>Math.abs(points[row][axis+1]-x)<=span[axis]*1e-8)) {
        extrema[i].faces++
        extrema[i].sides.push(side)
        for (const row of nodes) extrema[i].nodes.add(row)
      }
    })
  }
  if (!triangles.length) throw invalid()
  const mesh:TetMesh={points,triangles,frame:{center,scale},bounds,
    planes:extrema.filter(p=>p.faces).map(p=>({...p,nodes:Array.from(p.nodes)})),
    faces:[],elementFaces,bySide,byId:new Map(),trianglesPerSide:quadratic?4:1}
  bindFaces(mesh,info,bodies.root,topology)
  return mesh
}
