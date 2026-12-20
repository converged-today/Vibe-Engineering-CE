import {fingerprint, getBytes, putBytes} from './portable.js'
import {decodeMesh,faceSelection} from './step-geometry'
import {connectorPanel,setupConnectors} from './connectors.js'
import {checkConnectors} from './mechanics-state.js'
import {setupJoint} from './step-joint.js'
import {contactPanel,setupContact} from './step-contact.js'
import {mountMesh} from './mesh-view'

const endpoint='/api/personal/step-mesh'
const field=(label,input)=>`<label class="ve-field">${label}${input}</label>`
const number=value=>Number(value.toPrecision(6))
const reader=new TextDecoder('utf-8',{fatal:true})

async function exchange(view,suffix,options) {
  const workspace=view.session.workspace
  const response=await fetch(endpoint+suffix,{...options,cache:'no-store',headers:{'X-VE-Workspace':workspace}})
  if (!response.ok) {
    const error=await response.json().catch(()=>({}))
    throw Error(typeof error.detail==='string'?error.detail:'网格生成失败，请检查实体、尺寸和本机 Gmsh 环境。')
  }
  if (response.headers.get('X-VE-Workspace')!==workspace) throw Error('工作区已切换，请重新打开。')
  return response
}

async function generate(view,bytes,settings,signal) {
  const workspace=view.session.workspace
  const params=new URLSearchParams(settings)
  const info=await (await exchange(view,'?'+params,{method:'POST',body:bytes,signal})).json()
  if (!info.mesh_id || info.input_sha256!==await fingerprint(bytes)) throw Error('输入文件摘要不匹配。')
  const download=await exchange(view,'/'+encodeURIComponent(info.mesh_id)+'/mesh.inp',{signal})
  const inp=await download.arrayBuffer()
  if (info.mesh_sha256!==await fingerprint(inp)) throw Error('网格文件损坏，请重新生成。')
  const sidecar=await exchange(view,'/'+encodeURIComponent(info.mesh_id)+'/topology.json',{signal})
  const bytesMap=await sidecar.arrayBuffer()
  if (info.topology_sha256!==await fingerprint(bytesMap)) throw Error('面映射摘要不一致，已停止绑定。')
  decodeMesh(reader.decode(inp),info,JSON.parse(reader.decode(bytesMap)))
  signal.throwIfAborted()
  // 用与原生文档相同的不可变存储，版本之间共享源件，备份不依赖原机生成目录。
  const source=await putBytes(workspace,bytes)
  const mesh=await putBytes(workspace,inp)
  const topology=await putBytes(workspace,bytesMap)
  signal.throwIfAborted()
  const {mesh_id,nodes,elements,solids,element_type,size_mm,min_quality,quality_metric,source_unit,gmsh_version}=info
  return {source,version:{mesh_id,mesh,topology,strategy:info.strategy,nodes,elements,solids,element_type,size_mm,
    min_quality,quality_metric,source_unit,gmsh_version,settings,worst_element:info.worst_element,
    volume_mm3:info.volume_mm3,mesh_volume_mm3:info.mesh_volume_mm3}}
}

