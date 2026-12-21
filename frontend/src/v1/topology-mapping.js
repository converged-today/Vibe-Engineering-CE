import {fingerprint,getBytes} from './portable.js'
import {decodeMesh,faceSelection,sideKey} from './step-geometry'
import {compareMeshes} from './topology-mapping-view'
import {pairInstances,checkInstances} from './assembly-mapping.js'
import './topology-mapping.css'

const reader=new TextDecoder('utf-8',{fatal:true})
const ordered=ids=>[...ids].sort((a,b)=>a-b)
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const numbers=ids=>ids.map(i=>'F'+i).join(' + ')
const coord=p=>p.map(x=>Number(x.toFixed(5))).join(', ')
const invalid=()=>Error('映射依据或网格已变化，请重新复核。')

function reference({record,version:v}) {
  if (!Number.isInteger(v.solids) || v.solids<1 || !v.topology || (v.support && v.support.mesh_id!==v.mesh_id))
    throw Error('请使用有面拓扑的实体网格，核对原支承所属版本。')
  return {mesh_id:v.mesh_id,input_sha256:record.source.blob_sha256,
    mesh_sha256:v.mesh.blob_sha256,topology_sha256:v.topology.blob_sha256,
    source_unit:v.source_unit,element_type:v.element_type,elements:v.elements,nodes:v.nodes}
}

async function readMesh(workspace,entry) {
  const ref=reference(entry)
  const [inp,topology]=await Promise.all([ref.mesh_sha256,ref.topology_sha256,ref.input_sha256]
    .map(hash=>getBytes(workspace,hash)))
  return decodeMesh(reader.decode(inp),entry.version,JSON.parse(reader.decode(topology)))
}

async function selection(mesh,ids) {
  const fixed=faceSelection(mesh,ids)
  const sides=fixed.sides.sort((a,b)=>a[0]-b[0]||a[1]-b[1])
  const nodes=ordered(fixed.nodes.map(i=>mesh.points[i][0]))
  const mids=new Set()
  for (const side of sides) {
    const face=mesh.bySide.get(sideKey(side))
    for (const i of face.nodes.slice(3)) mids.add(mesh.points[i][0])
  }
  const digest=value=>fingerprint(new TextEncoder().encode(JSON.stringify(value)))
  return {nodes:nodes.length,sides:sides.length,mids:mids.size,dofs:nodes.length*3,
    corners:nodes.length-mids.size,corner_sha256:await digest(nodes.filter(n=>!mids.has(n))),
    mid_sha256:await digest(ordered(mids)),
    selection_sha256:await digest([ordered(ids),sides,nodes]),
    dof_sha256:await digest(nodes.map(n=>[n,1,3]))}
}

async function verify(mesh,expected) {
  const actual=await selection(mesh,expected.ids)
  if (Object.keys(actual).some(k=>actual[k]!==expected[k])) throw invalid()
}

async function request(workspace,spec,signal) {
  const response=await fetch('/api/personal/topology-mapping',{
    method:'POST',signal,cache:'no-store',body:JSON.stringify(spec),
    headers:{'X-VE-Workspace':workspace,'Content-Type':'application/json'}})
  if (response.headers.get('X-VE-Workspace')!==workspace) throw Error('工作区已切换或本机服务不支持映射。')
  const result=await response.json()
  if (!response.ok) throw Error(typeof result.detail==='string'?result.detail:'无法复核支承，请核对网格版本。')
  for (const role of ['source','target'])
    if (Object.keys(spec[role]).some(k=>spec[role][k]!==result[role][k])) throw invalid()
  if (!['step-support-v1','step-assembly-support-v1'].includes(result.algorithm) || !equal(result.source.support.ids,spec.ids) ||
      result.source.support.selection_sha256!==spec.selection_sha256) throw invalid()
  return result
}

function summary(region) {
  return region.sides+' 个单元侧 · '+region.nodes+' 节点（含 '+region.mids+' 中间节点） · '+region.dofs+' 自由度'
}

const measure=n=>Number(n.toPrecision(5))
const kindName=kind=>({'BSpline surface':'B 样条曲面',Plane:'平面',Cylinder:'圆柱面'})[kind] || kind

