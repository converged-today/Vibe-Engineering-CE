import {readMesh,reference,selection,verify,request} from './topology-mapping.js'
import {candidateFaces,checkSaved,exclusive,loadName,valueOfLoad} from './statics-conditions.js'
import {same} from './mechanics-state.js'

const ordered=values=>[...new Set(values)].sort((a,b)=>a-b)
const faceList=ids=>ids.map(id=>'F'+id).join('、')
const invalid=()=>Error('来源、工况或网格已变化，请重新打开复核。')

// 同一份拓扑证据覆盖支承和每个面载荷，只有一对一且几何唯一匹配的区域能进入草稿。
async function preview(view,source,target,signal) {
  exclusive(target.version)
  if (target.version.statics) throw Error('目标已有静力条件。请先核对旧条件，或用「复用网格」创建新工况。')
  const saved=structuredClone(source.version.statics)
  const entries=[source,target]
  const meshes=await Promise.all(entries.map(e=>readMesh(view.session.workspace,e)))
  const candidates=await Promise.all(entries.map(e=>view.tickets.mechanics('statics','/candidates',{mesh_id:e.version.mesh_id})))
  const faces=entries.map((e,i)=>candidateFaces(candidates[i],e.version,meshes[i]))
  checkSaved(saved,candidates[0],faces[0])
  const ids=ordered(saved.support_faces.concat(saved.loads.flatMap(l=>l.faces)))
  const spec={source:reference(source),target:reference(target),ids,
    selection_sha256:(await selection(meshes[0],ids)).selection_sha256}
  const result=await request(view.session.workspace,spec,signal)
  if (result.missing.length) throw Error('目标不完整，缺少 '+result.missing.join('、')+'。请在静力工作页重新指定区域。')
  const pairs=new Map()
  for (const row of result.positions) {
    if (row.status!=='唯一匹配' || row.source.ids.length!==1 || row.target?.ids.length!==1)
      throw Error(row.label+' '+row.status+'，不能直接换用。请在静力工作页重新选择对应面。')
    pairs.set(row.source.ids[0],row.target.ids[0])
  }
  const mapped=a=>a.map(id=>pairs.get(id)).sort((a,b)=>a-b)
  if (!same(ordered(pairs.keys()),ids) || !same(ordered(pairs.values()),result.target.support.ids) ||
      new Set(pairs.values()).size!==ids.length) throw invalid()
  await verify(meshes[0],result.source.support)
  await verify(meshes[1],result.target.support)
  const draft={...saved,mesh_id:target.version.mesh_id,candidate_sha256:candidates[1].candidate_sha256,
    support_faces:mapped(saved.support_faces),loads:saved.loads.map(l=>({...l,faces:mapped(l.faces)}))}
  checkSaved(draft,candidates[1],faces[1])
  const review={review_sha256:result.review_sha256,target_selection_sha256:result.target.support.selection_sha256,
    selections:result.positions.map(r=>({label:r.label,ids:r.target.ids}))}
  return {draft,saved,spec,review,result}
}

function details(view,{draft,saved,spec}) {
  const E=view.esc
  const material=saved.materials?.[0]??saved
  const materials=material.curve?'温度曲线 · '+saved.temperature_c+' °C':'E '+material.young_mpa+' MPa · 泊松比 '+material.poisson
  const rows=[['固定支承',saved.support_faces,draft.support_faces,'XYZ 三向平移'],
    ...saved.loads.map((l,i)=>[loadName(l),l.faces,draft.loads[i].faces,valueOfLoad(l)])]
  return `<section data-transfer-ready>
    <div class="ve-sub">来源网格　${E(spec.source.mesh_id)}<br>目标网格　${E(spec.target.mesh_id)}</div>
    <p>材料　${E(material.name||'工程参数')} · ${E(materials)}</p>
    ${saved.gravity?`<p>重力　${E(JSON.stringify(saved.gravity))}</p>`:''}
    <table class="ve-table"><thead><tr><th>条件</th><th>来源面</th><th>目标面</th><th>设置</th></tr></thead><tbody>
      ${rows.map(([name,a,b,value])=>`<tr><td>${E(name)}</td><td>${faceList(a)}</td><td>${faceList(b)}</td><td>${E(value)}</td></tr>`).join('')}
    </tbody></table>
    <p class="ve-sub">仅带入已匹配的条件草稿。目标网格须重新复核、预检查并确认运行。</p>
    <label><input type="checkbox" data-transfer-confirm> 已核对来源、坐标方向、材料、支承和载荷范围</label>
  </section>`
}

