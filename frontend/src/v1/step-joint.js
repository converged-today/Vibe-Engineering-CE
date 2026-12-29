import {activeConnectors,contactKinds,hasPreload,matched,requireJoint,same,savedContact,validateSettings,verifyFrozen}
  from './mechanics-state.js'
import {axes,bindEditor,bindFaces,draftValues,fields,fmt} from './mechanics-fields.js'
import {confirmCondition} from './condition-dialog.js'

const drafts=new WeakMap()
const connectedFaces=c=>c.type==='pin'?c.faces:[c.headEdge||c.head,c.thread||c.nutEdge||c.nut]
const describe=c=>c.type==='bolt'?
  `${c.boltType==='nut'?'螺栓与螺母':'螺钉'} · Ø ${fmt(c.diameter*1000)} mm${c.preload?' · 预紧 '+fmt(c.force)+' N':''}`:
  `${c.interaction==='ground'?'体与地':'体与体'}${c.axial==='spring'?' · '+fmt(c.stiffness/1000)+' N/mm':''}${c.rotation==='spring'?' · '+fmt(c.torsion)+' N·m/rad':''}`

export function setupJoint(view,el,v,mesh,renderer) {
  const connectors=el.querySelector('[data-connectors]')
  const section=document.createElement('section')
  connectors.after(section)
  const {esc:E,tickets}=view
  const mounted=()=>section.isConnected && view.stepActive()
  const show=ids=>{renderer.isolate(0);renderer.highlight(ids)}
  const checkVersion=items=>{
    requireJoint(v)
    if (hasPreload(v)) throw Error('已启用预紧，请使用螺栓预紧与接触。')
    if (!mounted() || !same(v.connectors,items)) throw Error('连接器已变化，请重新复核。')
    if (connectors.querySelector('.s-editor')) throw Error('请先应用或取消当前连接器草稿。')
  }
  function render() {
    section.replaceChildren()
    if (!activeConnectors(v).length || (view.session.hasMechanicsV3 && hasPreload(v))) return
    section.innerHTML=`<h3>连接器静力</h3>
      ${!['C3D4','C3D10'].includes(v.element_type)?'<p class="ve-note">请使用一次或二次四面体网格。</p>':`
      <button type="button" class="btn" data-inspect-joint data-s="inspect">模型检查与连接器</button>
      <div data-joint-editor>${v.joint?'<p class="ve-sub">已应用静力条件，运行前请重新复核。</p>':''}</div>
      <div role="alert" class="ve-red" data-joint-error></div>`}`
    const inspect=section.querySelector('[data-inspect-joint]')
    if (!inspect) return
    const error=section.querySelector('[data-joint-error]')
    const editor=section.querySelector('[data-joint-editor]')
    const items=structuredClone(v.connectors)
    const active=activeConnectors(v)
    const alive=()=>mounted() && editor.isConnected
    inspect.onclick=async()=>{
      error.textContent=''
      inspect.disabled=true
      try {
        checkVersion(items)
        const c=await tickets.mechanics('joint','/candidates',{mesh_id:v.mesh_id})
        if (!alive()) return
        checkVersion(items)
        if (!matched(c,v)||c.bodies.length!==v.solids||!c.faces.length||
            c.faces.some(f=>mesh.byId.get(f.id)?.body!==f.body))
          throw Error('连接器候选与本机网格不符，请核对实体和平面。')
        view.modal('模型检查 · 接触与装配',`<p>参与体 ${v.solids} 个。启用连接器 ${active.length} 个。</p>
          ${active.map((a,i)=>`<div class="ve-row"><b>${E(a.name)}</b><span class="ve-sub">${E(a.behavior)}</span>
            <div class="ve-fill"></div><button class="btn" data-ce="joint${i}">复核连接器${view.ico('arrow-right')}</button></div>
            <p>${describe(a)} · 面 ${E(connectedFaces(a).join(' / '))}</p>`).join('')}
          <div class="ve-note">本次传力仅通过已启用的连接器。不会同时施加面接触。</div>
          <div class="ve-act">${view.button('close','取消','','btn')}</div>`,body=>{
            body.querySelectorAll('[data-ce]').forEach((btn,i)=>btn.onclick=()=>{
              view.close()
              if (alive()) review(c,i)
            })
          },520)
      } catch(e) {error.textContent=e.message}
      finally {inspect.disabled=!!editor.querySelector('form')}
    }

    function review(c,index,draft) {
      inspect.disabled=true
      const prior=v.joint
      const saved=prior?.candidate_sha256===c.candidate_sha256 && prior.mesh_id===v.mesh_id?{...prior}:null
      if (saved) axes.forEach((k,i)=>{saved['force_'+k]=saved.force_n[i]})
      const {pick,vector,tick,material}=fields(view,draft||saved)
      const ground=active.some(a=>a.interaction==='ground')
      editor.innerHTML=`<form class="vm-settings st27 vm-faces vm-mechanics">
        <div class="s-area"><div class="s-editor">
        <div class="s-eh"><b>连接器静力</b>
          <button type="submit" class="s-btn primary" data-accept disabled aria-label="应用设置">${view.ico('check')}</button>
          <button type="button" class="s-btn" data-cancel aria-label="放弃编辑并关闭">${view.ico('x')}</button>
        </div><fieldset class="s-scroll"><div class="s-path">连接器　/　Connectors</div>
        ${active.map((a,i)=>`<div class="s-pick"><button type="button" class="s-btn" data-preview="${i}">${E(a.name)} · ${E(a.behavior)}</button>
          <p>${describe(a)}</p></div>`).join('')}
        <h4>边界条件</h4>
        ${ground?'<p>接地销支承 · 不附加固定面</p>':pick('support_face','固定支承',c.faces)}
        ${pick('load_face','加载面',c.faces)}${material}
        <p class="s-hint">全局坐标系。合力按加载面面积分配。</p>
        ${vector('force','合力','N')}${tick('reviewed','已核对连接器、支承与载荷')}
        </fieldset><div class="s-foot">
          <button type="button" class="s-btn" data-reset>恢复本次打开时的值</button>
          <button type="submit" class="s-btn primary" data-apply-joint disabled>应用</button>
        </div></div></div>
        <button type="button" class="primary" data-check-joint disabled>预检查</button>
      </form>`
      const form=editor.querySelector('form')
      const field=k=>form.elements.namedItem(k),num=k=>field(k).valueAsNumber
      const apply=form.querySelector('[data-apply-joint]'),accept=form.querySelector('[data-accept]')
      const check=form.querySelector('[data-check-joint]'),reviewed=field('reviewed')
      const group=form.querySelector('fieldset')
      reviewed.dataset.reviewed=''
      const live=()=>alive() && form.isConnected
      let baseline=structuredClone(prior),current=null
      form.querySelectorAll('[data-preview]').forEach((b,i)=>b.onclick=()=>show(connectedFaces(active[i])))
      form.querySelector('[data-reset]').onclick=()=>{
        drafts.delete(v)
        review(c,index)
      }
      bindEditor(form,()=>{drafts.delete(v);show([]);render()})
      bindFaces(form,show)
      form.oninput=event=>{
        error.textContent=''
        current=null
        drafts.set(v,{c,index,items,baseline,values:draftValues(form)})
        if (event.target!==reviewed) reviewed.checked=false
        check.disabled=true
        accept.disabled=apply.disabled=!reviewed.checked
      }
      const spec=conditions=>({...conditions,connectors:items,confirmed:true})
      form.onsubmit=async event=>{
        event.preventDefault()
        if (apply.disabled||!reviewed.checked||!live()) return
        group.disabled=accept.disabled=apply.disabled=true
        error.textContent=''
        try {
          checkVersion(items)
          const conditions={mesh_id:v.mesh_id,candidate_sha256:c.candidate_sha256,
            support_face:ground?null:Number(field('support_face').value),load_face:Number(field('load_face').value),
            young_mpa:num('young_mpa'),poisson:num('poisson'),force_n:axes.map(k=>num('force_'+k))}
          await validateSettings(view,'joint',spec(conditions))
          if (!live()) return
          checkVersion(items)
          if (!same(v.joint,baseline)) throw Error('条件已变化，请重新检查。')
          if (savedContact(v) && !await confirmCondition(view,v,form,
              '以连接器静力替换当前网格的接触工况？已冻结的作业不受影响。')) return
          checkVersion(items)
          for (const key of contactKinds) delete v[key]
          v.joint=structuredClone(conditions)
          current=baseline=conditions
          drafts.delete(v)
          view.save()
          check.disabled=false
          view.toast('已应用连接器静力条件，请预检查')
        } catch(e) {error.textContent=e.message}
        finally {group.disabled=false;accept.disabled=apply.disabled=!!current}
      }
      check.onclick=async()=>{
        if (!live()||!current||check.disabled) return
        const request=spec(current)
        const requireCurrent=()=>{
          checkVersion(items)
          if (!live()||!same(v.joint,current)||!same(request,spec(v.joint))) throw Error('条件已更新，请重新检查。')
        }
        check.disabled=group.disabled=true
        error.textContent=''
        try {
          requireCurrent()
          if (!await view.session.flush()) throw Error('设置保存失败，请重试。')
          requireCurrent()
          const model=await tickets.mechanics('joint','/preflight',request)
          if (!live()) return
          requireCurrent()
          verifyFrozen('joint',v,c,request,model)
          tickets.confirmMechanics('joint',model,requireCurrent)
        } catch(e) {error.textContent=e.message}
        finally {check.disabled=group.disabled=false}
      }
      show(connectedFaces(active[index]))
      editor.scrollIntoView({block:'start'})
    }

    const prior=drafts.get(v)
    if (prior && same(prior.items,items) && same(prior.baseline,v.joint) && matched(prior.c,v))
      review(prior.c,prior.index,prior.values)
  }
  connectors.addEventListener('connectors-changed',()=>{drafts.delete(v);render()})
  render()
}