function promptStep(view,independent,node) {
  const {esc:E,session}=view, owner=view.s
  const previous=node?.stepMesh
  const recent=owner.nodes.filter(n=>n.stepMesh).reverse()
  const old=previous?.versions[previous.selected]?.settings
  const select=(name,values)=>`<select name="${name}">${values.map(([key,label])=>`<option value="${key}">${label}</option>`).join('')}</select>`
  const setup=session.hasMesh?`
    <div class="ve-row">
      ${field('算法','<input value="标准四面体" readonly>')}
      ${field('单元阶次',select('order',[[1,'一次 · C3D4'],[2,'二次 · C3D10']]))}
    </div>
    <div class="ve-row">
      ${field('尺寸控制',select('sizing',[['auto','自动'],['manual','手动']]))}
      ${field('<span>精细度　<output>5</output></span>','<input name="fineness" type="range" min="1" max="10" step="1" value="5">')}
      ${field('目标边长 · m','<input name="length" type="number" step="any" min="0" value="0.01">')}
    </div>
    <div class="ve-note">选择带明确单位的闭合实体文件，最大 8 MiB。保留原文件，工程显示单位为 mm。生成网格不会启动求解。</div>`:''
  view.modal(previous?'网格设置':'打开本地 STEP',`
    <form class="vm-settings">
      <fieldset>
        ${previous?`<b>${E(node.name)}</b>`:field('STEP 文件','<input id="stepfile" type="file" accept=".step,.stp" required>')}
        ${setup}
      </fieldset>
      <p class="ve-sub" role="status"></p><div class="ve-red" role="alert"></div>
      <div class="ve-act">
        ${!previous?'<button type="button" class="btn" data-origin disabled>仅记录来源</button>':''}
        <button type="button" class="btn" data-stop>取消</button>
        ${session.hasMesh?`<button type="submit" class="primary" id="step-generate" ${previous?'':'disabled'}>${previous?'生成网格':'导入并生成网格'}</button>`:''}
      </div>
    </form>
    ${!previous && recent.length?`<h3>网格版本</h3><div class="vm-recent">${recent.map(n=>view.button('stepMesh:'+n.id,E(n.name),'boxes','ve-q')).join('')}</div>`:''}`, body=>{
    const form=body.querySelector('form'),controls=form.elements
    const file=body.querySelector('#stepfile'),go=body.querySelector('#step-generate')
    const stop=body.querySelector('[data-stop]'),origin=body.querySelector('[data-origin]')
    const info=body.querySelector('[role=status]'),err=body.querySelector('[role=alert]')
    let controller
    const watcher=new MutationObserver(()=>{
      if (!body.isConnected) {controller?.abort();watcher.disconnect()}
    })
    watcher.observe(body.parentElement,{childList:true})
    stop.onclick=()=>{controller?.abort();view.close()}
    if (file) {
      origin.onclick=()=>independent(file.files[0].name)
      file.onchange=()=>{
        const item=file.files[0]
        err.textContent=''
        const valid=item && /\.st(?:e)?p$/i.test(item.name)
        origin.disabled=!valid
        if (go) go.disabled=!valid || !item.size || item.size>8388608
        info.textContent=item?item.name+' · '+(item.size/1024).toFixed(1)+' KiB':''
        if (item && (!valid || go?.disabled)) err.textContent='请选择 8 MiB 以内的非空 STEP 或 STP 文件。'
      }
    }
    if (!go) return
    const sizing=controls.namedItem('sizing'),fine=controls.namedItem('fineness'),length=controls.namedItem('length')
    function update() {
      const manual=sizing.value==='manual'
      length.closest('label').hidden=length.disabled=!manual
      fine.closest('label').hidden=manual
      body.querySelector('output').textContent=fine.value
    }
    if (old) {
      fine.value=old.fineness
      controls.namedItem('order').value=old.order
      if (+old.size_mm>0) {sizing.value='manual';length.value=old.size_mm/1000}
    }
    fine.oninput=sizing.onchange=update
    update()
    form.onsubmit=async e=>{
      e.preventDefault()
      if (controller || go.disabled) return
      err.textContent=''
      const size=sizing.value==='manual'?length.valueAsNumber*1000:0
      if (sizing.value==='manual' && !(size>0 && Number.isFinite(size))) {err.textContent='请输入有效的正边长。';return}
      const settings={size_mm:size,order:controls.namedItem('order').value,fineness:fine.value}
      const picked=file?.files[0]
      controller=new AbortController()
      const {signal}=controller
      controls[0].disabled=go.disabled=true
      if (origin) origin.disabled=true
      stop.textContent='停止生成'
      info.textContent='正在核验实体并生成网格…'
      try {
        const bytes=picked?await picked.arrayBuffer():await getBytes(session.workspace,previous.source.blob_sha256)
        const {source,version}=await generate(view,bytes,settings,signal)
        if (!body.isConnected || owner!==view.s) return
        const object=node||{id:view.uid('cad'),name:picked.name,type:'part',standalone:true,
          imported:true,rev:'V1',parent:'engine',stepMesh:{source,versions:[],selected:0}}
        const record=object.stepMesh,prior=record.selected
        const existing=record.versions.findIndex(v=>v.mesh_id===version.mesh_id)
        if (existing>=0) {
          const old=record.versions[existing]
          if (old.mesh.blob_sha256!==version.mesh.blob_sha256 ||
              old.topology?.blob_sha256!==version.topology.blob_sha256) {
            throw Error('同版网格重建结果不同，请调整设置另建版本并复核选区。')
          }
          record.selected=existing
          view.open('stepMesh',object.id)
          view.toast('已打开相同输入与设置的网格版本')
          return
        }
        record.versions.push(version)
        record.selected=record.versions.length-1
        if (!node) owner.nodes.push(object)
        stop.disabled=true
        info.textContent='正在保存网格版本…'
        if (!await session.flush()) {
          record.versions.pop()
          record.selected=prior
          if (!node) owner.nodes=owner.nodes.filter(n=>n!==object)
          view.save()
          throw Error('网格版本未能登记，请检查本机存储。')
        }
        if (owner===view.s && body.isConnected) view.open('stepMesh',object.id)
      } catch(error) {
        if (!signal.aborted) err.textContent=error.message
        info.textContent=''
      } finally {
        controller=null
        controls[0].disabled=go.disabled=stop.disabled=false
        if (origin) origin.disabled=false
        stop.textContent='取消'
      }
    }
  },520)
}


