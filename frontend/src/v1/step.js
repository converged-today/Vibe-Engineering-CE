import {fingerprint, getBytes, putBytes} from './portable.js'
import {decodeMesh,faceSelection} from './step-geometry'
import {connectorPanel,setupConnectors} from './connectors.js'
import {checkConnectors,savedContact,same} from './mechanics-state.js'
import {setupJoint} from './step-joint.js'
import {contactPanel,setupContact} from './step-contact.js'
import {mountMesh} from './mesh-view'
import {bindQuality,refusedQuality} from './quality-request.js'
import {bindCaseCopy,bindCaseHistory,guardMesh,stepCaseView,meshTemplate} from './step-cases.js'
import {bindMeshActions,compatibleIndex} from './mesh-actions.js'
import {replayCover,replayHistory} from './cover-replay.js'
import {bindMeshPlan,canPlan} from './step-plan.js'
import {offerDiscard,staticEditLocation} from './statics-drafts.js'

const endpoint='/api/personal/step-mesh'
const originalProfiles=[['gap-refined','曲面接触加密'],['clamp-refined','螺栓圆边加密']]
const gradedProfiles=[['gap-graded','圆柱接触分段加密'],['clamp-graded','螺栓孔壁分层加密']]
const balancedProfile=['clamp-balanced','螺栓夹紧过渡加密']
const refinements=new Map([...originalProfiles,...gradedProfiles,balancedProfile])
const refinementHints=new Map([
  ['clamp-balanced','每件须为带单级凸台的同轴环形法兰。孔口和夹紧面加密，求解前再检查两件对中。'],
  ['gap-refined','仅四边圆柱面，圆弧目标间距为边长的 1/6。'],
  ['clamp-refined','完整内孔的圆边与孔壁目标间距为边长的 1/3。'],
  ['gap-graded','每个实体限一个四边圆柱面，按弦长协调圆弧分段，向体内逐渐放大网格。'],
  ['clamp-graded','限带单级凸台和完整内孔的回转法兰，沿径向、轴向分层。']
])
const field=(label,input)=>`<label class="ve-field">${label}${input}</label>`
const number=value=>Number(value.toPrecision(6))
const reader=new TextDecoder('utf-8',{fatal:true})

async function exchange(view,suffix,options) {
  const workspace=view.session.workspace
  const response=await fetch(endpoint+suffix,{...options,cache:'no-store',headers:{...options?.headers,'X-VE-Workspace':workspace}})
  if (!response.ok) {
    const error=await response.json().catch(()=>({}))
    const failure=Error(typeof error.detail==='string'?error.detail:'网格生成失败，请检查实体、尺寸和本机 Gmsh 环境。')
    if (response.headers.get('X-VE-Workspace')===workspace) {
      failure.status=response.status
      if (response.status===422 && view.session.hasMeshQuality) failure.quality=error.quality
    }
    throw failure
  }
  if (response.headers.get('X-VE-Workspace')!==workspace||view.session.workspace!==workspace) throw Error('工作区已切换，请重新打开。')
  return response
}

async function generate(view,bytes,settings,signal) {
  const workspace=view.session.workspace
  const params=new URLSearchParams(settings)
  const headers=view.session.hasMeshQuality?{'X-VE-Mesh-Quality':'1'}:{}
  const info=await (await exchange(view,'?'+params,{method:'POST',body:bytes,signal,headers})).json()
  return collectMesh(view,bytes,settings,signal,info,workspace)
}

async function collectMesh(view,bytes,settings,signal,info,workspace=view.session.workspace) {
  function guard(){
    signal.throwIfAborted()
    if(view.session.workspace!==workspace)throw Error('工作区已切换，请重新打开。')
  }
  guard()
  if ((settings.profile||refinements.has(info.strategy)) && (info.strategy!==settings.profile||info.solids!==2)) throw Error('局部加密设置与网格回执不符。')
  if (!info.mesh_id || info.input_sha256!==await fingerprint(bytes)) throw Error('输入文件摘要不匹配。')
  guard()
  const download=await exchange(view,'/'+encodeURIComponent(info.mesh_id)+'/mesh.inp',{signal})
  const inp=await download.arrayBuffer()
  if (info.mesh_sha256!==await fingerprint(inp)) throw Error('网格文件损坏，请重新生成。')
  guard()
  const sidecar=await exchange(view,'/'+encodeURIComponent(info.mesh_id)+'/topology.json',{signal})
  const bytesMap=await sidecar.arrayBuffer()
  if (info.topology_sha256!==await fingerprint(bytesMap)) throw Error('面映射摘要不一致，已停止绑定。')
  decodeMesh(reader.decode(inp),info,JSON.parse(reader.decode(bytesMap)))
  guard()
  // 用与原生文档相同的不可变存储，版本之间共享源件，备份不依赖原机生成目录。
  const source=await putBytes(workspace,bytes)
  guard()
  const mesh=await putBytes(workspace,inp)
  guard()
  const topology=await putBytes(workspace,bytesMap)
  guard()
  const {mesh_id,nodes,elements,solids,element_type,size_mm,min_quality,quality_metric,source_unit,gmsh_version}=info
  return {source,version:{mesh_id,mesh,topology,strategy:info.strategy,nodes,elements,solids,element_type,size_mm,
    min_quality,quality_metric,source_unit,gmsh_version,settings,worst_element:info.worst_element,
    volume_mm3:info.volume_mm3,mesh_volume_mm3:info.mesh_volume_mm3}}
}

