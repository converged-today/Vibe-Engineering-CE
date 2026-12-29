// 只把本机候选带入编辑器。检测、应用、冻结和提交均为独立动作。
import {checkConnectors,savedContact,contactKinds,availableKind,hasPreload,mechanicsName,matched} from './mechanics-state.js'
import {confirmCondition} from './condition-dialog.js'
import {resumeMechanics,discardMechanics,inspectMechanics,replaceContact,contactHint,selectedKind} from './step-mechanics.js'
const value=n=>String(Number(n.toPrecision(7)))
const mounted=(el,version,view)=>el.isConnected && view.stepActive() && view.s.nodes.some(n=>
  n.stepMesh?.versions[n.stepMesh.selected]===version)
const pairKeys=['mesh_id','candidate_sha256','master_face','slave_face','support_face','load_face']
const pairData=p=>Object.fromEntries(pairKeys.map(key=>[key,p[key]]))

export function contactPanel(session,version) {
  const blocked=!version.topology?'请重新生成网格以核对实体面。':
    !session.hasContact?'需配置本机 Gmsh 和 CalculiX 后复核接触。':
    version.element_type!=='C3D4'?'接触静力需一次四面体，请在网格设置中选择一次。':''
  return `<h3>几何输入</h3>
    <p>参与体　${version.solids} 个</p>
    ${blocked?`<p class="ve-note">${blocked}</p>`:`
      ${session.hasMechanics?`<label class="ve-field">物理接触设置
        <select data-contact-kind>${contactKinds.filter(k=>availableKind(session,k))
          .filter(k=>k==='multifriction'?version.solids>=3:version.solids===2||k==='assembly'||k==='spatial').map(k=>
            `<option value="${k}" ${k===selectedKind(version)?'selected':''}>${mechanicsName(k)}</option>`).join('')}</select></label>`:''}
      <button class="btn" type="button" data-inspect-contact data-s="inspect">模型检查与接触候选</button>
      <button type="button" class="btn" data-clear-contact ${savedContact(version)?'':'hidden'}>删除已应用接触条件</button>
      <div data-contact-editor>
        ${contactHint(version,session.hasMechanics?selectedKind(version):'contact')}
      </div>
      <div class="ve-red" role="alert" data-contact-error></div>`}`
}

