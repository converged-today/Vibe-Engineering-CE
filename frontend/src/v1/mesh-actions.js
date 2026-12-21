// 不同工况只共享不可变的三份几何文件。工作页、已应用条件、确认与结果选择各自独立。
import {fingerprint,getBytes} from './portable.js'
import {decodeMesh,faceSelection} from './step-geometry'
import {savedContact} from './mechanics-state.js'
import {findReusable} from './mesh-reuse.js'

const decoder=new TextDecoder('utf-8',{fatal:true})
const geometryFields=['mesh_id','mesh','topology','strategy','nodes','elements','solids','element_type',
  'size_mm','min_quality','quality_metric','source_unit','gmsh_version','settings','worst_element',
  'volume_mm3','mesh_volume_mm3']
const snapshot=v=>structuredClone(Object.fromEntries(geometryFields.filter(k=>Object.hasOwn(v,k)).map(k=>[k,v[k]])))
const label=(view,node,record,version)=>view.esc(node.name)+' · M'+(record.versions.indexOf(version)+1)+
  ' · '+view.esc(version.element_type)+' · '+view.esc(version.size_mm)+' mm'

export async function compatibleIndex(view,record,settings,signal) {
  const index=await findReusable(record,settings)
  if (index<0) return -1
  const version=record.versions[index],source=record.source.blob_sha256
  const [inp,topology]=await Promise.all([version.mesh,version.topology,record.source].map(
    ref=>getBytes(view.session.workspace,ref.blob_sha256)))
  decodeMesh(decoder.decode(inp),version,JSON.parse(decoder.decode(topology)))
  // 便携包能回看，但新工况还需本机可冻结的网格。只有显式“生成网格”可补建。
  const workspace=view.session.workspace
  const response=await fetch('/api/personal/step-mesh/'+version.mesh_id+'/mesh.inp',
    {signal,cache:'no-store',headers:{'X-VE-Workspace':workspace}})
  if (workspace!==view.session.workspace || response.headers.get('X-VE-Workspace')!==workspace)
    throw Error('工作区已切换，请重新打开。')
  if (response.status===404) return -1
  if (!response.ok || await fingerprint(await response.arrayBuffer())!==version.mesh.blob_sha256)
    throw Error('本机网格校验失败，请核对原件、网格与面拓扑。')
  if (source!==record.source.blob_sha256 || record.versions[index]!==version ||
      await findReusable(record,settings)!==index) throw Error('几何或网格已更改，请重新打开网格设置。')
  return index
}

function newCase(view,owner,node,record,version,current) {
  const name=node.name.replace(/\.(step|stp)$/i,'').slice(0,58)
  let i=2
  while (owner.nodes.some(n=>n.name===name+' · 工况 '+i)) i++
  view.modal('复用网格',`
    <form>
      <p>当前网格　${label(view,node,record,version)}</p>
      <label class="ve-field">工况名称<input id="mesh-case-name" maxlength="80" required value="${view.esc(name)} · 工况 ${i}"></label>
      <p class="ve-sub">新工况引用当前网格。材料、支承和载荷需单独设置。原工况及结果保留。</p>
      <div role="alert" class="ve-red"></div>
      <div class="ve-act">${view.button('close','取消','','btn')}
        <button class="primary" type="submit" data-create-mesh-case>新建工况</button></div>
    </form>`,body=>{
    const form=body.querySelector('form'),go=form.querySelector('[data-create-mesh-case]')
    const input=form.querySelector('input'),error=form.querySelector('[role=alert]')
    input.oninput=()=>{error.textContent=''}
    input.select()
    form.onsubmit=async event=>{
      event.preventDefault()
      if (go.disabled) return
      const title=input.value.trim()
      input.disabled=go.disabled=true
      try {
        if (!title || /[<>\p{Cc}]/u.test(title) || owner.nodes.some(n=>n.name===title))
          throw Error('请填写未使用的工况名称。')
        if (!current() || await compatibleIndex(view,record,version.settings)!==record.selected)
          throw Error('本机缺少可复用网格，请先在网格设置中生成网格。')
        if (!body.isConnected || !current()) return
        const target={id:view.uid('cad'),name:title,type:'part',standalone:true,imported:true,rev:node.rev,
          parent:node.parent,meshCaseOf:node.id,
          stepMesh:{source:structuredClone(record.source),selected:0,versions:[snapshot(version)]}}
        for (const field of ['nativeRevision','parametricRevision','stepReplay','coverReplay','stepEdit'])
          if (node[field]) target[field]=structuredClone(node[field])
        owner.nodes.push(target)
        if (!await view.session.flush()) {
          owner.nodes=owner.nodes.filter(n=>n!==target)
          view.save()
          throw Error('未能保存工况，请检查本机工作区。')
        }
        if (view.s===owner && body.isConnected) view.open('stepMesh',target.id)
      } catch(e) { error.textContent=e.message }
      finally { input.disabled=go.disabled=false }
    }
  })
}