function occEvidence({source,target,occ}) {
  const block=document.createElement('div')
  block.dataset.freeformEvidence=''
  const lines=[
    'OCC · '+kindName(source.kind)+' · '+occ.loops+' 个边界环 · '+occ.edges+' 条边',
    '重合面积 '+Number(occ.common_area_mm2.toFixed(5))+' mm² · 容差 '+measure(occ.tolerance_mm)+' mm',
    '面内 '+occ.surface_samples+' 点 · 最大偏差 '+measure(occ.max_surface_mm)+' mm',
    '边界 '+occ.boundary_samples+' 点 · 最大偏差 '+measure(occ.max_boundary_mm)+' mm',
    '最大法向差 '+measure(occ.max_normal_error)+' · 网格角点最大偏差（来源 / 目标）'+
      measure(source.max_corner_mm)+' / '+measure(target.max_corner_mm)+' mm',
    '来源点 ('+coord(source.point_mm)+') mm',
    '目标点 ('+coord(target.point_mm)+') mm']
  for (const text of lines) {
    const p=document.createElement('p')
    p.textContent=text
    block.append(p)
  }
  return block
}

function comparison(view,entries,result) {
  const E=view.esc
  const cards=entries.map(({node,record,version},index)=>{
    const item=index===0?result.source:result.target
    return `<section><div class="ve-row"><span class="ve-tag">${index?'目标':'来源'} · M${record.versions.indexOf(version)+1}</span>
      <strong>${E(node.name)}</strong><span class="ve-sub">${E(version.element_type)}</span></div>
      <div class="tm-stage"></div><div class="ve-sub">${index && result.instances && !result.pairs.length?'选择配对后核对支承范围':E(summary(item.support))}</div></section>`
  }).join('')
  return `<div class="ve-grid tm-compare">${cards}</div>`
}

function panel(view,entries,result) {
  const E=view.esc
  const {positions,missing,coverage}=result
  const rows=positions.map((row,i)=>`<tr data-mapping-row="${E(row.label)}">
    <td><button class="btn" data-locate="${i}" aria-label="定位 ${E(row.label)}">${view.ico('locate',14)}${E(row.label)}</button></td>
    <td>${E(numbers(row.source.ids))}</td><td>${row.target?E(numbers(row.target.ids)):'—'}</td>
    <td class="${row.target?'':'ve-red'}">${E(row.status)}</td>
    <td>${!row.target?'需重选':!result.instances && row.status==='唯一匹配'?'已匹配':
      `<button class="btn" data-mapping-reselect="${i}" aria-pressed="false">重选</button>`}</td></tr>`).join('')
  return `<div class="ve-row">
      <b>换版检查</b><strong data-mapping-coverage class="${missing.length?'ve-red':'ve-green'}">${E(coverage)}${missing.length?' · '+E(missing.join('、'))+' 需重选':''}</strong>
      <span class="ve-sub">按安装位置计数 · 固定 XYZ 三向平移</span>
      <div class="ve-fill"></div><div class="ve-row tm-tools"></div></div>
    ${comparison(view,entries,result)}
    <div class="tm-review"><div class="tm-table ve-scroll"><table class="ve-table">
      <thead><tr><th>位置</th><th>来源面</th><th>目标候选</th><th>映射</th><th>复核</th></tr></thead><tbody>${rows}</tbody>
    </table></div><div class="tm-info" aria-live="polite"></div></div>
    <div class="ve-red" role="alert"></div>
    <div class="ve-act"><label><input type="checkbox" data-mapping-confirm disabled> 已逐项核对同一零件、坐标、安装方向和支承范围</label>
      ${result.instances?'<button class="btn" data-instance-back>重新配对</button>':''}
      ${view.button('close','取消','','btn')}<button class="primary" data-mapping-apply disabled>应用支承</button></div>`
}