function editMatches(v,h) {
  return !!v && v.mesh_id===h.mesh_id && v.mesh.blob_sha256===h.mesh_sha256 &&
    v.topology?.blob_sha256===h.topology_sha256 && h.status==='completed' &&
    Array.isArray(h.steps) && h.steps.length>0 && h.steps.length<=8 && h.steps.every((s,i)=>
      s?.operation==='offset' && s.index===i+1 && s.status==='done' &&
      Number.isSafeInteger(s.face_id) && s.face_id>0 && Number.isFinite(s.offset_mm) && s.offset_mm!==0 &&
      s.before?.volume_mm3>0 && s.after?.volume_mm3>0 &&
      s.input_sha256===(i?h.steps[i-1].output_sha256:h.input_sha256)) &&
    h.steps.at(-1).output_sha256===h.step_sha256
}

function editHistory(view,node) {
  const h=node.stepEdit
  if (!h) return ''
  const E=view.esc,origin=view.node(h.source_id),record=origin?.stepMesh
  const index=record?.versions.findIndex(v=>v.mesh_id===h.mesh_id)
  if (!record || record.source.blob_sha256!==h.input_sha256 ||
      node.stepMesh.source.blob_sha256!==h.step_sha256 || !editMatches(record.versions[index],h))
    return '<p class="ve-red">直接编辑历史与来源不符，无法复用参数。</p>'
  return `<details data-edit-history><summary>直接编辑历史 · ${E(h.steps.length)} 步</summary>
    <p>${E(origin.name)} · M${index+1}</p>
    <p>${E(h.kernel)} · ${E(h.source_unit)}</p>
    ${h.steps.map(s=>`<p>${E(s.index)} · F${E(s.face_id)} 偏移 ${E(s.offset_mm)} mm<br>
        体积 ${number(s.before.volume_mm3)} → ${number(s.after.volume_mm3)} mm³</p>`).join('')}
    <p>源文件 SHA-256　${E(h.input_sha256)}</p>
    ${record.selected===index?'':`<p>返回原件后请切回 M${index+1} 再编辑。</p>`}
    ${view.button('stepMesh:'+origin.id,'返回原件修改参数','arrow-left','ve-q')}
  </details>`
}

async function openDesign(view,independent,active,bracket) {
  const owner=view.s
  const {openParametric}=await import('./parametric.js')
  if (!active() || owner!==view.s) return
  await openParametric(view,async(picked,metadata)=>{
    if (owner!==view.s || !(picked instanceof File) || !metadata ||
        metadata.step_sha256!==await fingerprint(await picked.arrayBuffer()))
      throw Error('原生设计记录和 STEP 不一致，请重新打开。')
    if (owner===view.s) promptStep(view,independent,null,{picked,parametricRevision:metadata})
  },bracket)
}

