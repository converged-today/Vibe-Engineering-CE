import {fingerprint,getBytes} from './portable.js'
import {same} from './mechanics-state.js'
import {decodeMesh} from './step-geometry'
import {editViewport} from './step-edit-view'
import {checkEdit,measure} from './step-edit-check.js'
import './step-replay.css'
import './step-edit.css'

const blank=()=>({face_id:0,offset_mm:''})
const number=v=>Number(v.toFixed(6))
const vector=p=>'('+p.map(number).join(', ')+')'
const dimensions=b=>[0,1,2].map(i=>number(b[i+3]-b[i])).join(' × ')+' mm'
const describe=m=>m.solids+' 个实体 · '+number(m.volume_mm3)+' mm³'
const reference=(record,v)=>({mesh_id:v.mesh_id,input_sha256:record.source.blob_sha256,
  mesh_sha256:v.mesh.blob_sha256,topology_sha256:v.topology?.blob_sha256})

function comparison(before,after) {
  const row=(name,format)=>`<tr><td>${name}</td><td>${format(before)}</td><td>${format(after)}</td></tr>`
  return `<table class="ve-table"><thead><tr><th>测量值 · 只读</th><th>原件</th><th>派生件</th></tr></thead><tbody>
    ${row('实体 / 体积',describe)}
    ${row('包围盒 · X × Y × Z',m=>dimensions(m.bounds_mm))}
    ${row('最小坐标 · mm',m=>vector(m.bounds_mm.slice(0,3)))}
    ${row('最大坐标 · mm',m=>vector(m.bounds_mm.slice(3)))}
    </tbody></table>`
}

