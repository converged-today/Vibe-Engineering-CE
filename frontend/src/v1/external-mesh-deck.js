import {maxBytes} from './external-mesh-check.js'
import {fingerprint} from './portable.js'

// 按 INP 的单元侧编号。二次三角形先列三个角点，再列沿边的中点。
const sides={
  C3D4:[[0,1,2],[0,1,3],[1,2,3],[0,2,3]],
  C3D10:[[0,1,2,4,5,6],[0,1,3,4,8,7],[1,2,3,5,9,8],[0,2,3,6,9,7]],
  C3D8:[[0,1,2,3],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]]
}
const key=nodes=>nodes.slice().sort((a,b)=>a-b).join(',')
const diff=(a,b)=>a.map((x,i)=>x-b[i])
const crossLength=([x,y,z],[u,v,w])=>Math.hypot(y*w-z*v,z*u-x*w,x*v-y*u)
const number=x=>Number.isFinite(x) && (x===0||Math.abs(x)>=1e-30&&Math.abs(x)<=1e30)
const digest=x=>typeof x==='string' && /^[0-9a-f]{64}$/.test(x)
const fail=message=>{throw Error(message)}

function topology({nodes,elements,scale}) {
  if (nodes.size>12000 || elements.size>30000) fail('本机求解最多支持 12000 个节点和 30000 个单元。')
  const points=new Map(),faces=new Map(),links=new Map()
  for (const [id,{xyz}] of nodes) {
    const mm=xyz.map(x=>x*scale)
    if (id>999999999 || !mm.every(number)) fail('请核对节点号（最多 9 位）及换算到 mm 的坐标范围。')
    points.set(id,mm)
  }
  for (const [id,{type,refs}] of elements) {
    if (id>999999999) fail('本机求解的单元号最多 9 位。')
    links.set(id,[])
    for (const indices of sides[type]) {
      const face=key(indices.map(i=>refs[i]))
      const other=faces.get(face)
      if (other===0) fail('检测到超过两个单元共用的面 · '+face)
      if (other) {
        links.get(other).push(id)
        links.get(id).push(other)
      }
      faces.set(face,other?0:id)
    }
  }
  return {points,faces,links}
}

// 均匀面力的一致节点权重 ∫ Nᵢ dA。四边形使用 2×2 高斯积分，保留畸变引起的权重差。
function surfaceWeights(points,tag) {
  const [a,b,c,d]=points
  if (points.length!==4) {
    const area=crossLength(diff(b,a),diff(c,a))/2
    if (!Number.isFinite(area) || area<=0) fail('无效的单元面面积 · '+tag)
    const w=area/3
    return points.length===6?[0,0,0,w,w,w]:[w,w,w]
  }
  const weights=[0,0,0,0],g=1/Math.sqrt(3)
  const du0=diff(b,a),du1=diff(c,d),dv0=diff(d,a),dv1=diff(c,b)
  const tangent=(p,q,s)=>p.map((x,i)=>(x*(1-s)+q[i]*(1+s))/4)
  for (const u of [-g,g]) for (const v of [-g,g]) {
    const j=crossLength(tangent(du0,du1,v),tangent(dv0,dv1,u))
    if (!Number.isFinite(j) || j<=0) fail('无效的单元面面积 · '+tag)
    const shape=[(1-u)*(1-v),(1+u)*(1-v),(1+u)*(1+v),(1-u)*(1+v)]
    shape.forEach((n,i)=>{weights[i]+=n/4*j})
  }
  return weights
}

function region(mesh,topo,choice,label) {
  const group=mesh.groups.get(choice)
  if (!group || !['NSET','SURFACE'].includes(group.kind)) fail('请选择'+label+'的节点集或表面集。')
  const weights=new Map(),faces=new Set()
  if (group.kind==='NSET') {
    for (const id of group.items.keys()) weights.set(id,1)
  } else {
    for (const row of group.items.keys()) {
      const [name,side]=row.split(',')
      const ids=mesh.groups.get('ELSET:'+name)?.items.keys()??[Number(name)]
      for (const id of ids) {
        const {type,refs}=mesh.elements.get(id)
        const nodes=sides[type][Number(side[1])-1].map(i=>refs[i])
        if (topo.faces.get(key(nodes))!==id) fail(label+'含内部面 · '+id+' / '+side)
        const tag=id+','+side
        if (faces.has(tag)) fail(label+'重复引用单元面 · '+tag)
        faces.add(tag)
        const values=surfaceWeights(nodes.map(n=>topo.points.get(n)),tag)
        nodes.forEach((node,i)=>weights.set(node,(weights.get(node)??0)+values[i]))
      }
    }
  }
  const total=[...weights.values()].reduce((a,b)=>a+b,0)
  if (!Number.isFinite(total) || total<=0) fail(label+'为空或范围无效。')
  return {choice,weights,faces,total}
}