// 输入采用 N、mm、s、t。仅将明确选定的外表面及其全部节点写入约束。
function modalDeck(mesh,inp,source,version,form) {
  const value=name=>form.elements.namedItem(name).valueAsNumber
  const choice=form.elements.namedItem('support').value
  const modes=value('modes'),young=value('young'),poisson=value('poisson'),density=value('density')
  const plane=choice==='free'?null:mesh.planes[Number(choice)]
  if (!choice || (choice!=='free' && !plane?.nodes.length)) throw Error('请核对支承范围。')
  if (!(young>0 && density>0 && poisson>-1 && poisson<.5)) throw Error('请检查弹性模量、密度和泊松比。')
  const rows=['** STEP SHA256 '+source.blob_sha256,'** MESH SHA256 '+version.mesh.blob_sha256,
    '** N mm s tonne',inp.trimEnd()]
  if (plane) {
    rows.push('*NSET,NSET=FIXED')
    const ids=plane.nodes.map(index=>mesh.points[index][0])
    for(let i=0;i<ids.length;i+=12) rows.push(ids.slice(i,i+12).join(','))
  }
  rows.push('*MATERIAL,NAME=MAT','*ELASTIC',young+','+poisson,'*DENSITY',String(density*1e-12),
    '*SOLID SECTION,ELSET=SOLID,MATERIAL=MAT')
  if (plane) rows.push('*BOUNDARY','FIXED,1,3')
  rows.push('*STEP','*FREQUENCY',String(modes),'*NODE FILE','U','*END STEP','')
  return rows.join('\n')
}

const ordered=ids=>[...ids].sort((a,b)=>a-b)
const sameIds=(a,b)=>ordered(a).join()===ordered(b).join()
const validName=name=>typeof name==='string' && name.trim()===name && name.length>0 &&
  [...name].length<=48 && !/[<>\p{Cc}]/u.test(name)

function checkSupport(version,mesh) {
  const {mesh_id,ids,sets}=version.support
  if (mesh_id!==version.mesh_id || !version.topology || version.solids!==1 ||
      !Array.isArray(ids) || !Array.isArray(sets)) throw Error('固定支承与当前网格版本不符。')
  faceSelection(mesh,ids)
  const names=new Set()
  for (const item of sets) {
    if (!validName(item.name) || names.has(item.name) || !Array.isArray(item.ids) || !item.ids.length)
      throw Error('命名选集无效。')
    names.add(item.name)
    faceSelection(mesh,item.ids)
  }
}

function faceControls(view,el,version,controls,mesh) {
  const state=version.support||{mesh_id:version.mesh_id,ids:[],sets:[]}
  return {
    controls,ids:[...state.ids],sets:structuredClone(state.sets),
    onApply:({ids})=>{
      // 单体允许在别的面设置支承，接地销所在的 CAD 面及所属单元侧不得复用。
      const used=new Set((version.connectors||[]).filter(c=>c.enabled).flatMap(c=>c.faces||[]))
      if (ids.some(id=>used.has(mesh.byId.get(id)?.cadId??id))) {
        throw Error('该面已用于连接器，请更换支承面或停用连接器。')
      }
      if (ids.length && version.joint) throw Error('此网格已应用连接器静力，请先停用连接器再应用模态支承。')
      state.ids=[...ids]
      version.support=state
      const field=el.querySelector('[name=support]')
      if (field) {
        field.value=ids.length?'faces':''
        field.onchange()
      }
      view.save()
    },
    onSaveSet:({name,ids})=>{
      if (!validName(name) || state.sets.some(s=>s.name===name) || !ids.length) throw Error('请检查选集名称和范围。')
      state.sets.push({name,ids:[...ids]})
      version.support=state
      view.save()
    },
  }
}

