import {compareMeshes} from './topology-mapping-view'

const coord=values=>values.map(v=>Number(v.toFixed(5))).join(', ')
const faces=ids=>ids.map(id=>'F'+id).join(' + ')
const sameIds=(a,b)=>a.length===b.length && a.every((id,i)=>id===b[i])
const ordered=rows=>rows.flatMap(r=>r.ids).sort((a,b)=>a-b)
const distance=(a,b)=>Math.hypot(...a.map((x,i)=>x-b[i]))
const near=(a,b)=>distance(a,b)<=1e-5
const rotate=(matrix,point)=>matrix.map(row=>row.reduce((s,x,i)=>s+x*point[i],0))
const axis=row=>{
  const idx=row.findIndex(x=>Math.abs(x)>1-1e-8)
  return idx<0?'('+coord(row)+')':(row[idx]>0?'+':'−')+'XYZ'[idx]
}
const directions=r=>[0,1,2].map(i=>axis(r.map(row=>row[i]))).join(' ')

const limit=1e-5
const vector=v=>Array.isArray(v) && v.length===3 && v.every(Number.isFinite)
const count=n=>Number.isSafeInteger(n) && n>0
const within=(n,max)=>Number.isFinite(n) && n>=0 && n<=max
const move=(pose,p)=>rotate(pose.rotation,p).map((x,i)=>x+pose.translation_mm[i])

function rigid({rotation:r,translation_mm:t}) {
  if (!vector(t) || !Array.isArray(r) || r.length!==3 || !r.every(vector)) return false
  const [a,b,c]=r
  const cross=a.map((_,i)=>a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3])
  return r.every(v=>Math.abs(Math.hypot(...v)-1)<=1e-8) && distance(cross,c)<=1e-8
}

function occFace(mesh,face) {
  return face.ids.length===1 && mesh.byId.get(face.ids[0])?.kind===face.kind &&
    vector(face.center_mm) && vector(face.point_mm) && vector(face.axis) &&
    Math.abs(Math.hypot(...face.axis)-1)<=1e-7 && Number.isFinite(face.area_mm2) &&
    face.area_mm2>0 && within(face.max_corner_mm,limit)
}

// 曲面质心可能不在面上。对应点、该点的外法向、边界与原件重合面积须分别核对。
function occMatch({source,target,occ},pose) {
  if (!occ || !count(occ.surface_samples) || occ.surface_samples<6 || occ.boundary_samples!==17*occ.edges ||
      !count(occ.loops) || !count(occ.edges) || occ.edges<occ.loops ||
      occ.tolerance_mm!==limit || !within(occ.max_surface_mm,limit) ||
      !within(occ.max_boundary_mm,limit) || !within(occ.max_normal_error,1e-5) ||
      !Number.isFinite(occ.common_area_mm2) || occ.common_area_mm2<=0) return false
  return distance(move(pose,source.point_mm),target.point_mm)<=occ.max_surface_mm+1e-10 &&
    distance(rotate(pose.rotation,source.axis),target.axis)<=occ.max_normal_error+1e-10 &&
    [source,target].every(({area_mm2:a})=>Math.abs(a-occ.common_area_mm2)<=1e-7*Math.max(a,occ.common_area_mm2))
}

// 每个候选必须落在登记的目标连通体。逐面复核中心和法向，不能以全体面并集替代。
export function checkInstances(meshes,result) {
  const {instances,pairs,positions}=result
  const invalid=()=>{throw Error('实例、方向或面归属不符，请重新配对。')}
  const belongs=(i,ids,body)=>ids.length && ids.every(id=>meshes[i].byId.get(id)?.body===body)
  const bodies=meshes.map(mesh=>{
    const counts=new Map()
    for (const {body,kind} of mesh.faces) {
      const info=counts.get(body) || {faces:0,curved:false}
      info.faces++
      if (kind!=='Plane' && kind!=='Cylinder') info.curved=true
      counts.set(body,info)
    }
    return counts
  })
  if (!instances.length || !sameIds(ordered(instances),result.source.support.ids) ||
      new Set(instances.map(row=>row.source_body)).size!==instances.length ||
      (pairs.length && (pairs.length!==instances.length ||
        new Set(pairs.map(p=>p.target_body)).size!==pairs.length))) invalid()
  for (const row of instances) {
    const group=positions.filter(p=>p.source.body===row.source_body)
    if (!belongs(0,row.ids,row.source_body) || !sameIds(ordered(group.map(p=>p.source)),row.ids) ||
        row.options.some(o=>!belongs(1,o.ids,o.target_body))) invalid()
    const body=bodies[0].get(row.source_body)
    const badEvidence=()=>{throw Error('实例 '+row.source_body+' 的曲面或边界证据不完整或超差，请重新核对原件。')}
    if (row.occ===true) {
      if (!body || group.some(p=>!occFace(meshes[0],p.source)) ||
          row.options.some(o=>!rigid(o) || o.occ_faces!==body.faces ||
            o.occ_faces!==bodies[1].get(o.target_body)?.faces)) badEvidence()
    } else if (body?.curved || group.some(p=>p.occ || p.source.point_mm || p.target?.point_mm) ||
        row.options.some(o=>o.occ_faces || bodies[1].get(o.target_body)?.curved)) badEvidence()
    if (!pairs.length) {
      if (group.some(p=>p.target)) invalid()
      continue
    }
    const pair=pairs.find(p=>p.source_body===row.source_body)
    const pose=row.options.find(o=>o.transform_sha256===pair?.transform_sha256 && o.target_body===pair.target_body)
    if (!pose || group.some(p=>p.target?.body!==pose.target_body) ||
        !sameIds(ordered(group.map(p=>p.target)),pose.ids)) invalid()
    for (const position of group) {
      const {source,target}=position
      if (row.occ && (!occFace(meshes[1],target) || !occMatch(position,pose))) badEvidence()
      const center=move(pose,source.center_mm)
      const normal=rotate(pose.rotation,source.axis)
      if (target.kind!==source.kind || !near(center,target.center_mm) ||
          !(near(normal,target.axis) || (!row.occ && source.kind==='Cylinder' && near(normal,target.axis.map(x=>-x))))) invalid()
    }
  }
}

