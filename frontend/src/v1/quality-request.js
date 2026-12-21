// 仅从已校验的网格版本读取，或查看当前生成请求的失败尝试。不得把诊断写回工程。
export function refusedQuality(report,reason,digest,settings) {
  const request=report?.settings
  if (!request || report.status!=='rejected' || report.input_sha256!==digest ||
      report.reason!==reason || report.mesh_id!==null || report.mesh_sha256!==null ||
      report.topology_sha256!==null || request.size_mm!==+settings.size_mm ||
      request.order!==+settings.order || request.fineness!==+settings.fineness ||
      request.profile!==(settings.profile??null) ||
      report.element_type!==(request.order===1?'C3D4':'C3D10'))
    throw Error('质量诊断与本次 STEP 或生成设置不符。请重新生成。')
  return report
}

function checkData(report,expected,meshId,inp) {
  const mismatch=()=>{throw Error('质量报告与本版网格、拓扑或单元编号不符。')}
  if (report?.status!=='accepted' || report.mesh_id!==meshId ||
      report.input_sha256!==expected.input_sha256 || report.mesh_sha256!==expected.mesh_sha256 ||
      report.topology_sha256!==expected.topology_sha256 || report.element_type!==expected.element_type ||
      report.cells?.length!==expected.elements || report.points?.length!==expected.nodes) mismatch()
  // 逐项对照本工作页实际显示的 INP。内部单元同样保留全部中间节点。
  const lines=inp.trimEnd().split(/\r?\n/)
  if (lines.length!==2+expected.nodes+expected.elements) mismatch()
  const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((v,i)=>v===b[i])
  for (const [i,p] of report.points.entries()) {
    if (!same(p,lines[i+1].split(',').map(Number))) mismatch()
  }
  const start=expected.nodes+2
  let worst=Infinity
  for (const [i,c] of report.cells.entries()) {
    const [id,...nodes]=lines[i+start].split(',').map(Number)
    if (c.id!==id || c.body>expected.solids || !same(c.nodes,nodes)) mismatch()
    worst=Math.min(worst,c.min_sicn)
  }
  if (expected.min_quality==null && expected.worst_element==null) return report
  const archived=report.cells[expected.worst_element-1]
  const tolerance=Math.max(1e-9,Math.abs(worst)*1e-7)
  if (!Number.isFinite(expected.min_quality) || !Number.isSafeInteger(expected.worst_element) ||
      !archived || !(Math.abs(worst-expected.min_quality)<=tolerance) ||
      !(Math.abs(archived.min_sicn-worst)<=tolerance)) mismatch()
  // 工作页保留 Gmsh 原始编号。近似并列时允许另查 INP 舍入后重算的最低单元。
  return {...report,original_worst_element:archived.id,original_min_quality:expected.min_quality}
}

export function bindQuality(view,el,node,version,inp,exchange) {
  const button=el.querySelector('[data-mesh-quality]')
  if (!button) return
  const {stepMesh:record}=node
  const current=()=>button.isConnected && view.node(node.id)===node &&
    record.versions[record.selected]===version
  button.onclick=async()=>{
    if (button.disabled || !current()) return
    const output=el.querySelector('[data-quality-status]')
    const meshId=version.mesh_id
    const expected={
      input_sha256:record.source.blob_sha256,mesh_sha256:version.mesh.blob_sha256,
      topology_sha256:version.topology.blob_sha256,settings:version.settings,
      nodes:version.nodes,elements:version.elements,solids:version.solids,
      element_type:version.element_type,min_quality:version.min_quality,worst_element:version.worst_element
    }
    const path='/'+encodeURIComponent(meshId)+'/quality'
    button.disabled=true
    output.textContent='正在核对单元编号与质量…'
    output.className='ve-sub'
    try {
      const signal=AbortSignal.timeout(60000)
      let response
      try {response=await exchange(view,path,{signal})}
      catch(error) {
        if (error.status!==404 || !current()) throw error
        // 离线恢复包只有工作区内的内容寻址文件。仅在原始目录不存在时按摘要只读重建。
        response=await exchange(view,path,{method:'POST',signal,headers:{'Content-Type':'application/json'},
          body:JSON.stringify(expected)})
      }
      const report=checkData(await response.json(),expected,meshId,inp)
      const {openMeshQuality}=await import('./mesh-quality.js')
      if (!current() || document.querySelector('dialog[open]')) return
      output.textContent=''
      openMeshQuality(view,report,()=>{if (current()) button.focus()})
    } catch(error) {
      if (current()) {
        output.className='ve-red'
        output.textContent=error.name==='TimeoutError'?'质量检查超时，请重试。':error.message
      }
    } finally {
      button.disabled=false
      if (output.className==='ve-sub') output.textContent=''
    }
  }
}