export function openStepEdit(view,node,onUse) {
  const owner=view.s,workspace=view.session.workspace,record=node.stepMesh,E=view.esc
  const version=record?.versions[record.selected]
  if (!version?.topology || !version.mesh || !record.source || !Number.isSafeInteger(version.solids) ||
      version.solids<1 || !Number.isFinite(version.volume_mm3) || version.volume_mm3<=0)
    return view.toast('缺少原件、实体测量或面拓扑，请重新生成网格后编辑。')
  const ref=reference(record,version)
  const histories=owner.nodes.filter(n=>{
    const h=n.stepEdit
    return !n.meshCaseOf && h?.source_id===node.id && h.status==='completed' &&
      Object.keys(ref).every(k=>h[k]===ref[k]) && h.step_sha256===n.stepMesh?.source?.blob_sha256 &&
      Array.isArray(h.steps) && h.steps.length>=1 && h.steps.length<=8 &&
      h.steps.every(s=>s?.operation==='offset' && Number.isSafeInteger(s.face_id) && Number.isFinite(s.offset_mm))
  })
  view.modal('STEP 直接编辑',`<div class="vm-prepare vm-edit">
    <div class="ve-row"><b>${E(node.name)} · M${record.selected+1}</b>
      <span class="ve-tag">原件 · ${E(version.source_unit)}</span><span class="ve-fill"></span>
      <span class="ve-sub">在独立副本上按顺序移动平面，原件保持不变。</span></div>
    <div class="ve-ca-main">
      <aside class="ve-ca-aside vm-settings">
        <b>模型与场景</b>
        <label class="ve-field">改型历史<select data-edit-plan disabled><option value="">新建步骤</option>
          ${histories.map((n,i)=>`<option value="${i}">${E(n.name)} · ${n.stepEdit.steps.length} 步</option>`).join('')}</select></label>
        <div class="ve-sub">点选原件平面，或从列表选择。偏移距离为新参数，正值沿外法线外移，负值内移。</div>
        <fieldset data-edit-fields disabled><div data-edit-rows></div>
          <div class="ve-row"><button class="btn" type="button" data-edit-add>${view.ico('plus')}添加步骤</button>
          <button class="btn" type="button" data-edit-undo>撤销试改</button></div>
        </fieldset>
      </aside>
      <section><div class="ve-ca-view" data-edit-stage></div>
        <div class="ve-note" data-edit-measure></div>
      </section>
    </div>
    <div role="status" data-edit-summary>正在核对 STEP、网格与面拓扑…</div>
    <div class="ve-red" data-edit-error role="alert"></div>
    <div class="ve-act">${view.button('close','取消','','btn')}
      <button type="button" class="btn" data-edit-run disabled>重放并预览</button>
      <button type="button" class="primary" data-edit-use disabled>使用此 STEP</button>
    </div></div>`,async body=>{
    const q=s=>body.querySelector('[data-edit-'+s+']')
    const fields=q('fields'),plan=q('plan'),rows=q('rows'),run=q('run'),apply=q('use')
    const add=q('add'),undo=q('undo'),status=q('summary'),error=q('error')
    const current=()=>body.isConnected && view.s===owner && view.session.workspace===workspace &&
      view.node(node.id)===node && node.stepMesh===record && record.versions[record.selected]===version &&
      same(ref,reference(record,version))
    let mesh
    try {
      const [inp,topology]=await Promise.all([ref.mesh_sha256,ref.topology_sha256,ref.input_sha256]
        .map(hash=>getBytes(workspace,hash)))
      if (!current()) throw Error('网格版本或工作区已改变，请重新打开。')
      const reader=new TextDecoder('utf-8',{fatal:true})
      mesh=decodeMesh(reader.decode(inp),version,JSON.parse(reader.decode(topology)))
    } catch(e) {
      status.textContent=''
      error.textContent=e.message
      return
    }
    const options='<option value="">选择面</option>'+mesh.faces.map(f=>
      `<option value="${f.id}">F${f.id} · 实体 ${f.body} · ${E(f.kind==='Plane'?'平面':f.kind)}</option>`).join('')
    const stack=[],controller=new AbortController()
    let steps=[blank()],active=0,history='',prepared
    const stage=editViewport(q('stage'),mesh,id=>{
      if (id && !fields.disabled && current()) choose(active,id,false)
    })
    const observer=new MutationObserver(()=>{
      if (body.isConnected) return
      observer.disconnect()
      controller.abort()
      stage.dispose()
    })
    observer.observe(body.parentElement,{childList:true})
    const remember=()=>{
      if (stack.length>=40) stack.shift()
      stack.push({steps:structuredClone(steps),active,history})
      undo.disabled=false
    }
    const invalidate=()=>{
      prepared=null
      apply.disabled=true
      status.textContent=error.textContent=''
      for (const cell of rows.querySelectorAll('[data-edit-progress]')) cell.replaceChildren()
      const invalid=steps.findIndex(s=>s.face_id && mesh.byId.get(s.face_id)?.kind!=='Plane')
      if (invalid>=0) error.textContent='第 '+(invalid+1)+' 步只支持平面。请重新选择，不能直接偏移孔壁或其他曲面。'
      run.disabled=invalid>=0 || steps.some(s=>!s.face_id)
    }
    function locate(i,orient=true) {
      active=i
      for (const row of rows.children) row.classList.toggle('ve-on',row===rows.children[i])
      const id=steps[i].face_id,m=measure(mesh,id)
      stage.show({id,normal:orient?m?.normal:undefined})
      const lines=['原件测量值 · 只读　'+describe(version),'网格包围盒　'+dimensions(mesh.bounds)]
      if (m) {
        const f=m.face
        lines.push('第 '+(i+1)+' 步 · 实体 '+f.body+' · F'+id+'　'+f.sides.length+' 个单元面 · '+f.nodes.length+' 节点')
        lines.push('网格面积约 '+number(m.area)+' mm²'+(m.normal?'　外法线 '+vector(m.normal):''))
      } else lines.push('请为第 '+(i+1)+' 步选择原件上的平面。')
      q('measure').textContent=lines.join('\n')
    }
    function choose(i,id,orient) {
      if (steps[i].face_id!==id) {
        remember()
        steps[i].face_id=id
        rows.children[i].querySelector('select').value=id||''
        invalidate()
      }
      locate(i,orient)
    }
    function draw() {
      rows.innerHTML=steps.map((s,i)=>`<div class="vm-operation" data-edit-row="${i}">
        <div class="ve-row">
          <label class="ve-field">第 ${i+1} 步 · 移动面<select data-edit-face>${options}</select></label>
          <label class="ve-field">偏移距离 / mm<input type="number" step="any" required
            data-edit-offset value="${E(s.offset_mm)}"></label>
          <button class="btn" type="button" aria-label="删除第 ${i+1} 步" data-edit-remove
            ${steps.length===1?'disabled':''}>${view.ico('x')}</button>
        </div><div class="ve-sub" data-edit-progress></div></div>`).join('')
      add.disabled=steps.length>=8
      undo.disabled=!stack.length
      plan.value=history
      for (const [i,row] of Array.from(rows.children).entries()) {
        const select=row.querySelector('select'),input=row.querySelector('input')
        select.value=steps[i].face_id||''
        row.onfocusin=()=>{if (active!==i) locate(i)}
        select.onchange=()=>choose(i,Number(select.value),true)
        row.querySelector('button').onclick=()=>{
          remember()
          steps.splice(i,1)
          active=Math.min(i,steps.length-1)
          draw()
        }
        let editing=false
        input.onblur=()=>{editing=false}
        input.oninput=()=>{
          if (!editing) remember()
          editing=true
          steps[i].offset_mm=input.value===''?'':input.valueAsNumber
          invalidate()
        }
      }
      invalidate()
      locate(active)
      rows.children[active].scrollIntoView({block:'nearest'})
    }
    plan.onchange=()=>{
      remember()
      history=plan.value
      steps=history===''?[blank()]:histories[Number(history)].stepEdit.steps.map(({face_id,offset_mm})=>({face_id,offset_mm}))
      active=0
      draw()
    }
    undo.onclick=()=>{
      if (!stack.length) return
      const last=stack.pop()
      steps=last.steps
      active=last.active
      history=last.history
      draw()
    }
    add.onclick=()=>{
      if (steps.length>=8) return
      remember()
      active=steps.length
      steps.push(blank())
      draw()
    }
    fields.disabled=plan.disabled=false
    draw()
    run.onclick=async()=>{
      if (run.disabled) return
      invalidate()
      const invalid=steps.findIndex(s=>!Number.isFinite(s.offset_mm) ||
        Math.abs(s.offset_mm)<0.0001 || Math.abs(s.offset_mm)>1e6)
      if (invalid>=0) {
        locate(invalid)
        error.textContent='第 '+(invalid+1)+' 步的偏移距离无效。请输入非零值，绝对值应为 0.0001 至 1,000,000 mm。'
        rows.children[invalid].querySelector('input').focus()
        return
      }
      const spec={...ref,steps:structuredClone(steps)}
      run.disabled=fields.disabled=plan.disabled=true
      status.textContent='正在重放并回读闭合实体…'
      try {
        if (!current()) throw Error('原件或工作区已改变，请重新打开。')
        const response=await fetch('/api/personal/step-edit',{method:'POST',body:JSON.stringify(spec),
          headers:{'Content-Type':'application/json','X-VE-Workspace':workspace},
          signal:AbortSignal.any([controller.signal,AbortSignal.timeout(75000)])})
        if (!current() || response.headers.get('X-VE-Workspace')!==workspace)
          throw Error('原件或工作区已改变，请重新打开。')
        const data=await response.json()
        if (!response.ok) throw Error(typeof data.detail==='string'?data.detail:'无法重放，请重新核对。')
        checkEdit(data,ref,spec.steps,version,mesh)
        if (!current() || !same(spec.steps,steps)) throw Error('步骤或原件已改变，请重新核对。')
        for (const [i,s] of data.steps.entries()) {
          const report=rows.children[i].querySelector('[data-edit-progress]'),p=s.selection
          report.className=s.status==='failed'?'ve-red':'ve-sub'
          if (s.status==='done') {
            const moved=p.center_mm.map((x,j)=>x+s.offset_mm*p.normal[j])
            report.textContent='已完成 · F'+s.face_id+' · STEP 面积 '+number(p.area_mm2)+' mm²\n'+
              '面心 '+vector(p.center_mm)+' → '+vector(moved)+' mm\n'+describe(s.after)
          } else report.textContent=s.message
        }
        if (data.status==='blocked') {
          const failed=data.steps.find(s=>s.status==='failed')
          locate(failed.index-1)
          rows.children[active].scrollIntoView({block:'nearest'})
          status.textContent='失败前　'+describe(failed.before)+' · '+dimensions(failed.before.bounds_mm)
          error.textContent='第 '+failed.index+' 步失败。'+failed.message+
            (failed.index<steps.length?'后续步骤已暂停。':'')+'请修改后重放。'
          return
        }
        const {step_base64,...receipt}=data
        const bytes=Uint8Array.from(atob(step_base64),c=>c.charCodeAt(0))
        if (!bytes.length || bytes.length>8388608 || await fingerprint(bytes)!==receipt.step_sha256)
          throw Error('派生 STEP 与重放回执不符。')
        if (!current() || !same(spec.steps,steps)) throw Error('步骤或原件已改变，请重新核对。')
        const stem=node.name.replace(/\.(stp|step)$/i,'').slice(0,52)
        const file=new File([bytes],stem+'-edit-'+receipt.step_sha256.slice(0,8)+'.step',{type:'model/step'})
        prepared={file,spec,receipt:{...receipt,source_id:node.id}}
        status.innerHTML=comparison(data.before,data.after)
        apply.disabled=false
      } catch(e) {
        status.textContent=''
        error.textContent=e.message
      } finally {
        run.disabled=fields.disabled=plan.disabled=false
      }
    }
    body.onkeydown=e=>{
      if (!(e.ctrlKey || e.metaKey) || e.isComposing || e.repeat) return
      if (e.key==='Enter') {e.preventDefault();run.click()}
      if (e.key==='z' && !e.shiftKey && !e.target.matches('input')) {e.preventDefault();undo.click()}
    }
    apply.onclick=()=>{
      if (apply.disabled || !prepared) return
      if (!current() || !same(steps,prepared.spec.steps)) {
        invalidate()
        error.textContent='步骤或原件已改变，请重新核对。'
        return
      }
      apply.disabled=true
      onUse(prepared.file,prepared.receipt)
    }
  },980)
}