// 固定 XYZ 至少需要三个不共线的节点。仅沿共面单元传递刚性，避免点接触或边接触冒充连续实体。
function checkBodies(mesh,{points,links},fixed) {
  const remaining=new Set(links.keys()),used=new Set()
  for (const first of remaining) {
    const todo=[first],supports=new Set()
    remaining.delete(first)
    while (todo.length) {
      const id=todo.pop()
      for (const n of mesh.elements.get(id).refs) {
        if (fixed.has(n)) supports.add(n)
        used.add(n)
      }
      for (const other of links.get(id)) if (remaining.delete(other)) todo.push(other)
    }
    const [a,...rest]=[...supports].map(i=>points.get(i))
    const vectors=rest.map(p=>diff(p,a))
    const length=v=>Math.hypot(...v)
    const axis=vectors.reduce((best,v)=>length(best)<length(v)?v:best,[0,0,0])
    if (!vectors.some(v=>crossLength(v,axis)>1e-10*length(v)*length(axis)))
      fail('单元 '+first+' 所在实体的固定支承不足，至少需要三个不共线节点。')
  }
  if (used.size!==points.size) fail('存在未连接到单元的孤立节点。')
}

const properties=['elset','young_mpa','poisson','density_kg_m3']
export const bindingMaterials=spec=>spec.schema===1?[spec]:spec.materials

function assignMaterials(mesh,spec,modal) {
  const legacy=spec.schema===1
  const materials=bindingMaterials(spec)
  if (!Array.isArray(materials) || !materials.length || materials.length>64)
    fail('请选择 1 至 64 个材料单元集，覆盖全部单元。')
  if (legacy!==(mesh.report.element_type==='C3D4' && materials.length===1) ||
      (legacy?'materials' in spec:properties.some(k=>k in spec))) fail('材料绑定版本与单元类型或材料字段不一致。')
  const assigned=new Map()
  for (const [i,row] of materials.entries()) {
    const label='第 '+(i+1)+' 行材料'
    if (!row || typeof row!=='object' || !legacy && Object.keys(row).some(k=>!properties.includes(k)))
      fail(label+'字段无效。')
    const {elset,young_mpa,poisson,density_kg_m3}=row
    const group=typeof elset==='string' && mesh.groups.get('ELSET:'+elset)
    if (!group?.items.size) fail(label+'须选择有效单元集，覆盖全部单元。')
    if (!number(young_mpa) || young_mpa<=0 || !number(poisson) || poisson<=-1 || poisson>=0.5)
      fail(label+' '+elset+' · 请输入正弹性模量和大于 −1、小于 0.5 的泊松比。')
    if (modal && (!number(density_kg_m3) || density_kg_m3<=0 || !number(density_kg_m3*1e-12)))
      fail(label+' '+elset+' · 模态分析须输入正密度，单位 kg/m³。')
    if (!modal && 'density_kg_m3' in row) fail(label+' · 静力绑定不使用密度。')
    for (const id of group.items.keys()) {
      const other=assigned.get(id)
      if (other!==undefined) fail(label+' '+elset+' 与第 '+(other+1)+' 行 '+materials[other].elset+' 重叠 · 单元 '+id)
      assigned.set(id,i)
    }
  }
  for (const id of mesh.elements.keys()) if (!assigned.has(id))
    fail('材料未覆盖全部单元，遗漏单元 '+id+' 等 '+(mesh.elements.size-assigned.size)+' 个。')
  return {materials,assigned}
}