function setup(view,root,entries,meshes,result,apply,renderers,back) {
  const {positions,missing}=result
  root.innerHTML=panel(view,entries,result)
  const viewer=compareMeshes(root,meshes,(index,id)=>{
    const row=positions.findIndex(p=>(index?p.target:p.source)?.ids.includes(id))
    if (row<0) return
    locate(row)
    rows[row].scrollIntoView({block:'nearest'})
  })
  renderers.push(viewer)
  const confirm=root.querySelector('[data-mapping-confirm]')
  const go=root.querySelector('[data-mapping-apply]')
  const error=root.querySelector('[role=alert]')
  const reset=root.querySelector('[data-instance-back]')
  if (reset) reset.onclick=()=>{if (!busy) back()}
  const previous=entries[1].version.support?.ids||[]
  const projected=new Set(result.target.support.ids)
  const dropped=previous.filter(id=>!projected.has(id))
  if (dropped.length) error.textContent='映射将移除目标已有支承面 '+numbers(dropped)+'，请返回目标网格单独核对。'
  const chosen=new Map()
  const rows=root.querySelectorAll('[data-mapping-row]')
  let busy=false
  function update() {
    confirm.disabled=busy || missing.length>0 || dropped.length>0 || chosen.size!==positions.length
    go.disabled=confirm.disabled || !confirm.checked
    if (reset) reset.disabled=busy
    for (const btn of root.querySelectorAll('[data-mapping-reselect]')) btn.disabled=busy
  }
  function locate(i) {
    const {label,source,target,status,alternatives,occ}=positions[i]
    rows.forEach((tr,index)=>tr.classList.toggle('ve-on',index===i))
    viewer.show({label,center:source.point_mm??source.center_mm,targetCenter:target?.point_mm??target?.center_mm,
      source:source.ids,target:target?.ids||[],
      targetLabel:target?.body?'B'+target.body+'·'+numbers(target.ids):undefined})
    const detail=root.querySelector('.tm-info')
    const lines=[label+' · '+status]
    if (occ) {
      lines[0]+=' · 实例 '+source.body+' → 实例 '+target.body
    } else {
      const assembly=result.instances && target
      if (assembly) lines.push('实例 '+source.body+' → 实例 '+target.body,
        '目标中心 ('+coord(target.center_mm)+') mm · '+(target.kind==='Plane'?'外法向':'轴线')+' ('+coord(target.axis)+')')
      lines.push((assembly?'来源':'')+'中心 ('+coord(source.center_mm)+') mm',
        (source.kind==='Cylinder'?'轴线':'外法向')+' ('+coord(source.axis)+')',
        source.kind==='Cylinder'?'半径 '+Number(source.radius_mm.toFixed(5))+' mm · 孔深 '+Number(source.length_mm.toFixed(5))+' mm':
          '面积 '+Number(source.area_mm2.toFixed(5))+' mm²')
    }
    lines.push('来源　'+summary(source),target?'目标　'+summary(target):'无法核实该安装位置，已阻止应用。')
    if (alternatives.length) lines.push('对称候选　'+alternatives.map(numbers).join('、')+'。仅可重选与来源位置一致的面。')
    if (status==='拆分') lines.push('请核对全部拆分面，完整并集只计一个安装位置。')
    detail.replaceChildren(...lines.map((text,j)=>{
      const line=document.createElement(j===0?'strong':'p')
      line.textContent=text
      return line
    }))
    if (occ) detail.firstElementChild.after(occEvidence(positions[i]))
    detail.scrollTop=0
    const evidence=document.createElement('details')
    evidence.innerHTML='<summary>单元侧、节点与自由度</summary>'
    evidence.ontoggle=()=>{
      if (!evidence.open || evidence.childElementCount>1) return
      for (const [index,group] of [source,target].entries()) {
        if (!group) continue
        const mesh=meshes[index],fixed=faceSelection(mesh,group.ids)
        const mids=new Set(fixed.sides.flatMap(side=>mesh.bySide.get(sideKey(side)).nodes.slice(3)))
        const pre=document.createElement('pre')
        pre.textContent=[(index?'目标':'来源')+' · '+numbers(group.ids),
          ...(occ?['质心 ('+coord(group.center_mm)+') mm · 面积 '+Number(group.area_mm2.toFixed(5))+' mm²',
            '对应点 ('+coord(group.point_mm)+') mm · 外法向 ('+coord(group.axis)+')']:
            ['中心 ('+coord(group.center_mm)+') mm · '+(group.kind==='Plane'?'外法向':'轴线')+' ('+coord(group.axis)+')']),
          '单元侧　'+fixed.sides.map(([e,s])=>'E'+e+'/S'+s).join('、'),
          '角点　'+ordered(fixed.nodes.filter(i=>!mids.has(i)).map(i=>mesh.points[i][0])).join('、'),
          '中间节点　'+(ordered([...mids].map(i=>mesh.points[i][0])).join('、')||'无'),
          '固定节点（每节点 1–3）　'+ordered(fixed.nodes.map(i=>mesh.points[i][0])).join('、'),
          '选区 SHA-256　'+group.selection_sha256,
          '自由度 SHA-256　'+group.dof_sha256].join('\n')
        evidence.append(pre)
      }
    }
    detail.append(evidence)
  }
  positions.forEach((row,i)=>{
    const tr=rows[i]
    tr.querySelector('[data-locate]').onclick=()=>locate(i)
    if (!result.instances && row.status==='唯一匹配') chosen.set(i,row.target.ids)
    const button=tr.querySelector('[data-mapping-reselect]')
    if (button) button.onclick=()=>{
      if (busy) return
      locate(i)
      if (chosen.has(i)) chosen.delete(i)
      else chosen.set(i,row.target.ids)
      button.setAttribute('aria-pressed',String(chosen.has(i)))
      button.textContent=chosen.has(i)?'已重选':'重选'
      confirm.checked=false
      update()
    }
  })
  const first=positions.findIndex(r=>!r.target)
  locate(Math.max(0,first))
  confirm.onchange=update
  go.onclick=async()=>{
    if (go.disabled || busy || !confirm.checked || missing.length || dropped.length || chosen.size!==positions.length) return
    busy=true
    update()
    error.textContent=''
    try {
      await apply(positions.map(({label},i)=>({label,ids:[...chosen.get(i)]})))
      if (root.isConnected) view.close()
    } catch(e) {
      error.textContent=e.message
      confirm.checked=false
      busy=false
      update()
    }
  }
  update()
}