function promptStep(view,independent,node,returning) {
  const {esc:E,session}=view, owner=view.s
  const previous=node?.stepMesh
  let stepEdit=returning?.stepEdit
  let nativeRevision=returning?.nativeRevision,coverReplay=returning?.coverReplay
  let parametricRevision=returning?.parametricRevision,stepReplay=returning?.stepReplay
  const recent=owner.nodes.filter(n=>n.stepMesh).reverse()
  const old=returning?.settings??previous?.versions[previous.selected]?.settings
  const select=(name,values)=>`<select name="${name}">${values.map(([key,label])=>`<option value="${key}">${label}</option>`).join('')}</select>`
  const choices=[...originalProfiles,...(session.hasGradedMesh?gradedProfiles:[])]
  if (session.hasBalancedMesh) choices.push(balancedProfile)
  const setup=session.hasMesh?`
    <div class="ve-row">
      ${field('算法',(session.hasBalancedMesh||session.hasGradedMesh||session.hasMechanicsV4)?select('profile',[['','标准四面体'],...choices]):'<input value="标准四面体" readonly>')}
      ${field('单元阶次',select('order',[[1,'一次 · C3D4'],[2,'二次 · C3D10']]))}
    </div>
    <div class="ve-row">
      ${field('尺寸控制',select('sizing',[['auto','自动'],['manual','手动']]))}
      ${field('<span>精细度　<output>5</output></span>','<input name="fineness" type="range" min="1" max="10" step="1" value="5">')}
      ${field('目标边长 · m','<input name="length" type="number" step="any" min="0" value="0.01">')}
    </div>
    <p class="ve-sub" data-refine-hint hidden></p>
    <div class="ve-note">选择带明确单位的闭合实体文件，最大 8 MiB。保留原文件，工程显示单位为 mm。生成网格不会启动求解。</div>`:''
  view.modal(previous?'网格设置':'打开本地 STEP',`
    ${!previous?`<div class="ve-row vm-import-tools">
      ${session.hasKit?`<button type="button" class="btn" data-parametric>${view.ico('file-input')}打开原生模型</button>
      <button type="button" class="btn" data-native-cover>${view.ico('box')}打开原生端盖</button>`:''}
      <button type="button" class="btn" data-external-import>${view.ico('upload')}导入外部网格</button>
    </div>`:''}
    ${!session.hasMesh&&!previous?'<div class="ve-note">本机未接入 Gmsh。仅记录来源会保存文件名，不会读取几何或生成网格。 '+view.button('setup','本机配置','settings-2','btn')+'</div>':''}
    <form class="vm-settings">
      <fieldset>
        ${previous?`<b>${E(node.name)}</b>`:field('STEP 文件','<input id="stepfile" type="file" accept=".step,.stp" required>')}
        ${setup}
      </fieldset>
      <p class="ve-sub" role="status"></p><div class="ve-red" role="alert"></div>
      <button type="button" class="btn" data-quality-diagnose hidden>${view.ico('crosshair')}定位不合格单元</button>
      <div class="ve-act">
        ${!previous&&independent?'<button type="button" class="btn" data-origin disabled>仅记录来源</button>':''}
        <button type="button" class="btn" data-stop>取消</button>
        ${session.hasMesh?`<button type="submit" class="primary" id="step-generate" ${previous?'':'disabled'}>${previous?'生成网格':'导入并生成网格'}</button>`:''}
      </div>
    </form>
    ${!previous && recent.length?`<h3>网格版本</h3><div class="vm-recent">${recent.map(n=>view.button('stepMesh:'+n.id,E(n.name),'boxes','ve-q')).join('')}</div>`:''}`, body=>{
    const form=body.querySelector('form'),controls=form.elements
    const file=body.querySelector('#stepfile'),go=body.querySelector('#step-generate')
    const stop=body.querySelector('[data-stop]'),origin=body.querySelector('[data-origin]')
    const info=body.querySelector('[role=status]'),err=body.querySelector('[role=alert]')
    const parametric=body.querySelector('[data-parametric]')
    if (parametric) parametric.onclick=async()=>{
      try {
        await openDesign(view,independent,()=>body.isConnected && owner===view.s)
      } catch(e) {if (body.isConnected) err.textContent=e.message;else view.toast(e.message)}
    }
    const native=body.querySelector('[data-native-cover]')
    if (native) native.onclick=async()=>{
      try {
        const {openNativeRevision}=await import('./native-revision.js')
        if (!body.isConnected || owner!==view.s) return
        await openNativeRevision(view,async(picked,metadata)=>{
          if (owner!==view.s || !(picked instanceof File) || !metadata ||
              metadata.step_sha256!==await fingerprint(await picked.arrayBuffer()))
            throw Error('原生版本和 STEP 摘要不符，请重新打开。')
          if (owner===view.s) promptStep(view,independent,null,{picked,nativeRevision:metadata})
        })
      } catch(e) {if (body.isConnected) err.textContent=e.message;else view.toast(e.message)}
    }
    const external=body.querySelector('[data-external-import]')
    if (external) external.onclick=async()=>{
      try {
        const {openExternalMesh}=await import('./external-mesh.js')
        if (body.isConnected && owner===view.s) openExternalMesh(view)
      } catch(e) {err.textContent=e.message}
    }
    const diagnose=body.querySelector('[data-quality-diagnose]')
    const clearDiagnosis=()=>{diagnose.hidden=true;diagnose.onclick=null}
    form.addEventListener('input',clearDiagnosis)
    form.addEventListener('change',clearDiagnosis)
    let controller
    const watcher=new MutationObserver(()=>{
      if (!body.isConnected) {controller?.abort();watcher.disconnect()}
    })
    watcher.observe(body.parentElement,{childList:true})
    stop.onclick=()=>{controller?.abort();view.close()}
    if (file) {
      if (origin) origin.onclick=()=>independent(file.files[0].name)
      file.onchange=()=>{
        const item=file.files[0]
        if (item!==returning?.picked) {
          nativeRevision=coverReplay=parametricRevision=stepReplay=stepEdit=undefined
        }
        err.textContent=''
        const valid=item && /\.st(?:e)?p$/i.test(item.name)
        if (origin) origin.disabled=!valid
        if (go) go.disabled=!valid || !item.size || item.size>8388608
        info.textContent=item?item.name+' · '+(item.size/1024).toFixed(1)+' KiB':''
        if (item && (!valid || go?.disabled)) err.textContent='请选择 8 MiB 以内的非空 STEP 或 STP 文件。'
      }
    }
    if (!go) {form.onsubmit=e=>e.preventDefault();return}
    if (file && returning?.picked) {
      const transfer=new DataTransfer()
      transfer.items.add(returning.picked)
      file.files=transfer.files
      file.onchange()
      nativeRevision=returning.nativeRevision
      coverReplay=returning.coverReplay
      parametricRevision=returning.parametricRevision
      stepReplay=returning.stepReplay
      stepEdit=returning.stepEdit
      if (parametricRevision) info.textContent+=' · '+parametricRevision.rev+' · 已回读原生设计'
      if (stepEdit) info.textContent+=' · 已完成 '+stepEdit.steps.length+' 步直接编辑'
      if (stepReplay) info.textContent+=' · 已重放 '+stepReplay.steps.length+' 步几何准备'
      if (coverReplay) info.textContent+=' · 已重放 3 步几何准备'
      if (nativeRevision) info.textContent+=' · '+nativeRevision.rev+' · 筋厚 '+nativeRevision.rib+' mm'
    }
    const sizing=controls.namedItem('sizing'),fine=controls.namedItem('fineness'),length=controls.namedItem('length')
    const profile=controls.namedItem('profile'),order=controls.namedItem('order')
    const hint=body.querySelector('[data-refine-hint]')
    function update() {
      const local=!!profile?.value
      if (local) {sizing.value='manual';order.value='1'}
      order.disabled=sizing.disabled=local
      hint.hidden=!local
      if(local) hint.textContent='双实体 · 一次四面体。'+refinementHints.get(profile.value)+'使用同一算法逐档减小目标边长。'
      const manual=sizing.value==='manual'
      length.closest('label').hidden=length.disabled=!manual
      fine.closest('label').hidden=manual
      body.querySelector('output').textContent=fine.value
    }
    if (old) {
      if (old.profile) {
        if (!profile || !choices.some(([key])=>key===old.profile)) {
          err.textContent='本机不支持原网格算法，重新生成前请切换到支持该算法的服务。'
          go.disabled=true
          return
        }
        profile.value=old.profile
      }
      fine.value=old.fineness
      controls.namedItem('order').value=old.order
      if (+old.size_mm>0) {sizing.value='manual';length.value=old.size_mm/1000}
    }
    if (profile) profile.onchange=update
    fine.oninput=sizing.onchange=update
    update()
    form.onsubmit=async e=>{
      e.preventDefault()
      if (controller || go.disabled) return
      err.textContent=''
      clearDiagnosis()
      const size=sizing.value==='manual'?length.valueAsNumber*1000:0
      if (sizing.value==='manual' && !(size>0 && Number.isFinite(size))) {err.textContent='请输入有效的正边长。';return}
      const settings={size_mm:size,order:controls.namedItem('order').value,fineness:fine.value}
      if (profile?.value) settings.profile=profile.value
      const picked=file?.files[0]
      controller=new AbortController()
      const {signal}=controller
      controls[0].disabled=go.disabled=true
      if (origin) origin.disabled=true
      stop.textContent='停止生成'
      info.textContent='正在核验实体并生成网格…'
      const selected=previous?.selected
      const active=()=>!signal.aborted && body.isConnected && owner===view.s &&
        (!node || view.node(node.id)===node && node.stepMesh===previous && previous.selected===selected)
      let bytes
      try {
        if (previous) {
          const index=await compatibleIndex(view,previous,settings,signal)
          if (!active()) return
          if (index>=0) {
            previous.selected=index
            stop.disabled=true
            if (!await session.flush()) {
              previous.selected=selected
              view.save()
              throw Error('未能保存网格选择。')
            }
            if (owner===view.s && body.isConnected) {
              view.open('stepMesh',node.id)
              view.toast('已复用网格 M'+(index+1)+'，未重新划分。')
            }
            return
          }
        }
        bytes=picked?await picked.arrayBuffer():await getBytes(session.workspace,previous.source.blob_sha256)
        if (!active()) return
        const history=stepEdit||stepReplay||coverReplay,design=parametricRevision||nativeRevision
        const matches=sha=>{
          if (design && design.step_sha256!==sha) throw Error('STEP 与所选原生版不一致。')
          if (parametricRevision && !owner.parametric?.models.some(model=>
            model.source.blob_sha256===design.source_sha256 && model.records.some(r=>
              same(r.metadata,design) && r.step.blob_sha256===sha && r.native.blob_sha256===design.native_sha256)))
            throw Error('原生修订已变更，请重新选择已保存设计。')
          if (history) {
            const source=view.node(history.source_id)?.stepMesh
            if (history.step_sha256!==sha || source?.source.blob_sha256!==history.input_sha256 ||
                !source?.versions.some(v=>v.mesh_id===history.mesh_id) || stepEdit && !editMatches(source.versions[source.selected],stepEdit))
              throw Error('准备历史与来源不一致，请回到原网格重新重放。')
          }
        }
        if (history||design) matches(await fingerprint(bytes))
        if (!active()) return
        const {source,version}=await generate(view,bytes,settings,signal)
        if (!active()) return
        matches(source.blob_sha256)
        const expected=design||stepEdit?.after||stepReplay?.after
        if (expected && (version.source_unit!=='mm' || version.solids!==expected.solids ||
            !(Math.abs(version.volume_mm3/expected.volume_mm3-1)<1e-5)))
          throw Error('网格来源与已回读设计的单位、实体或体积不符。')
        const object=node||{id:view.uid('cad'),name:picked.name,type:'part',standalone:true,
          imported:true,rev:'V1',parent:'engine',stepMesh:{source,versions:[],selected:0}}
        if (!node && nativeRevision) object.nativeRevision=structuredClone(nativeRevision)
        if (!node && coverReplay) object.coverReplay=structuredClone(coverReplay)
        if (!node && stepEdit) object.stepEdit=structuredClone(stepEdit)
        if (!node && stepReplay) object.stepReplay=structuredClone(stepReplay)
        if (!node && parametricRevision) object.parametricRevision=structuredClone(parametricRevision)
        const record=object.stepMesh,prior=record.selected
        const existing=record.versions.findIndex(v=>v.mesh_id===version.mesh_id)
        if (existing>=0) {
          const old=record.versions[existing]
          if (old.mesh.blob_sha256!==version.mesh.blob_sha256 ||
              old.topology?.blob_sha256!==version.topology.blob_sha256) {
            throw Error('同版网格重建结果不同，请调整设置另建版本并复核选区。')
          }
          record.selected=existing
          stop.disabled=true
          if (!await session.flush()) {
            record.selected=prior
            view.save()
            throw Error('未能保存网格选择。')
          }
          if (!body.isConnected || owner!==view.s) return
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
        if (signal.aborted) return
        err.textContent=error.message
        info.textContent=''
        if (error.quality && bytes) {
          try {
            const report=refusedQuality(error.quality,error.message,await fingerprint(bytes),settings)
            if (signal.aborted || !body.isConnected || owner!==view.s) return
            diagnose.hidden=false
            diagnose.onclick=async()=>{
              try {
                const {openMeshQuality}=await import('./mesh-quality.js')
                if (diagnose.hidden || !body.isConnected || owner!==view.s) return
                openMeshQuality(view,report,()=>{
                  if (owner===view.s && (!node || view.node(node.id)===node))
                    promptStep(view,independent,node,{settings,picked,nativeRevision,coverReplay,parametricRevision,stepReplay,stepEdit})
                })
              } catch(failure) {err.textContent=failure.message}
            }
          } catch(failure) {err.textContent=failure.message}
        }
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

// 同一网格页的选面器与接触检查分别控制高亮，切换时不修改已保存的条件。
const assemblyPicker=new WeakSet()
function checkAssemblyConditions(v) {
  if (v.solids<=1) return
  if (savedContact(v)||v.statics||v.joint||v.connectors?.some(c=>c.enabled))
    throw Error('请先清除接触、静力和已启用的连接器条件，或复用网格新建独立工况。')
}
function checkSupport(version,mesh) {
  const {mesh_id,ids,sets}=version.support
  if (ids?.length) checkAssemblyConditions(version)
  if (mesh_id!==version.mesh_id || !version.topology ||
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
      if(!view.stepActive())throw Error('当前工况或网格已变化，请重新打开。')
      // 单体允许在别的面设置支承，接地销所在的 CAD 面及所属单元侧不得复用。
      const used=new Set((version.connectors||[]).filter(c=>c.enabled).flatMap(c=>c.faces||[]))
      if (ids.some(id=>used.has(mesh.byId.get(id)?.cadId??id))) {
        throw Error('该面已用于连接器，请更换支承面或停用连接器。')
      }
      if (ids.length && version.statics) throw Error('请先到静力分析工作页清除已应用的条件，再应用模态支承。')
      if (ids.length && version.joint) throw Error('此网格已应用连接器静力，请先停用连接器再应用模态支承。')
      if (ids.length) checkAssemblyConditions(version)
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
      if(!view.stepActive())throw Error('当前工况或网格已变化，请重新打开。')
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

// 模态沿用单体的显式常量输入。材料库只带入副本，不改变原网格和已冻结作业。
function modalMaterial(view,form,node,record,version) {
  const field=name=>form.elements.namedItem(name)
  const trigger=form.querySelector('[data-modal-library]'),density=field('density')
  const info=form.querySelector('[data-modal-material]'),error=form.querySelector('[role=alert]')
  const materialLabel=version.solids>1?'全部 '+version.solids+' 个实体':'实体 1'
  const check=()=>{
    const invalid=!(density.valueAsNumber>0)
    const message=invalid?materialLabel+' 的模态密度须为正数，单位 kg/m³。':''
    density.setCustomValidity(message)
    return message
  }
  check()
  density.oninvalid=()=>{error.textContent=check()}
  for (const name of ['young','poisson','density']) field(name).oninput=()=>{
    check()
    error.textContent=''
    if (info) info.textContent=''
  }
  const verify=()=>{
    if (!form.isConnected || !view.stepActive() || view.node(node.id)!==node || record.versions[record.selected]!==version ||
        form.querySelector('fieldset').disabled) throw Error('网格版本或操作已变化，请重开材料库。')
  }
  if (trigger) trigger.onclick=async()=>{
    trigger.disabled=true
    error.textContent=''
    try {
      const {library}=await import('./statics-library.js')
      verify()
      library(view,null,m=>{
        verify()
        if (m.curve) throw Error('当前模态输入仅支持常量材料，无法直接带入温度曲线。')
        if (!(m.density_kg_m3>0)) throw Error(materialLabel+' 的模态分析需要密度，请选择含密度的材料。')
        field('young').value=m.young_mpa
        field('poisson').value=m.poisson
        density.value=m.density_kg_m3
        check()
        info.textContent=materialLabel+' · '+m.name+' · '+m.source
        error.textContent=''
      },false,verify)
    } catch(e) {error.textContent=e.message}
    finally {trigger.disabled=false}
  }
  return ()=>{
    const message=check()
    if (message) throw Error(message)
    return info?.textContent||''
  }
}

function setupAnalysis(view,el,node,record,version,mesh,inp,renderer) {
  const form=el.querySelector('form[data-modal-setup]')
  const readMaterial=modalMaterial(view,form,node,record,version)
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
      const initial=version.topology?meshTemplate(node):null
      checkConnectors(version)
      const source=readMaterial()
      const values=()=>['young','poisson','density','modes'].map(k=>form.elements.namedItem(k).value)
      const material=values()
      const current=()=>el.isConnected&&view.stepActive()&&choice===support.value&&
        same(material,values())&&source===readMaterial()&&(!initial||same(initial,meshTemplate(node)))
      if(!current())throw Error('当前网格或工况已变化，请重新打开。')
      const fixed=support.value==='faces'?faceSelection(mesh,version.support?.ids||[]):null
      if (version.solids>1) {
        checkAssemblyConditions(version)
        const bodies=new Set(fixed?.ids.map(id=>mesh.byId.get(id)?.body))
        if (!fixed || bodies.size!==version.solids || fixed.ids.some(id=>mesh.byId.get(id)?.cadId!=null))
          throw Error('请为每个独立实体至少应用一个完整的 CAD 固定面。')
      }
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
      if (!current()) return
      const spec=fixed?await supportInput(name,record,version,mesh,fixed,form):null
      if (!current()) return
      const model=spec?await view.tickets.freezeSurface(spec):await view.tickets.freezeModel(name,text)
      if (!current()) return
      if (choice!==support.value || (version.topology && !sameIds(renderer.selection().ids,version.support?.ids||[])) ||
          (fixed && !sameIds(fixed.ids,version.support.ids))) {
        throw Error('选区已更新，请重新预检查。')
      }
      if ((!fixed && model.input_sha256!==await fingerprint(new TextEncoder().encode(text))) ||
          model.nodes!==version.nodes || model.elements!==version.elements ||
          model.constrained_dofs!==dofs || model.analysis!=='frequency' || model.modes!==form.elements.modes.valueAsNumber) {
        throw Error('求解输入与当前网格、支承范围不一致。')
      }
      if (source) model.materialSummary=source
      if (fixed) model.supportSummary=`已复核固定支承 · ${fixed.sides.length} 个单元面 · ${fixed.nodes.length} 节点 · XYZ 三向`
      checkConnectors(version)
      model.mesh_id=version.mesh_id
      if (current()) view.tickets.confirmModel(model,()=>{
        if (!current() || (version.topology&&!sameIds(renderer.selection().ids,version.support?.ids||[])) ||
            (fixed && (!sameIds(fixed.ids,version.support?.ids||[]) || version.support?.mesh_id!==version.mesh_id)))
          throw Error('网格或支承已变化，请重新复核。')
        checkAssemblyConditions(version)
        checkConnectors(version)
      })
    } catch(error) {alert.textContent=error.message}
    finally {submit.disabled=false;form.querySelector('fieldset').disabled=false}
  }
}

function analysisFields(mesh,available,library,multi=false) {
  if (!available) return '<p class="ve-note">配置本机 CalculiX 后可检查模态输入。</p>'
  const numeric=(name,placeholder,limits='')=>`<input name="${name}" type="number" step="any" placeholder="${placeholder}" ${limits} required>`
  return `<form class="vm-settings" data-modal-setup><fieldset>
    ${field('支承',`<select name="support" required>
      <option value="">选择支承范围</option>
      ${mesh.faces?.length?'<option value="faces">固定支承 · 指定面</option>':''}
      ${multi?'':mesh.planes.map((p,i)=>`<option value="${i}">固定 · ${p.label}</option>`).join('')}
      ${multi?'':'<option value="free">自由模态</option>'}</select>`)}
    <p class="ve-sub" data-region></p>
    ${library?`<button type="button" class="btn" data-modal-library>材料库</button>
      <p class="ve-sub" data-modal-material aria-live="polite"></p>`:''}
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

async function showMesh(view,el,id,statics=false) {
  const node=view.node(id),record=node?.stepMesh
  const {esc:E,button:B,session}=view
  const version=record?.versions[record.selected]
  if (!version) throw Error('未找到该网格版本。')
  const active=guardMesh(view,node,record,version)
  const current=()=>el.isConnected&&active()
  const scoped=stepCaseView(view,node,record,version)
  el.textContent='正在核对 STEP 与网格…'
  const inpBytes=await getBytes(session.workspace,version.mesh.blob_sha256)
  const inp=reader.decode(inpBytes)
  const topology=version.topology?JSON.parse(reader.decode(await getBytes(session.workspace,version.topology.blob_sha256))):undefined
  const mesh=decodeMesh(inp,version,topology)
  if (version.support) checkSupport(version,mesh)
  const multi=version.solids>1
  const selecting=multi && !!topology && (assemblyPicker.has(version)||!!version.support?.ids.length)
  const modal=!multi||selecting
  const adapted=new Map([...refinements,['cone-rings','锥面分环加密'],['local-curvature','局部曲率加密'],['dense-curvature','曲面加密']])
  if (!current()) return
  if (statics) {
    if (!session.hasMechanicsV3 || !topology || (multi&&!session.hasMechanicsV4)) throw Error('请在具备相应静力求解能力的工作区打开 STEP 网格。')
    const {mountStatics}=await import('./statics.js')
    if (current()) {
      el.textContent=''
      el._dispose=mountStatics(scoped,el,version,mesh,record)
    }
    return
  }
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
        ${topology?`<button type="button" class="ve-q" data-reuse-mesh>${view.ico('layers')}复用网格</button>`:''}
        ${topology&&canPlan(view,node)?'<button type="button" class="ve-q" data-mesh-plan>'+view.ico('git-fork')+'多分析准备</button>':''}
        ${topology&&session.hasMesh?`<button type="button" class="ve-q" data-mesh-copy="case">${view.ico('copy')}复制工况</button>
        <button type="button" class="ve-q" data-mesh-copy="strategy">${view.ico('git-compare')}新增对算方案</button>
        <p class="ve-sub">工况 ${E(node.meshCaseId||node.id)}<br>方案 ${E(node.meshStrategyId||node.id)}</p>`:''}
        ${session.hasModels?'<button type="button" class="ve-q" data-step-case-history>'+view.ico('history')+'工况运行记录</button>':''}
        <button type="button" class="ve-q" data-external-mesh>${view.ico('upload')}导入外部网格</button>
        <h3>几何</h3><p>${E(node.name)}</p>
        ${node.nativeRevision?`<p class="ve-sub" data-native-source>${E(node.nativeRevision.rev)} · 筋厚 ${E(node.nativeRevision.rib)} mm</p>`:''}
        ${node.parametricRevision?`<details data-param-source><summary>原生设计 · ${E(node.parametricRevision.rev)}</summary>
          <p>${E(node.parametricRevision.name)}</p>${node.parametricRevision.params.map(p=>
            `<p>${E(p.name)}　${E(p.expression)}</p>`).join('')}</details>`:''}
        ${session.hasStepEdit && topology?`<button class="ve-q" type="button" data-step-edit>${view.ico('move')}直接编辑</button>`:''}
        ${editHistory(view,node)}
        ${session.hasStepReplay?`<button class="ve-q" type="button" data-step-replay>${view.ico('history')}几何准备</button>`:''}
        ${node.stepReplay?`<details data-step-history><summary>几何准备历史</summary>
          <p>${E(node.stepReplay.kernel)}</p>${node.stepReplay.steps.map(s=>`<p>${E(s.index)} · ${E(({scale:'缩放',split:'平面分割',rotate:'旋转',translate:'平移'})[s.operation])}
          ${E(s.factors?.join(' × ')??(s.axis+' '+(s.angle_deg!=null?s.angle_deg+'°':s.value+' '+s.unit)))}<br>
          ${E(s.after.solids)} 个实体 · ${E(number(s.after.volume_mm3))} mm³</p>`).join('')}
          <p>源文件 SHA-256　${E(node.stepReplay.input_sha256)}</p></details>`:''}
        ${session.replaySources.includes(record.source.blob_sha256)?`<button class="ve-q" type="button" data-cover-replay>${view.ico('history')}端盖孔壁分割</button>`:''}
        ${node.coverReplay?replayHistory(view,node.coverReplay):''}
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
        <p>Gmsh ${E(version.gmsh_version)} · ${refinements.has(version.strategy)?'一次四面体':'标准四面体'}</p>
        ${adapted.has(version.strategy)?`<p class="ve-sub" data-adapted>${refinements.has(version.strategy)?'局部加密':'自动调整'} · ${adapted.get(version.strategy)}</p>`:''}
        <p data-counts>${E(version.nodes)} 节点 · ${E(version.elements)} 单元</p>
        <p>${E(version.quality_metric)} 最小值　${numberText(version.min_quality)}</p>
        <p>最低质量单元　${E(version.worst_element)}</p>
        ${session.hasMeshQuality&&topology?`<button class="btn" type="button" data-mesh-quality>${view.ico('crosshair')}网格质量与收敛</button>
          <div class="ve-sub" role="status" data-quality-status></div>`:''}
        ${version.element_type==='C3D10'?'<p class="ve-sub">二次单元面按中间节点细分显示</p>':''}
        <details><summary>体积核对</summary><p>实体　${numberText(version.volume_mm3)} mm³</p>
        <p>网格　${numberText(version.mesh_volume_mm3)} mm³</p>
        <p>相对偏差　${numberText(100*Math.abs(version.mesh_volume_mm3/version.volume_mm3-1))}%</p>
        <p>收敛需按相同工况、位置与单位另行核对。</p></details>
        ${multi&&session.hasMechanicsV4?'<p class="ve-sub">用同一算法生成三档手动网格并分别运行间隙接触或螺栓预紧。可在「本机作业 → 查看输出」中比较收敛。</p>':''}
        ${multi&&topology&&session.hasTopologyMapping?`<button class="btn" type="button" data-assembly-support>
          ${view.ico('crosshair')}${selecting?'返回装配接触':'装配固定支承'}</button>`:''}
        ${!modal?contactPanel(session,version):`
        ${selecting?'<p class="ve-sub">逐体选面。独立模态对全部实体采用同一材料，不计接触或连接器。</p>':''}
        ${topology&&session.hasTopologyMapping?`<button class="btn" type="button" data-map-support>${view.ico('crosshair')}复核支承映射</button>`:''}
        ${topology?'<h3>固定支承</h3><div data-face-picker></div>':'<p class="ve-note">旧网格未记录 CAD 面，请重新生成以指定任意面。</p>'}
        `}
        ${topology&&session.hasMechanicsV3&&(!multi||session.hasMechanicsV4)?`<h3>静力分析</h3>
        ${multi?'<p class="ve-sub">适用于分离的独立实体。逐体指定材料和支承，不计面接触。</p>':''}
        ${!multi&&session.hasTopologyMapping?`<button class="btn" type="button" data-transfer-statics>${view.ico('layers')}复核静力条件</button>`:''}
        <button class="btn" type="button" data-open-statics>${view.ico('activity')}打开静力分析工作页</button>
        ${version.statics?'<p class="ve-sub">已应用静力条件，运行前请重新复核。</p>':''}`:''}
        ${!modal?'':`<h3>${multi?'独立实体模态':'模态分析'}</h3>
        ${analysisFields(mesh,session.hasModels,session.hasMaterialLibrary&&session.hasMechanicsV4,multi)}`}
        ${topology && session.hasConnectors && !selecting?connectorPanel(view,version,mesh):''}
      </aside>
    </div>
  </div>`
  const picker=el.querySelector('[data-face-picker]')
  const options=picker?faceControls(scoped,el,version,picker,mesh):{}
  const connectors=el.querySelector('[data-connectors]')
  if (connectors) options.interceptPick=id=>!!connectors.pickFace?.(id)
  const renderer=mountMesh(el.querySelector('.vm-stage'),mesh,options)
  if (connectors) {
    setupConnectors(scoped,el,version,mesh,renderer)
    if (session.hasMechanicsV2) setupJoint(scoped,el,version,mesh,renderer)
  }
  el._dispose=renderer.dispose
  bindQuality(view,el,node,version,inp,exchange)
  bindMeshActions(view,el,node,record,version,mesh)
  bindMeshPlan(view,el,node,current,collectMesh)
  bindCaseCopy(view,el,node,compatibleIndex,current)
  bindCaseHistory(scoped,el,node,current)
  el.querySelector('[data-file=step]').onclick=async()=>{
    try {
      const source=await getBytes(session.workspace,record.source.blob_sha256)
      if (current()) view.download(source,node.name,'application/step')
    } catch(error) {view.toast(error.message)}
  }
  el.querySelector('[data-file=inp]').onclick=()=>view.download(inpBytes,
    node.name.replace(/\.(step|stp)$/i,'')+'-M'+(record.selected+1)+'.inp','text/plain')
  const edit=el.querySelector('[data-step-edit]')
  if (edit) edit.onclick=async()=>{
    try {
      const {openStepEdit}=await import('./step-edit.js')
      if (!current()) return
      openStepEdit(view,node,(picked,stepEdit)=>{
        const settings={...version.settings}
        delete settings.profile
        promptStep(view,null,null,{picked,stepEdit,settings})
      })
    } catch(e) {view.toast(e.message)}
  }
  const general=el.querySelector('[data-step-replay]')
  if (general) general.onclick=async()=>{
    try {
      const {prepareStep}=await import('./step-replay.js')
      if (!current()) return
      prepareStep(view,node,(picked,stepReplay)=>{
        const settings={...version.settings}
        delete settings.profile
        promptStep(view,null,null,{picked,stepReplay,settings})
      })
    } catch(e) {view.toast(e.message)}
  }
  const prepare=el.querySelector('[data-cover-replay]')
  if (prepare) prepare.onclick=()=>replayCover(view,node,(picked,coverReplay)=>{
    promptStep(view,null,null,{picked,coverReplay,settings:version.settings})
  })
  const staticsButton=el.querySelector('[data-open-statics]')
  if (staticsButton) staticsButton.onclick=()=>view.open('statics',id)
  const settings=el.querySelector('[data-settings]')
  if (settings) settings.onclick=()=>promptStep(view,null,node)
  el.querySelectorAll('[data-mesh-index]').forEach(button=>button.onclick=()=>{
    const index=Number(button.dataset.meshIndex)
    if(record.selected!==index){record.selected=index;view.render()}
  })
  const toggle=el.querySelector('[data-assembly-support]')
  if (toggle) toggle.onclick=()=>{
    try {
      if (selecting) {
        if (version.support?.ids.length) throw Error('请先清空固定支承并应用，或复用网格新建接触工况。')
        assemblyPicker.delete(version)
      } else {
        checkAssemblyConditions(version)
        assemblyPicker.add(version)
      }
      view.render()
    } catch(e) {view.toast(e.message)}
  }
  if (!modal) setupContact(scoped,el,version,mesh,renderer)
  else if (el.querySelector('[data-modal-setup]')) setupAnalysis(scoped,el,node,record,version,mesh,inp,renderer)
}

export function installStepMesh(view) {
  view.staticEditLocation=()=>staticEditLocation(view)
  view.hasStaticEdits=()=>!!view.staticEditLocation()
  view.statics=(el,id)=>showMesh(view,el,id,true).catch(error=>{
    if (!el.isConnected) return
    el.textContent='无法打开静力分析。'+error.message
    offerDiscard(view,el,view.node(id))
  })
  view.staticResult=(el,key,analysis)=>{
    el.textContent='正在核对冻结输入、运行号及原始场…'
    openResult(view,el,key,analysis).catch(error=>{
      if (!el.isConnected) return
      el.setAttribute('role','alert')
      el.textContent='无法查看本次静力结果。'+error.message
    })
  }
  view.openStep=independent=>promptStep(view,independent,null)
  view.openBracket=(plan,active)=>openDesign(view,null,active,plan)
  view.stepMesh=(el,id)=>showMesh(view,el,id).catch(error=>{
    if (el.isConnected) el.textContent='无法打开网格。'+error.message
  })
}

// 结果页只持久化作业和运行的组合标识。禁止从当前选中的网格或最近一次结果补场。
async function openResult(view,el,key,analysis) {
  if (!view.session.hasMechanicsV3 || !/^job-[a-f0-9]{32}~run-[a-f0-9]{32}$/.test(key))
    throw Error('当前工作区未提供对应结果。')
  const [id,run]=key.split('~')
  const [data,module]=await Promise.all([view.tickets.staticField(id,run),import('./statics.js')])
  if (analysis) {
    const {matchesReference}=await import('./statics-report.js')
    if (view.node(analysis.id)!==analysis || !matchesReference(view.s.nodes,analysis,data.job))
      throw Error('设计、网格或运行摘要发生变化，请回到原始作业核对。')
  }
  if (!el.isConnected) return
  el.textContent=''
  el._dispose=module.mountStaticResult(view,el,data.job,data.field)
}