export async function prepareExternal(mesh,spec) {
  const {schema,source_sha256,unit,analysis,fixed,load,force_n,modes}=spec
  if (![1,2].includes(schema) || mesh.report.errors || !digest(source_sha256) || unit!==mesh.report.unit)
    fail('原件、单位或检查摘要不符，请重新导入。')
  const modal=analysis==='frequency'
  if (!modal && analysis!=='static') fail('请选择静力或模态分析。')
  if (modal?('load' in spec || 'force_n' in spec):'modes' in spec) fail('分析类型与绑定条件不一致。')
  const {materials,assigned}=assignMaterials(mesh,spec,modal)
  const topo=topology(mesh)
  const support=region(mesh,topo,fixed,'固定支承')
  checkBodies(mesh,topo,support.weights)
  const dofs=support.weights.size*3
  let applied
  if (modal) {
    if (!Number.isInteger(modes) || modes<1 || modes>24 || modes>=mesh.nodes.size*3-dofs)
      fail('模态阶数须为 1 至 24 的整数，且小于剩余自由度数。')
  } else {
    applied=region(mesh,topo,load,'合力')
    for (const n of applied.weights.keys()) if (support.weights.has(n)) fail('合力与固定支承重叠 · 节点 '+n)
    if (!Array.isArray(force_n) || force_n.length!==3 || ![...force_n].every(number) || !force_n.some(Boolean))
      fail('请填写 X、Y、Z 三个分量，合力不能为零。')
  }
  // 只输出已检查的数值和固定关键字。原件哈希、单位和集合名进入输入身份，原文不复制。
  const legacy=schema===1
  const lines=['** VE EXTERNAL '+schema+' '+source_sha256+' '+unit]
  for (const m of materials) lines.push('** ELSET '+m.elset+(!legacy && modal?' KG/M3 '+m.density_kg_m3:''))
  lines.push('** FIXED '+fixed)
  if (legacy && modal) lines.push('** KG/M3 '+spec.density_kg_m3)
  if (!modal) lines.push('** LOAD '+load+' N '+force_n.join(','))
  lines.push('*NODE')
  for (const [id,xyz] of topo.points) lines.push([id,...xyz].join(','))
  const suffix=i=>legacy?'':String(i+1)
  let previous
  for (const [id,{type,refs}] of mesh.elements) {
    const header='*ELEMENT,TYPE='+type+',ELSET=BODY'+suffix(assigned.get(id))
    if (previous!==header) lines.push(header)
    previous=header
    lines.push([id,...refs].join(','))
  }
  for (const [i,m] of materials.entries()) {
    const tag=suffix(i)
    lines.push('*MATERIAL,NAME=MAT'+tag,'*ELASTIC',m.young_mpa+','+m.poisson)
    // kg/m³ → t/mm³，与 N、mm、s、MPa 配套。
    if (modal) lines.push('*DENSITY',String(m.density_kg_m3*1e-12))
    lines.push('*SOLID SECTION,ELSET=BODY'+tag+',MATERIAL=MAT'+tag)
  }
  lines.push('*BOUNDARY')
  for (const n of support.weights.keys()) lines.push(n+',1,3')
  lines.push('*STEP')
  if (modal) lines.push('*FREQUENCY',String(modes))
  else {
    lines.push('*STATIC','*CLOAD')
    for (const [n,weight] of applied.weights) {
      if (weight===0) continue // 二次三角形角点仍属于选区，均布载荷的积分为零。
      force_n.forEach((value,i)=>{
        if (!value) return
        const f=value*(weight/applied.total)
        if (!number(f)||!f) fail('分配到节点 '+n+' 的载荷超出可用范围。')
        lines.push([n,i+1,f].join(','))
      })
    }
  }
  lines.push('*NODE FILE','U')
  if(Object.hasOwn(spec,'stress')){
    if(modal||spec.stress!==true)fail('应力输出只适用于静力分析。')
    lines.push('*EL FILE','S')
  }
  lines.push('*END STEP','')
  const content=lines.join('\n')
  if (content.length>maxBytes || lines.length>50000) fail('重建后的求解输入超过 2 MiB 或 50000 行。')
  const input=await fingerprint(new TextEncoder().encode(content))
  const name='外部网格-'+source_sha256.slice(0,12)+'-'+analysis+'.inp'
  return {support,applied,content,name,input,dofs}
}

export function verifyExternalModel(prepared,mesh,spec,model) {
  const types=mesh.report.element_types??[mesh.report.element_type]
  if (!model || typeof model.model_id!=='string' || !/^model-[0-9a-f]{32}$/.test(model.model_id) ||
      model.name!==prepared.name || model.input_sha256!==prepared.input || !digest(model.normalized_sha256) ||
      model.analysis!==spec.analysis || model.modes!==(spec.analysis==='static'?0:spec.modes) ||
      model.nodes!==mesh.nodes.size || model.elements!==mesh.elements.size ||
      model.constrained_dofs!==prepared.dofs || !Array.isArray(model.element_types) ||
      model.element_types.length!==types.length || types.some((type,i)=>model.element_types[i]!==type))
    fail('冻结模型与当前的输入、网格或支承不一致。')
}