function mapSupport(view,target,mesh,current) {
  const {version,record}=target
  const sources=[]
  for (const node of view.s.nodes) {
    const r=node.stepMesh
    if (!r) continue
    for (const v of r.versions) {
      if (v.mesh_id!==version.mesh_id && v.topology && (v.solids>1)===(version.solids>1) &&
          v.support?.mesh_id===v.mesh_id && v.support.ids?.length)
        sources.push({node,record:r,version:v})
    }
  }
  if (!sources.length) return view.toast('请先在源网格选面并应用固定支承。')
  const previous=JSON.stringify(version.support)
  view.modal('复核支承映射',`
    <p>目标网格　${label(view,target.node,record,version)}</p>
    <label class="ve-field">来源网格<select data-mapping-source>${sources.map(({node,record,version},i)=>
      `<option value="${i}">${label(view,node,record,version)} · ${version.support.ids.length} 面</option>`).join('')}</select></label>
    <p class="ve-sub">核对零件、坐标和安装方向。只复核模态固定支承，不继承运行确认。</p>
    <div class="ve-red" role="alert"></div>
    <div class="ve-act">${view.button('close','取消','','btn')}<button class="primary" data-mapping-start>复核映射</button></div>`,body=>{
    const go=body.querySelector('[data-mapping-start]')
    go.onclick=async()=>{
      if (go.disabled) return
      go.disabled=true
      const source=sources[Number(body.querySelector('select').value)]
      try {
        const {openTopologyMapping}=await import('./topology-mapping.js')
        if (!body.isConnected || !current()) return
        await openTopologyMapping(view,{source,target,onApply:async ids=>{
          if (!current() || JSON.stringify(version.support)!==previous) throw Error('网格或原支承已变化，需重新复核。')
          if (!Array.isArray(ids) || !ids.length || version.statics || version.joint || savedContact(version) ||
              version.connectors?.some(c=>c.enabled)) throw Error('请先核对支承范围及已有的静力和连接器条件。')
          const fixed=faceSelection(mesh,ids)
          if (!fixed.sides.length || !fixed.nodes.length) throw Error('映射后没有可约束的单元面。')
          const old=version.support
          version.support={mesh_id:version.mesh_id,ids:[...fixed.ids],sets:structuredClone(old?.sets||[])}
          if (!await view.session.flush()) {
            if (old) version.support=old
            else delete version.support
            view.save()
            throw Error('保存映射失败，原支承未改变。')
          }
          if (current()) {
            view.close()
            view.render()
            view.toast('已应用目标网格固定支承，运行前请重新预检查。')
          }
        }})
      } catch(error) {
        if (body.isConnected) body.querySelector('[role=alert]').textContent=error.message
        else view.toast(error.message)
      } finally {go.disabled=false}
    }
  },540)
}

export function bindMeshActions(view,el,node,record,version,mesh) {
  const owner=view.s
  // 跨过窄屏断点时工作页会重绘。正在复核的模态框仍绑定原工作区和确切网格。
  const workspace=view.session.workspace
  const current=()=>view.session.workspace===workspace && view.s===owner && view.node(node.id)===node &&
    node.stepMesh===record && record.versions[record.selected]===version &&
    (el.isConnected || owner.active==='stepMesh:'+node.id)
  el.querySelector('[data-reuse-mesh]')?.addEventListener('click',()=>newCase(view,owner,node,record,version,current))
  el.querySelector('[data-map-support]')?.addEventListener('click',()=>mapSupport(view,{node,record,version},mesh,current))
  el.querySelector('[data-transfer-statics]')?.addEventListener('click',async()=>{
    try {
      const {transferStatics}=await import('./transfer-statics.js')
      if (current()) transferStatics(view,{node,record,version})
    } catch(error) {view.toast(error.message)}
  })
  el.querySelector('[data-external-mesh]')?.addEventListener('click',async()=>{
    try {
      const {openExternalMesh}=await import('./external-mesh.js')
      if (current()) openExternalMesh(view,{node,record,version})
    } catch(error) {view.toast(error.message)}
  })
}