async function supportInput(name,record,version,mesh,fixed,form) {
  const ids=ordered(fixed.ids)
  const sides=[...fixed.sides].sort((a,b)=>a[0]-b[0]||a[1]-b[1])
  const nodes=ordered(fixed.nodes.map(row=>mesh.points[row][0]))
  const selection=new TextEncoder().encode(JSON.stringify([ids,sides,nodes]))
  const num=k=>form.elements.namedItem(k).valueAsNumber
  return {name,ids,mesh_id:version.mesh_id,input_sha256:record.source.blob_sha256,
    mesh_sha256:version.mesh.blob_sha256,topology_sha256:version.topology.blob_sha256,
    young_mpa:num('young'),poisson:num('poisson'),density_kg_m3:num('density'),modes:num('modes'),
    selection_sha256:await fingerprint(selection)}
}

function setupAnalysis(view,el,node,record,version,mesh,inp,renderer) {
  const form=el.querySelector('form[data-modal-setup]')
  const support=form.elements.namedItem('support')
  const summary=form.querySelector('[data-region]')
  support.onchange=()=>{
    if (support.value==='faces') {
      const fixed=faceSelection(mesh,version.support?.ids||[])
      renderer.highlight(fixed.ids)
      summary.textContent=fixed.ids.length ?
        `固定 ${fixed.sides.length} 个单元面 · ${fixed.nodes.length} 节点 · XYZ 三向` :
        '请在模型或列表选面，核对范围后应用。'
      return
    }
    const idx=['','free'].includes(support.value)?-1:Number(support.value)
    renderer.select(idx)
    const plane=mesh.planes[idx]
    summary.textContent=plane ? `固定 ${plane.faces} 个单元面 · ${plane.nodes.length} 节点 · XYZ 三向` :
      support.value==='free' ? '不施加约束，需区分刚体运动与弹性阶次。' : '选择边界平面将高亮其上全部外表面。'
  }
  if (version.support?.ids.length) support.value='faces'
  support.onchange()
  form.onsubmit=async event=>{
    event.preventDefault()
    const submit=form.querySelector('[data-preflight]'),alert=form.querySelector('[role=alert]')
    if (submit.disabled) return
    alert.textContent=''
    const choice=support.value
    try {
      checkConnectors(version)
      const fixed=support.value==='faces'?faceSelection(mesh,version.support?.ids||[]):null
      if (fixed && !fixed.ids.length) throw Error('请先选面并应用固定支承。')
      if (version.topology && !sameIds(renderer.selection().ids,version.support?.ids||[])) {
        throw Error('选面尚未应用，请先应用或取消草稿。')
      }
      const text=fixed?null:modalDeck(mesh,inp,record.source,version,form)
      const dofs=3*(fixed?.nodes.length||mesh.planes[support.value]?.nodes.length||0)
      submit.disabled=true
      form.querySelector('fieldset').disabled=true
      const name=node.name.replace(/\.(step|stp)$/i,'').slice(0,96)+'-M'+(record.selected+1)+'.inp'
      if (fixed && !await view.session.flush()) throw Error('保存支承失败，请重试。')
      if (!el.isConnected || record.versions[record.selected]!==version) return
      const spec=fixed?await supportInput(name,record,version,mesh,fixed,form):null
      const model=spec?await view.tickets.freezeSurface(spec):await view.tickets.freezeModel(name,text)
      if (!el.isConnected || view.node(node.id)!==node || record.versions[record.selected]!==version) return
      if (choice!==support.value || (version.topology && !sameIds(renderer.selection().ids,version.support?.ids||[])) ||
          (fixed && !sameIds(fixed.ids,version.support.ids))) {
        throw Error('选区已更新，请重新预检查。')
      }
      if ((!fixed && model.input_sha256!==await fingerprint(new TextEncoder().encode(text))) ||
          model.nodes!==version.nodes || model.elements!==version.elements ||
          model.constrained_dofs!==dofs || model.analysis!=='frequency' || model.modes!==form.elements.modes.valueAsNumber) {
        throw Error('求解输入与当前网格、支承范围不一致。')
      }
      if (fixed) model.supportSummary=`已复核固定支承 · ${fixed.sides.length} 个单元面 · ${fixed.nodes.length} 节点 · XYZ 三向`
      checkConnectors(version)
      model.mesh_id=version.mesh_id
      if (el.isConnected) view.tickets.confirmModel(model)
    } catch(error) {alert.textContent=error.message}
    finally {submit.disabled=false;form.querySelector('fieldset').disabled=false}
  }
}