export function pairInstances(view,root,meshes,result,cards,proceed) {
  const E=view.esc,items=result.instances
  const blocked=result.instance_coverage!==items.length+'/'+items.length
  const rows=items.map((r,i)=>`<tr>
    <td><button type="button" class="btn" data-instance-locate="${i}">${view.ico('locate',14)}实例 ${r.source_body}</button></td>
    <td>${E(faces(r.ids))}</td>
    <td><select data-instance-pair="${r.source_body}" aria-label="来源实例 ${r.source_body} 的目标与方向">
      <option value="">${r.options.length?'请选择实例和方向':'缺失'}</option>
      ${r.options.map(o=>`<option value="${E(o.transform_sha256)}">实例 ${o.target_body} · ${E(faces(o.ids))} · ${E(directions(o.rotation))}</option>`).join('')}
    </select></td></tr>`).join('')
  root.innerHTML=`<div class="ve-row"><b>实体映射</b>
    <strong data-instance-coverage class="${blocked?'ve-red':'ve-green'}">${E(result.instance_coverage)}</strong>
    <span class="ve-sub">可配对的支承实例 · 逐一核对目标和 XYZ 方向</span>
    <div class="ve-fill"></div><div class="ve-row tm-tools"></div></div>
    ${cards}
    <div class="tm-review"><div class="tm-table ve-scroll"><table class="ve-table">
      <thead><tr><th>来源</th><th>支承面</th><th>目标实例 · 面 · 方向</th></tr></thead>
      <tbody>${rows}</tbody></table></div><div class="tm-info" aria-live="polite"></div></div>
    <div class="ve-red" role="alert"></div>
    <div class="ve-act">${view.button('close','取消','','btn')}
      <button class="primary" data-instance-check disabled>核对支承面</button></div>`
  const selects=[...root.querySelectorAll('[data-instance-pair]')]
  const alert=root.querySelector('[role=alert]')
  const next=root.querySelector('[data-instance-check]')
  const choice=i=>items[i].options.find(o=>o.transform_sha256===selects[i].value)
  const viewer=compareMeshes(root,meshes,(side,id)=>{
    const i=items.findIndex((item,i)=>(side?choice(i):item)?.ids.includes(id))
    if (i>=0) selects[i].focus()
  })
  function locate(i) {
    const item=items[i],option=choice(i)
    selects.forEach((s,j)=>s.closest('tr').classList.toggle('ve-on',i===j))
    viewer.show({label:'实例 '+item.source_body,source:item.ids,center:item.center_mm,
      targetLabel:option?'实例 '+option.target_body:undefined,
      targetCenter:option?.center_mm,target:option?.ids||[],pending:!option})
    const lines=['来源实例 '+item.source_body+' · '+faces(item.ids),
      '包围盒中心 ('+coord(item.center_mm)+') mm',
      item.complete?item.regions+' 个完整区域 · '+item.adjacencies+' 组相邻区域':'实体边界无法完整核实']
    if (option) {
      lines.push('目标实例 '+option.target_body+' · '+faces(option.ids),
        '包围盒中心 ('+coord(option.center_mm)+') mm',
        '平移 ('+coord(option.translation_mm)+') mm',
        '旋转矩阵　'+option.rotation.map(row=>'('+coord(row)+')').join(' '))
      if (item.occ) lines.push('OCC 已核对 '+option.occ_faces+' 个原件面及其边界。请继续逐面复核支承。')
    } else if (item.options.length) {
      lines.push('可选目标　'+[...new Set(item.options.map(o=>'实例 '+o.target_body))].join('、'),
        '方向依次表示来源 X、Y、Z 轴在目标坐标系中的方向。请核对装配位置和安装意图。')
    } else lines.push(item.occ?'未找到曲面、边界和邻接关系均一致的目标实例。':'未找到边界和邻接关系一致的目标实例。')
    root.querySelector('.tm-info').replaceChildren(...lines.map((line,j)=>{
      const element=document.createElement(j?'p':'strong')
      element.textContent=line
      return element
    }))
  }
  function update() {
    const targets=items.map((_,i)=>choice(i)?.target_body).filter(Boolean)
    const duplicate=new Set(targets).size!==targets.length
    next.disabled=blocked || duplicate || targets.length!==items.length
    alert.textContent=blocked?'实例覆盖不足，无法一一配对。请检查目标是否缺件或几何已变化。':
      duplicate?'目标实例重复，请重新配对。':''
  }
  selects.forEach((s,i)=>{
    s.onfocus=()=>locate(i)
    s.onchange=()=>{locate(i);update()}
    s.closest('tr').querySelector('button').onclick=()=>s.focus()
  })
  next.onclick=async()=>{
    if (next.disabled) return
    next.disabled=true
    selects.forEach(s=>s.disabled=true)
    try {
      await proceed(items.map(({source_body},i)=>{
        const {target_body,transform_sha256}=choice(i)
        return {source_body,target_body,transform_sha256}
      }))
    } catch(e) {
      selects.forEach(s=>s.disabled=false)
      update()
      alert.textContent=e.message
    }
  }
  locate(Math.max(0,items.findIndex(item=>!item.options.length)))
  update()
  return viewer
}