export function setupContact(view,el,version,mesh,renderer) {
  const inspect=el.querySelector('[data-inspect-contact]')
  if (!inspect) return
  const editor=el.querySelector('[data-contact-editor]')
  const alert=el.querySelector('[data-contact-error]')
  const {esc:E,tickets}=view
  const show=(one,two=[],body=0)=>{
    renderer.isolate(body)
    renderer.highlight(one,two)
  }
  const mode=el.querySelector('[data-contact-kind]')
  const clear=el.querySelector('[data-clear-contact]')
  const reset=()=>{
    discardMechanics(version)
    clear.hidden=!savedContact(version)
    alert.textContent=''
    show([])
    editor.innerHTML=contactHint(version,mode?.value||'contact')
    inspect.disabled=false
  }
  const ctx={view,el,version,mesh,inspect,editor,alert,show,reset,matched,mounted}
  if (mode) {
    mode.onchange=reset
    el.addEventListener('connectors-changed',()=>{
      if (hasPreload(version) && view.session.hasMechanicsV3 && version.solids===2) mode.value='clamp'
      else if (mode.value==='clamp') mode.value=selectedKind(version)
      reset()
    })
  }
  clear.onclick=async()=>{
    const kind=savedContact(version)
    if (!kind || !mounted(el,version,view) || !await confirmCondition(view,version,clear,
        '删除本版已应用的接触与边界条件？原票据和连接器保留。')) return
    delete version[kind]
    discardMechanics(version)
    view.save()
    view.render()
  }
  resumeMechanics(ctx,mode)
  inspect.onclick=async()=>{
    if (mode) mode.disabled=true
    inspect.disabled=true
    alert.textContent=''
    try {
      if (version.statics) throw Error('请先到静力分析工作页删除已应用的静力条件。')
      if (mode && mode.value!=='contact') {
        return await inspectMechanics(ctx,mode.value)
      }
      const pair=await tickets.contact('/candidates',{mesh_id:version.mesh_id})
      if (!mounted(el,version,view)) return
      if (!matched(pair,version)) throw Error('候选与网格版本不一致，请重新生成网格。')
      const master=mesh.faces.find(f=>f.id===pair.master_face)
      const slave=mesh.faces.find(f=>f.id===pair.slave_face)
      if (!master||!slave||master.body!==pair.master_body||slave.body!==pair.slave_body||master.body===slave.body)
        throw Error('主从面与当前参与体不符。')
      const prior=version.contact
      const saved=prior && pairKeys.every(k=>prior[k]===pair[k])?prior:null
      const material=saved?'材料 1 份 · 待复核':'材料 0 份 · 需设置'
      view.modal('模型检查 · 接触与装配',`
        <p>参与体 ${version.solids} 个。已有接触 ${saved?1:0} 对。</p>
        ${[master,slave].map(f=>`<div class="ve-job">实体 ${f.body}<div class="ve-fill"></div>${material}</div>`).join('')}
        <h4>接触候选</h4>
        <div class="ve-row"><b>实体 ${master.body} → 实体 ${slave.body}</b>
          <span class="ve-sub">面 ${master.id} / ${slave.id}</span><div class="ve-fill"></div>
          <button type="button" class="btn" data-ce="contact0">${saved?'查看接触':'复核候选'}${view.ico('arrow-right')}</button></div>
        <p>间隙 ${value(pair.gap_mm)} mm　面积 ${value(pair.area_mm2)} mm²　法向点积 ${value(pair.normal_dot)}</p>
        <p class="ve-note">检测只提出配对。请在视口分别核对主面和从面，再应用接触。</p>
        <div class="ve-act">${view.button('close','取消','','btn')}</div>`,body=>{
        body.querySelector('[data-ce=contact0]').onclick=()=>{
          view.close()
          if (mounted(el,version,view)) review(pair,master,slave,saved)
        }
      },500)
    } catch(error) {alert.textContent=error.message}
    finally {inspect.disabled=false;if(mode)mode.disabled=false}
  }

  function review(pair,master,slave,saved) {
    inspect.disabled=true
    const input=(name,label,limits)=>`<label class="ve-field">${label}
      <input name="${name}" type="number" step="any" required ${limits} value="${E(String(saved?.[name]??''))}"></label>`
    const face=(role,text,f)=>`<button class="ve-q" data-side="${role}" type="button" aria-pressed="false">
      ${text}　实体 ${f.body} · 面 ${f.id} <small>${f.sides.length} 个单元面</small></button>`
    editor.innerHTML=`
      <h3>物理接触对</h3>
      <p>面对面 · 无摩擦</p>
      ${face('master','主面',master)}${face('slave','从面',slave)}
      <p class="ve-sub" data-review>点击主面、从面分别查看所属实体。</p>
      <button type="button" class="btn" data-all>显示全部</button>
      <h3>边界条件</h3>
      <button type="button" class="ve-q" data-highlight="support">底面 ${pair.support_face} · 固定 Uz</button>
      <button type="button" class="ve-q" data-highlight="x">X 最小面 ${pair.guide_x_faces.join('、')} · 固定 Ux</button>
      <button type="button" class="ve-q" data-highlight="y">Y 最小面 ${pair.guide_y_faces.join('、')} · 固定 Uy</button>
      <button type="button" class="ve-q" data-highlight="load">顶面 ${pair.load_face} · 沿 −Z 加载</button>
      <form class="vm-settings"><fieldset>
        <h3>材料与载荷</h3>
        <p class="ve-sub">两体共用各向同性线弹性材料。合力按顶面面积分配。</p>
        <div class="ve-row">${input('young_mpa','弹性模量 · MPa','min="100" max="1000000"')}${input('poisson','泊松比','min="0" max="0.45"')}</div>
        ${input('force_n','压紧合力 · N','min="0"')}
        <label class="ve-row" style="flex-wrap:nowrap;margin:12px 0"><input type="checkbox" style="width:auto;margin:0" required data-reviewed>已核对配对、导向、支承与载荷</label>
      </fieldset>
      <div class="ve-act" style="margin-top:4px"><button type="button" class="btn" data-cancel>取消</button>
        <button type="submit" class="btn ve-blue" data-apply-contact disabled>应用</button></div>
      <button type="button" class="primary" data-check-contact disabled>预检查</button>
      </form>`
    const seen=new Set(), form=editor.querySelector('form')
    const apply=form.querySelector('[data-apply-contact]'), check=form.querySelector('[data-check-contact]')
    const confirmed=form.querySelector('[data-reviewed]')
    const submitted=form.querySelector('fieldset')
    const guide={support:[pair.support_face],load:[pair.load_face],x:pair.guide_x_faces,y:pair.guide_y_faces}
    let current=null
    const enable=()=>{
      current=null
      check.disabled=true
      apply.disabled=seen.size!==2||!confirmed.checked
      alert.textContent=''
    }
    form.oninput=event=>{
      if(event.target!==confirmed) confirmed.checked=false
      enable()
    }
    const preview=(one,two,body,target)=>{
      show(one,two,body)
      editor.querySelectorAll('[data-side],[data-highlight]').forEach(e=>{
        e.classList.toggle('ve-on',e===target)
        e.setAttribute('aria-pressed',String(e===target))
      })
    }
    editor.querySelectorAll('[data-side]').forEach(btn=>btn.onclick=()=>{
      const main=btn.dataset.side==='master'
      seen.add(btn.dataset.side)
      preview(main?[master.id]:[],main?[]:[slave.id],main?master.body:slave.body,btn)
      editor.querySelector('[data-review]').textContent=`单独显示实体 ${main?master.body:slave.body}　已查看 ${seen.size}/2`
      if (!current) enable()
    })
    editor.querySelectorAll('[data-highlight]').forEach(btn=>btn.onclick=()=>{
      preview(guide[btn.dataset.highlight],[],0,btn)
      editor.querySelector('[data-review]').textContent='全部实体 · '+btn.textContent
    })
    editor.querySelector('[data-all]').onclick=()=>{
      preview([master.id],[slave.id],0,null)
      editor.querySelector('[data-review]').textContent=`全部实体　已查看 ${seen.size}/2`
    }
    editor.querySelector('[data-cancel]').onclick=reset
    form.onsubmit=async event=>{
      event.preventDefault()
      if (apply.disabled || !confirmed.checked || seen.size!==2 || !mounted(el,version,view)) return
      const num=k=>form.elements.namedItem(k).valueAsNumber
      const strain=num('force_n')/(pair.area_mm2*num('young_mpa'))
      if (!(strain>=1e-7 && strain<=0.001)) {
        alert.textContent='压紧合力除以面积和弹性模量须在 1e−7 至 0.001 之间。'
        return
      }
      const settings={...pairData(pair),guide:'xmin-ymin',young_mpa:num('young_mpa'),poisson:num('poisson'),force_n:num('force_n')}
      apply.disabled=true
      if (!await replaceContact(view,version,'contact',settings,alert,form)) {
        apply.disabled=!confirmed.checked
        return
      }
      current=settings
      clear.hidden=false
      view.save()
      check.disabled=false
      alert.textContent=''
      editor.querySelector('[data-all]').click()
      view.toast('已应用接触和边界条件，请预检查')
    }
    check.onclick=async()=>{
      if (check.disabled||!current||!mounted(el,version,view)) return
      submitted.disabled=check.disabled=true
      alert.textContent=''
      try {
        checkConnectors(version,'contact')
        if (!await view.session.flush()) throw Error('接触设置保存失败，请重试。')
        if (!mounted(el,version,view)||!check.isConnected) return
        const frozen=await tickets.contact('/preflight',{...current,confirmed:true})
        if (!mounted(el,version,view)||!check.isConnected) return
        if (!matched(frozen,version) || !frozen.model_id || !frozen.input_sha256 ||
            frozen.nodes!==version.nodes || frozen.elements!==version.elements ||
            Object.entries(current).some(([k,v])=>frozen[k]!==v)) throw Error('接触输入与已复核的条件不符。')
        checkConnectors(version,'contact')
        if (!version.contact || Object.entries(current).some(([k,v])=>version.contact[k]!==v)) throw Error('设置已变化，请重新复核。')
        const applied=current
        tickets.confirmContact(frozen,()=>{
          checkConnectors(version,'contact')
          if (!mounted(el,version,view) || !check.isConnected || applied!==current || !version.contact ||
              Object.entries(applied).some(([k,v])=>version.contact[k]!==v))
            throw Error('工况已变化，请重新复核。')
        })
      } catch(error) {alert.textContent=error.message}
      finally {submitted.disabled=check.disabled=false}
    }
    show([master.id],[slave.id])
    editor.scrollIntoView({block:'start'})
  }
}