function analysisFields(mesh,available) {
  if (!available) return '<p class="ve-note">配置本机 CalculiX 后可检查模态输入。</p>'
  const numeric=(name,placeholder,limits='')=>`<input name="${name}" type="number" step="any" placeholder="${placeholder}" ${limits} required>`
  return `<form class="vm-settings" data-modal-setup><fieldset>
    ${field('支承',`<select name="support" required>
      <option value="">选择支承范围</option>
      ${mesh.faces?.length?'<option value="faces">固定支承 · 指定面</option>':''}
      ${mesh.planes.map((p,i)=>`<option value="${i}">固定 · ${p.label}</option>`).join('')}
      <option value="free">自由模态</option></select>`)}
    <p class="ve-sub" data-region></p>
    <div class="ve-row">
      ${field('弹性模量 · MPa',numeric('young','输入模量','min="0"'))}
      ${field('泊松比',numeric('poisson','输入比值'))}
    </div>
    <div class="ve-row">
      ${field('密度 · kg/m³',numeric('density','输入密度','min="0"'))}
      ${field('阶数','<input name="modes" type="number" min="1" max="24" step="1" value="6" required>')}
    </div>
  </fieldset><div class="ve-red" role="alert"></div>
  <button class="primary" type="submit" data-preflight>预检查</button></form>`
}