export function transferStatics(view,target) {
  const owner=view.s,workspace=view.session.workspace
  const sources=[]
  for (const node of owner.nodes) {
    const record=node.stepMesh
    for (const [index,v] of (record?.versions||[]).entries()) {
      if (v.mesh_id===target.version.mesh_id || !v.statics || v.solids!==1 || !v.topology) continue
      sources.push({node,record,version:v,index})
    }
  }
  if (!sources.length) return view.toast('请先在另一个单实体网格上应用静力条件。')
  const E=view.esc
  view.modal('复核静力条件',`
    <p>目标　${E(target.node.name)} · M${target.record.selected+1}</p>
    <div class="ve-row"><label class="ve-field">来源工况
      <select data-transfer-source>${sources.map(({node,index},i)=>`<option value="${i}">${E(node.name)} · M${index+1}</option>`).join('')}</select></label>
      <button class="btn" data-transfer-start>复核映射</button></div>
    <div data-transfer-preview style="overflow-wrap:anywhere"></div>
    <div role="alert" class="ve-red"></div>
    <div class="ve-act">${view.button('close','取消','','btn')}
      <button class="primary" data-transfer-apply disabled>带入静力草稿</button></div>`,body=>{
    const find=k=>body.querySelector('[data-transfer-'+k+']')
    const start=find('start'),select=find('source'),area=find('preview'),apply=find('apply'),error=body.querySelector('[role=alert]')
    let ticket
    const reset=()=>{ticket=null;area.textContent='';error.textContent='';apply.disabled=true}
    select.onchange=reset
    start.onclick=async()=>{
      reset()
      const source=sources[Number(select.value)]
      const stamp=()=>JSON.stringify([source,target].map(e=>[e.record.selected,e.record.source,e.version]))
      const before=stamp()
      function active() {
        if (!body.isConnected || view.s!==owner || view.session.workspace!==workspace ||
            [source,target].some(e=>view.node(e.node.id)!==e.node || e.node.stepMesh!==e.record ||
              !e.record.versions.includes(e.version)) || target.record.versions[target.record.selected]!==target.version ||
            stamp()!==before) throw invalid()
      }
      try {
        active()
        start.disabled=select.disabled=true
        area.textContent='正在核对网格、单元侧与边界…'
        const data=await preview(view,source,target,AbortSignal.timeout(60000))
        active()
        area.innerHTML=details(view,data)
        ticket={...data,active}
        find('confirm').onchange=()=>{apply.disabled=!find('confirm').checked}
      } catch(e) {reset();error.textContent=e.message}
      finally {start.disabled=select.disabled=false}
    }
    apply.onclick=async()=>{
      if (!ticket || apply.disabled || !find('confirm').checked) return
      const {active,draft,spec,result,review}=ticket
      apply.disabled=select.disabled=start.disabled=find('confirm').disabled=true
      try {
        active()
        const verified=await request(workspace,{...spec,review},AbortSignal.timeout(60000))
        if (verified.reviewed!==true || verified.review_sha256!==result.review_sha256 ||
            !same(verified.positions,result.positions) || !same(verified.ids,result.target.support.ids)) throw invalid()
        const {stageTransfer}=await import('./statics.js')
        active()
        stageTransfer(target.version,draft)
        view.open('statics',target.node.id)
      } catch(e) {reset();error.textContent=e.message}
      finally {select.disabled=start.disabled=false}
    }
  },720)
}