async function verifyPreview(meshes,result) {
  const missing=result.positions.filter(r=>!r.target).map(r=>r.label)
  const total=result.positions.length
  if (!total || result.reviewed!==false || !equal(missing,result.missing) ||
      result.coverage!==(total-missing.length)+'/'+total ||
      new Set(result.positions.map(r=>r.label)).size!==total) throw invalid()
  for (const [i,key] of ['source','target'].entries()) {
    const groups=result.positions.map(r=>r[key]).filter(Boolean)
    const all=ordered(groups.flatMap(g=>g.ids))
    if (!equal(all,result[key].support.ids)) throw invalid()
    await verify(meshes[i],result[key].support)
    for (const group of groups) await verify(meshes[i],group)
  }
}

export function openTopologyMapping(view,{source,target,onApply}) {
  const workspace=view.session.workspace, owner=view.s
  const entries=[source,target]
  const state=()=>JSON.stringify(entries.map(({node,record,version})=>
    [node.id,node.parent,node.rev,record.source,record.selected,record.versions.indexOf(version),version]))
  const original=state()
  view.modal('复核支承映射','<div data-topology-mapping role="region">正在核对网格与单元侧…</div>',async body=>{
    const root=body.querySelector('[data-topology-mapping]')
    const controller=new AbortController(),renderers=[]
    const watcher=new MutationObserver(()=>{
      if (root.isConnected) return
      watcher.disconnect()
      controller.abort()
      for (const renderer of renderers) renderer.dispose()
    })
    watcher.observe(body.parentNode,{childList:true})
    function check() {
      if (!root.isConnected || view.session.workspace!==workspace || owner!==view.s ||
        entries.some(({node,record,version})=>view.node(node.id)!==node || node.stepMesh!==record ||
          !record.versions.includes(version)) || target.record.versions[target.record.selected]!==target.version ||
        state()!==original) throw invalid()
    }
    try {
      check()
      if (!source.version.support?.ids?.length) throw Error('请先在来源网格应用固定支承。')
      const ids=ordered(source.version.support.ids)
      const meshes=await Promise.all(entries.map(entry=>readMesh(workspace,entry)))
      check()
      const spec={source:reference(source),target:reference(target),ids,
        selection_sha256:(await selection(meshes[0],ids)).selection_sha256}
      const first=await request(workspace,spec,controller.signal)
      await verifyPreview(meshes,first)
      check()
      const assembly=entries.some(e=>e.version.solids>1)
      if (assembly!==(first.algorithm==='step-assembly-support-v1')) throw invalid()
      function dispose() {renderers.pop()?.dispose()}
      function pairing() {
        dispose()
        renderers.push(pairInstances(view,root,meshes,first,comparison(view,entries,first),async pairs=>{
          check()
          const result=await request(workspace,{...spec,pairs},controller.signal)
          await verifyPreview(meshes,result)
          check()
          if (!equal(first.instances,result.instances) || !equal(pairs,result.pairs)) throw invalid()
          checkInstances(meshes,result)
          faces(result,{...spec,pairs})
        }))
      }
      function faces(result,bound) {
        dispose()
        setup(view,root,entries,meshes,result,async selections=>{
          check()
          const mapped=ordered(selections.flatMap(r=>r.ids))
          const review={review_sha256:result.review_sha256,selections,
            target_selection_sha256:(await selection(meshes[1],mapped)).selection_sha256}
          const reply=await request(workspace,{...bound,review},controller.signal)
          check()
          if (reply.reviewed!==true || reply.algorithm!==result.algorithm ||
              reply.review_sha256!==result.review_sha256 || reply.missing.length ||
              reply.coverage!==result.coverage || !equal(reply.source,result.source) || !equal(reply.target,result.target) ||
              !equal(reply.instances,result.instances) || !equal(reply.pairs,result.pairs) ||
              !equal(mapped,reply.ids) || !equal(reply.positions,result.positions)) throw invalid()
          await onApply(mapped)
        },renderers,pairing)
      }
      if (assembly) {
        if (first.pairs?.length!==0) throw invalid()
        checkInstances(meshes,first)
        pairing()
      } else faces(first,spec)
    } catch(e) {
      if (root.isConnected) {
        root.setAttribute('role','alert')
        root.classList.add('ve-red')
        root.textContent=e.message
      }
    }
  },980)
}

export {readMesh,reference,selection,verify,request}