async function showMesh(view,el,id) {
  const node=view.node(id),record=node?.stepMesh
  const {esc:E,button:B,session}=view
  const version=record?.versions[record.selected]
  if (!version) throw Error('未找到该网格版本。')
  el.textContent='正在核对 STEP 与网格…'
  const inpBytes=await getBytes(session.workspace,version.mesh.blob_sha256)
  const inp=reader.decode(inpBytes)
  const topology=version.topology?JSON.parse(reader.decode(await getBytes(session.workspace,version.topology.blob_sha256))):undefined
  const mesh=decodeMesh(inp,version,topology)
  if (version.support) checkSupport(version,mesh)
  const multi=version.solids>1
  const adapted=new Map([['cone-rings','锥面分环加密'],['local-curvature','局部曲率加密'],['dense-curvature','曲面加密']])
  if (!el.isConnected) return
  const limits=[0,1,2].map(i=>number(mesh.bounds[i+3]-mesh.bounds[i])).join(' × ')
  const numberText=v=>Number.isFinite(v)?number(v):'—'
  const btn=(key,label,icon)=>`<button type="button" class="btn" data-file="${key}">${view.ico(icon)}${label}</button>`
  el.innerHTML=`<div class="ce-record vm-sheet">
    <header class="ve-row">
      ${B('flow','','arrow-left','','title="返回 VibeFlow"')}
      <b>网格</b><span class="ve-tag">M${record.selected+1} · ${E(version.element_type)}</span>
      <div class="ve-fill"></div>
      ${btn('step','原始 STEP','download')}${btn('inp','导出网格','download')}
      ${session.hasMesh?'<button type="button" class="primary" data-settings>网格设置</button>':''}
    </header>
    <div class="ce-field vm-grid">
      <aside class="ve-scroll vm-versions"><h3>网格版本</h3>
        ${record.versions.map((item,i)=>`<button type="button" class="ve-q ${i===record.selected?'ve-on':''}" data-mesh-index="${i}" aria-pressed="${i===record.selected}">
          <span>M${i+1} · ${E(item.element_type)}<br><small>${numberText(item.size_mm)} mm</small></span></button>`).join('')}
        <h3>几何</h3><p>${E(node.name)}</p>
        <p>文件单位　${E(version.source_unit)}</p><p>显示单位　mm</p>
        <p>实体　${E(version.solids)}</p><p>包围盒</p><p>${limits} mm</p>
        <details><summary>文件摘要</summary>
          <p>STEP · SHA-256</p><p data-step-hash>${E(record.source.blob_sha256)}</p>
          <p>网格 · SHA-256</p><p data-mesh-hash>${E(version.mesh.blob_sha256)}</p>
          ${version.topology?`<p>面映射 · SHA-256</p><p data-topology-hash>${E(version.topology.blob_sha256)}</p>`:''}
        </details>
      </aside>
      <section class="vm-stage"></section>
      <aside class="ve-scroll vm-info">
        <h3>质量与收敛</h3>
        <p>Gmsh ${E(version.gmsh_version)} · 标准四面体</p>
        ${adapted.has(version.strategy)?`<p class="ve-sub" data-adapted>自动调整 · ${adapted.get(version.strategy)}</p>`:''}
        <p data-counts>${E(version.nodes)} 节点 · ${E(version.elements)} 单元</p>
        <p>${E(version.quality_metric)} 最小值　${numberText(version.min_quality)}</p>
        <p>最低质量单元　${E(version.worst_element)}</p>
        ${version.element_type==='C3D10'?'<p class="ve-sub">二次单元面按中间节点细分显示</p>':''}
        <details><summary>体积核对</summary><p>实体　${numberText(version.volume_mm3)} mm³</p>
        <p>网格　${numberText(version.mesh_volume_mm3)} mm³</p>
        <p>相对偏差　${numberText(100*Math.abs(version.mesh_volume_mm3/version.volume_mm3-1))}%</p>
        <p>收敛需按相同工况、位置与单位另行核对。</p></details>
        ${multi?contactPanel(session,version):`
        ${topology?'<h3>固定支承</h3><div data-face-picker></div>':'<p class="ve-note">旧网格未记录 CAD 面，请重新生成以指定任意面。</p>'}
        <h3>模态分析</h3>
        ${analysisFields(mesh,session.hasModels)}`}
        ${topology && session.hasConnectors?connectorPanel(view,version,mesh):''}
      </aside>
    </div>
  </div>`
  const picker=el.querySelector('[data-face-picker]')
  const options=picker?faceControls(view,el,version,picker,mesh):{}
  const connectors=el.querySelector('[data-connectors]')
  if (connectors) options.interceptPick=id=>!!connectors.pickFace?.(id)
  const renderer=mountMesh(el.querySelector('.vm-stage'),mesh,options)
  if (connectors) {
    setupConnectors(view,el,version,mesh,renderer)
    if (session.hasMechanicsV2) setupJoint(view,el,version,mesh,renderer)
  }
  el._dispose=renderer.dispose
  el.querySelector('[data-file=step]').onclick=async()=>{
    try {
      const source=await getBytes(session.workspace,record.source.blob_sha256)
      if (el.isConnected) view.download(source,node.name,'application/step')
    } catch(error) {view.toast(error.message)}
  }
  el.querySelector('[data-file=inp]').onclick=()=>view.download(inpBytes,
    node.name.replace(/\.(step|stp)$/i,'')+'-M'+(record.selected+1)+'.inp','text/plain')
  const settings=el.querySelector('[data-settings]')
  if (settings) settings.onclick=()=>promptStep(view,null,node)
  el.querySelectorAll('[data-mesh-index]').forEach(button=>button.onclick=()=>{
    const index=Number(button.dataset.meshIndex)
    if(record.selected!==index){record.selected=index;view.render()}
  })
  if (multi) setupContact(view,el,version,mesh,renderer)
  else if (el.querySelector('[data-modal-setup]')) setupAnalysis(view,el,node,record,version,mesh,inp,renderer)
}

export function installStepMesh(view) {
  view.openStep=independent=>promptStep(view,independent,null)
  view.stepMesh=(el,id)=>showMesh(view,el,id).catch(error=>{
    if (el.isConnected) el.textContent='无法打开网格。'+error.message
  })
}
