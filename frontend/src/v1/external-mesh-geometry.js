// C3D10 的节点 5…10 依次对应这六条边，与 surface_support.py 一致。
const tetraEdges=[[0,1],[1,2],[2,0],[0,3],[1,3],[2,3]]
// 按局部坐标正向排列的 C3D8 棱边。另两轴依次取 (--),(+-),(++),(-+)。
const brickAxes=[
  [[0,1],[3,2],[7,6],[4,5]],
  [[0,3],[1,2],[5,6],[4,7]],
  [[0,4],[1,5],[2,6],[3,7]]
]
const brickEdges=brickAxes.flat()
const samples=[[0,0,0]]
for (const a of [1,1/Math.sqrt(3)]) {
  for (const x of [-a,a]) for (const y of [-a,a]) for (const z of [-a,a]) samples.push([x,y,z])
}
const difference=(p,q)=>p.map((x,i)=>x-q[i])
const length=v=>Math.hypot(...v)
const det=(p,q,r)=>p[0]*(q[1]*r[2]-q[2]*r[1])-p[1]*(q[0]*r[2]-q[2]*r[0])+p[2]*(q[0]*r[1]-q[1]*r[0])

// 三线性映射的偏导。先作差可减小整体平移对雅可比的影响。
function derivative([a,b,c,d],u,v) {
  return a.map((value,i)=>(value*(1-u)*(1-v)+b[i]*(1+u)*(1-v)+c[i]*(1+u)*(1+v)+d[i]*(1-u)*(1+v))/8)
}

export function measureExternalCell(type,points) {
  const edge=([i,j])=>difference(points[j],points[i])
  if (type==='C3D8') {
    const [dx,dy,dz]=brickAxes.map(edges=>edges.map(edge))
    const edges=[...dx,...dy,...dz].map(length)
    let minimum=Infinity
    for (const [x,y,z] of samples) {
      const value=det(derivative(dx,y,z),derivative(dy,x,z),derivative(dz,x,y))
      minimum=Number.isFinite(value)?Math.min(minimum,value):NaN
    }
    return {det:minimum,ratio:Math.max(...edges)/Math.min(...edges)}
  }
  const edges=tetraEdges.map(pair=>length(edge(pair)))
  return {det:det(edge([0,1]),edge([0,2]),edge([0,3])),ratio:Math.max(...edges)/Math.min(...edges)}
}

const edgeKey=(a,b)=>a<b?a+','+b:b+','+a

// 与 mesh_quality.py 同一条直边使用同一中点。混合单元不能沿共边引入悬空自由度。
export function checkExternalMidpoints(elements,nodes,issue) {
  const mids=new Map(),edges=new Map()
  for (const [id,{type,refs,line}] of elements) {
    if (type!=='C3D10') continue
    for (const [k,[i,j]] of tetraEdges.entries()) {
      const key=edgeKey(refs[i],refs[j]),mid=refs[4+k]
      const a=nodes.get(refs[i])?.xyz,b=nodes.get(refs[j])?.xyz,m=nodes.get(mid)?.xyz
      if (!a||!b||!m) continue // 缺失节点由连接检查定位。
      const center=a.map((x,n)=>(x+b[n])/2)
      if (length(difference(center,m))>1e-7*length(difference(a,b))) {
        issue(line,'单元 '+id+' 的中间节点 '+mid+' 偏离直边 '+key+' 的中点。')
      }
      if (mids.has(key)&&mids.get(key)!==mid) issue(line,'单元 '+id+' 共边 '+key+' 的中间节点号不一致。')
      if (edges.has(mid)&&edges.get(mid)!==key) issue(line,'单元 '+id+' 的中间节点 '+mid+' 用于多条边。')
      mids.set(key,mid)
      edges.set(mid,key)
    }
  }
  for (const [id,{type,refs,line}] of elements) {
    const corners=type==='C3D10'?refs.slice(0,4):refs
    for (const n of corners) if (edges.has(n)) issue(line,'单元 '+id+' 角点 '+n+' 与二阶中间节点混用。')
    if (type==='C3D10') continue
    for (const [i,j] of type==='C3D8'?brickEdges:tetraEdges) {
      const key=edgeKey(refs[i],refs[j])
      if (mids.has(key)) issue(line,'单元 '+id+' 的一次边 '+key+' 与二阶单元共边，中间节点不匹配。')
    }
  }
}
