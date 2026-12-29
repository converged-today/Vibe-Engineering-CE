import {pairsOf} from './mechanics-results.js'
import {confirmCondition} from './condition-dialog.js'
import {activeConnectors,advanced,checkConnectors,contactKinds,hasPreload,same,savedContact,validateSettings,verifyFrozen,withReview} from './mechanics-state.js'
import {axes,bindEditor,bindFaces,draftValues,fields,fmt} from './mechanics-fields.js'

// 同一网格因窄屏、分屏重挂载时只恢复编辑值。面复核和运行确认留在原视图。
const drafts=new WeakMap()
const gapText=p=>fmt(p.gap_mm)+(p.max_gap_mm==null?'':' 至 '+fmt(p.max_gap_mm))
const preloadSummary=(view,connectors)=>activeConnectors({connectors}).map(c=>
  `<p class="s-hint">${view.esc(c.name)} · ${view.esc(c.behavior)}${c.preload?' · 预紧力 '+fmt(c.force)+' N':''}</p>`).join('')
export const discardMechanics=v=>drafts.delete(v)
export function resumeMechanics(ctx,mode) {
  const v=ctx.version,d=drafts.get(v)
  if (!mode || !d || !ctx.matched(d.c,v) || !same(d.baseline,v[d.kind])) return
  mode.value=d.kind
  review(ctx,d.kind,d.c,d.saved,0,d.fields)
}
export const selectedKind=v=>v.solids===2 && hasPreload(v)?'clamp':savedContact(v)||(v.solids>2?'assembly':'contact')
const description={
  gap:'核对非匹配曲面的离散间隙。指定一个固定面和一个加载面的 XYZ 位移，逐增量查看闭合与传力。',
  clamp:'先在连接器中设置螺栓预紧，再复核接触面。第一步预紧，第二步锁定调节量并施加合力。',
  contact:'沿 Z 方向整面相贴的两个同尺寸矩形块。使用无摩擦面接触。',
  spatial:'复核曲面或多方向接触。选择支承和加载面，按全局 XYZ 分量设置合力或位移。',
  multifriction:'同尺寸矩形块沿 Z 整面贴合。逐对设置库仑摩擦参数，共同压紧后沿 X 移动。',
  assembly:'平面贴合 · 无摩擦压紧。按局部轴向加载，每个实体用两点导向。',
  friction:'同尺寸矩形双块沿 Z 整面贴合。先压紧，再沿 X 移动。',
}
export function contactHint(v,kind) {
  return `<p class="ve-sub">${description[kind]}</p>`+(v[kind]?
    `<p>已存 ${pairsOf(v[kind]).length} 对接触，运行前请重新核对。</p>`:
    savedContact(v)?'<p class="ve-note">应用当前工况将替换此版本已存的接触和边界条件。</p>':'')
}
export async function replaceContact(view,v,kind,current,alert,form) {
  try {checkConnectors(v,kind)} catch(error) {alert.textContent=error.message;return false}
  const old=savedContact(v)||(v.joint?'joint':null)
  if (old && old!==kind && !await confirmCondition(view,v,form,
      '替换此网格版本已应用的接触和边界条件？已冻结的作业不受影响。')) return false
  for (const key of [...contactKinds,'joint']) delete v[key]
  v[kind]=structuredClone(current)
  return true
}

export async function inspectMechanics(ctx,kind) {
  const {view,el,version:v,mesh,mounted,matched}=ctx
  if (advanced.includes(kind)) checkConnectors(v,kind)
  const connectors=kind==='clamp'?structuredClone(v.connectors):null
  const c=await view.tickets.mechanics(kind,'/candidates',{mesh_id:v.mesh_id})
  if (!mounted(el,v,view)) return
  if (connectors && !same(connectors,v.connectors)) throw Error('连接器已改变，请重新检测。')
  const pairs=pairsOf(c)
  const validFace=(id,body)=>mesh.faces.some(f=>f.id===id && (!body || f.body===body))
  if (!matched(c,v) || (['spatial','gap','clamp'].includes(kind) && (!c.faces?.length || c.faces.some(f=>!validFace(f.face,f.body)))) || !validFace(c.support_face) || !validFace(c.load_face) || !pairs.length ||
      pairs.some(p=>!validFace(p.master_face,p.master_body)||!validFace(p.slave_face,p.slave_body)||p.master_body===p.slave_body))
    throw Error('候选与当前版本的实体或面映射不符。')
  const prior=v[kind]
  const valid=prior?.mesh_id===v.mesh_id && prior.candidate_sha256===c.candidate_sha256
  const saved=valid?{...prior}:null
  if (saved && (kind==='spatial'||kind==='gap')) axes.forEach((k,i)=>{saved['vector_'+k]=saved.vector[i]})
  if (saved && kind==='clamp') axes.forEach((k,i)=>{saved['vector_'+k]=saved.force_n[i]})
  if (saved && kind==='multifriction') pairs.forEach((p,i)=>{
    const original=saved.pairs.find(q=>q.master_face===p.master_face && q.slave_face===p.slave_face)
    for (const key of ['use_friction','mu','t_penalty_n_mm3']) saved[key+i]=original?.[key]
  })
  const bodies=c.bodies||[c.master_body,c.slave_body]
  if (bodies.length!==v.solids) throw Error('参与体数量不匹配。')
  view.modal('模型检查 · 接触与装配',`
    <p>参与体 ${v.solids} 个。已有接触 ${saved?pairs.length:0} 对。</p>
    ${bodies.map(b=>`<div class="ve-job">实体 ${b}<div class="ve-fill"></div>${saved?'材料 1 份 · 待复核':'材料 0 份 · 需设置'}</div>`).join('')}
    ${connectors?`<h4>连接器</h4>${preloadSummary(view,connectors)}`:''}
    <h4>接触候选</h4>
    ${pairs.map((p,i)=>`<div class="ve-row"><b>实体 ${p.master_body} → 实体 ${p.slave_body}</b>
      <span class="ve-sub">面 ${p.master_face} / ${p.slave_face}</span><div class="ve-fill"></div>
      <button class="btn" data-ce="contact${i}">${saved?'查看接触':'复核候选'}${view.ico('arrow-right')}</button></div>
      <p>间隙 ${gapText(p)} mm　${p.curved?'曲面':p.partial?'局部贴合':'贴合'} ${fmt(p.area_mm2)} mm²　${p.facets?fmt(p.facets)+' 个三角面':'法向点积 '+fmt(p.normal_dot)}</p>`).join('')}
    <p class="ve-note">检测只提出配对。请逐对查看主面和从面，核对材料、支承与载荷。</p>
    <div class="ve-act">${view.button('close','取消','','btn')}</div>`,body=>{
      body.querySelectorAll('[data-ce]').forEach((btn,i)=>btn.onclick=()=>{
        view.close()
        if (mounted(el,v,view)) review(ctx,kind,c,saved,i)
      })
    },520)
}

function review(ctx,kind,c,saved,index,values=saved) {
  const {view,el,version:v,inspect,editor,alert,show,reset,mounted,matched}=ctx
  const assembly=kind==='assembly',spatial=kind==='spatial',multi=kind==='multifriction',pairs=pairsOf(c)
  const friction=multi||kind==='friction',strong=advanced.includes(kind)
  const clamp=kind==='clamp',gap=kind==='gap',customFaces=spatial||gap||clamp
  const connectors=clamp?structuredClone(v.connectors):null
  const guard=()=>{
    checkConnectors(v,kind)
    if (clamp && (!same(v.connectors,connectors)||el.querySelector('[data-connectors] .s-editor')))
      throw Error('连接器有改动，请先应用或取消草稿并重新检测。')
  }
  const request=settings=>clamp?{...withReview(settings),connectors}:withReview(settings)
  inspect.disabled=true
  const {input,method,select,tick,pick,vector,material}=fields(view,values)
  const tangential=i=>`${tick('use_friction'+i,'此对使用摩擦',true)}
    <div data-tangential="${i}">${method('切向解法','罚函数法')}
    ${input('t_penalty_n_mm3'+i,'切向罚系数 · N/mm³','min="0"',100000)}
    ${input('mu'+i,'库仑摩擦系数','min="0.01" max="1"',0.1)}</div>`
  const face=(role,title,body,id)=>`<button type="button" class="s-btn" data-side="${role}" aria-pressed="false">
    ${title}　实体 ${body} · 面 ${id}</button>`
  editor.innerHTML=`<form class="vm-settings st27 vm-faces vm-mechanics">
    <div class="s-area"><div class="s-editor">
    <div class="s-eh"><b>${!friction?'物理接触对':'物理接触设置'}</b>
      <button type="submit" class="s-btn primary" data-accept disabled aria-label="应用设置">${view.ico('check')}</button>
      <button type="button" class="s-btn" data-cancel aria-label="放弃编辑并关闭">${view.ico('x')}</button></div>
    <fieldset class="s-scroll"><div class="s-path">接触　/　${!friction?'Physical contact':'Physical contacts'}</div>
    ${!friction?'':`<h4>切向行为</h4>${tick('friction','启用库仑摩擦',true)}
      ${method('摩擦求解','牛顿法','data-friction-method')}<h4>物理接触对</h4>`}
    <p class="s-hint">面对面 · ${!friction?'无摩擦':'库仑摩擦'}。请逐对核对主从面。</p>
    ${pairs.map((p,i)=>`<section data-interface="${i}">
      <div class="s-pick"><div>接触对 ${i+1} · ${p.curved?'曲面 · ':''} ${fmt(p.area_mm2)} mm²</div>
      <div class="s-chips"><div>${face('master','主面',p.master_body,p.master_face)}</div>
        <div>${face('slave','从面',p.slave_body,p.slave_face)}</div></div></div>
      ${gap?`<p class="s-hint">离散间隙 ${gapText(p)} mm · 主面 ${fmt(p.master_facets)} 片 · 从面 ${fmt(p.slave_facets)} 片</p>`:''}
    ${multi?tangential(i):''}
      ${tick('pair'+i,'已核对该接触对')}</section>`).join('')}
    <button type="button" class="s-btn mini" data-all>显示全部</button>
    <p class="s-hint" data-review>请分别点击主面和从面核对参与体。</p>
    <h4>法向接触</h4>${method('法向解法','罚函数法')}
    ${kind==='friction'?tangential(''):''}
    <h4>边界条件</h4>
    ${clamp?`<h4>连接器</h4>${preloadSummary(view,connectors)}`:''}
    ${customFaces?`${pick('support_face','固定支承',c.faces)}${pick('load_face','加载面',c.faces)}
      <p class="s-hint">建议支承面 ${c.support_face}、加载面 ${c.load_face}。固定支承约束 XYZ，不附加导向。</p>`:`
    <button class="s-btn mini" type="button" data-highlight="support">面 ${c.support_face} · 固定 ${assembly?'局部 Uz':'XYZ'}</button>
    <button class="s-btn mini" type="button" data-highlight="load">面 ${c.load_face} · ${assembly?'沿局部 −Z 加载':'固定 Uy · 压紧后沿 X 移动'}</button>`}
    ${assembly?`<p>局部 +Z　${c.axis.map(fmt).join(' / ')}</p>
      <details><summary>每体两点导向 · Ux Uy / Uy</summary>
        ${c.guides.map(g=>`<p>实体 ${g.body} · 节点 ${g.xy_node} / ${g.y_node}</p>`).join('')}</details>`:''}
    ${material}
    ${spatial?`${select('mode','加载方式',[['displacement','位移'],['force','合力']])}
      <p class="s-hint">全局坐标系，三个分量均须明确填写。</p>
      <div data-vector>${vector('vector',values?.mode==='force'?'合力':'位移',values?.mode==='force'?'N':'mm')}</div>`:
      clamp?`<p class="s-hint">先预紧并锁定调节量，再沿全局坐标施加合力。</p>${vector('vector','合力','N')}`:
      gap?`<p class="s-hint">全局坐标系。三个分量均为规定位移，零分量也会受约束。</p>${vector('vector','位移','mm')}`:
      assembly?input('force_n','压紧合力 · N','min="0"'):input('compression_mm','压紧量 · mm','min="0"')+input('tangential_mm','切向位移 · mm')}
    ${tick('reviewed','已核对全部接触、支承与载荷')}
    </fieldset>
    <div class="s-foot"><button type="button" class="s-btn" data-reset>恢复本次打开时的值</button>
      <button type="submit" class="s-btn primary" data-apply-contact disabled>应用</button></div>
    </div></div>
    <button type="button" class="primary" data-check-contact disabled>预检查</button></form>`
  const form=editor.querySelector('form')
  const q=key=>form.querySelector(key)
  const field=name=>form.elements.namedItem(name)
  const num=name=>field(name).valueAsNumber
  const apply=q('[data-apply-contact]'),check=q('[data-check-contact]')
  const sections=[...form.querySelectorAll('[data-interface]')]
  const accept=q('[data-accept]')
  q('[data-reset]').onclick=()=>{
    drafts.delete(v)
    review(ctx,kind,c,saved,index)
  }
  bindEditor(form,reset)
  if (customFaces) bindFaces(form,show)
  const reviewed=field('reviewed')
  reviewed.dataset.reviewed=''
  const alive=()=>form.isConnected && mounted(el,v,view)
  let current=null
  function focus(i) {
    const p=pairs[i]
    show([p.master_face],[p.slave_face])
    form.querySelectorAll('[data-side]').forEach(b=>b.setAttribute('aria-pressed','false'))
  }
  sections.forEach((section,i)=>{
    const p=pairs[i],seen=new Set(),pair=field('pair'+i)
    pair.disabled=true
    section.querySelectorAll('[data-side]').forEach(btn=>btn.onclick=()=>{
      const side=btn.dataset.side,id=p[side+'_face'],body=p[side+'_body']
      show(side==='master'?[id]:[],side==='slave'?[id]:[],body)
      form.querySelectorAll('[data-side]').forEach(b=>b.setAttribute('aria-pressed',String(b===btn)))
      seen.add(side)
      pair.disabled=seen.size!==2
      q('[data-review]').textContent=`接触对 ${i+1} · 单独显示实体 ${body} · 已查看 ${seen.size}/2`
    })
  })
  q('[data-all]').onclick=()=>{
    show([...new Set(pairs.map(p=>p.master_face))],[...new Set(pairs.map(p=>p.slave_face))])
    form.querySelectorAll('[data-side]').forEach(b=>b.setAttribute('aria-pressed','false'))
    q('[data-review]').textContent=`全部实体 · ${pairs.length} 对接触`
  }
  if (!customFaces) for (const role of ['support','load']) q('[data-highlight='+role+']').onclick=()=>show([c[role+'_face']])
  const frictionKeys=multi?pairs.map((_,i)=>i):friction?['']:[]
  const valid=()=>sections.every((_,i)=>field('pair'+i).checked) && (!friction ||
    field('friction').checked && frictionKeys.every(i=>field('use_friction'+i).checked))
  reviewed.disabled=true
  let baseline=structuredClone(v[kind])
  const toggle=()=>{
    if (!friction) return
    q('[data-friction-method]').hidden=!field('friction').checked
    for (const i of frictionKeys) q('[data-tangential="'+i+'"]').hidden=!field('use_friction'+i).checked
  }
  form.oninput=event=>{
    if (spatial && event.target===field('mode')) {
      const force=field('mode').value==='force'
      q('[data-vector]').innerHTML=fields(view,{}).vector('vector',force?'合力':'位移',force?'N':'mm')
    }
    drafts.set(v,{kind,c,saved,baseline,fields:draftValues(form)})
    current=null
    alert.textContent=''
    toggle()
    if (event.target!==reviewed) reviewed.checked=false
    check.disabled=true
    reviewed.disabled=!valid()
    accept.disabled=apply.disabled=reviewed.disabled||!reviewed.checked
  }
  const pairInputs=i=>({use_friction:true,mu:num('mu'+i),t_penalty_n_mm3:num('t_penalty_n_mm3'+i)})
  const build=()=>{
    const {mesh_id,candidate_sha256,support_face,load_face,master_face,slave_face}=c
    const young_mpa=num('young_mpa'),poisson=num('poisson')
    const settings={mesh_id,candidate_sha256,support_face,load_face,young_mpa,poisson}
    if (assembly||strong) settings.pairs=pairs.map(({master_face,slave_face},i)=>({
      master_face,slave_face,...(multi?pairInputs(i):{})
    }))
    if (customFaces) {
      const components=axes.map(k=>num('vector_'+k))
      return {...settings,support_face:Number(field('support_face').value),load_face:Number(field('load_face').value),
        ...(spatial?{mode:field('mode').value}:{}),[clamp?'force_n':'vector']:components}
    }
    if (assembly) {
      if (!(num('force_n')>0)) throw Error('请用正数指定压紧合力。')
      return {...settings,guide:'two-point',force_n:num('force_n')}
    }
    const h=c.height_mm,d=num('compression_mm'),x=num('tangential_mm'),width=ctx.mesh.bounds[3]-ctx.mesh.bounds[0]
    if (!multi) {
      const t=num('t_penalty_n_mm3')
      if (!(t>=.01*(young_mpa/h) && t<=100*(young_mpa/h) && d>=1e-6*h && d<=.001*h &&
          Math.abs(x)>=.01*d && Math.abs(x)<=.001*Math.min(h,width)))
        throw Error('请核对切向罚系数（0.01 至 100 倍 E/h）、压紧量（高度的 1e−6 至 0.001）与切向位移。')
      Object.assign(settings,{master_face,slave_face,...pairInputs('')})
    }
    return {...settings,friction:true,compression_mm:d,tangential_mm:x}
  }
  form.onsubmit=async event=>{
    event.preventDefault()
    if (apply.disabled||!reviewed.checked||!valid()||!alive()) return
    accept.disabled=apply.disabled=q('fieldset').disabled=true
    try {
      guard()
      const settings=build()
      if (strong) await validateSettings(view,kind,request(settings))
      if (!alive()) return
      guard()
      if (!same(baseline,v[kind])) throw Error('已应用的设置发生变化，请重新检测。')
      if (!await replaceContact(view,v,kind,settings,alert,form)) return
      el.querySelector('[data-clear-contact]').hidden=false
      drafts.delete(v)
      current=baseline=settings
      view.save()
      check.disabled=false
      q('[data-all]').click()
      view.toast('已应用接触和边界条件，请预检查')
    } catch(error) {alert.textContent=error.message}
    finally {q('fieldset').disabled=false;accept.disabled=apply.disabled=!!current}
  }
  check.onclick=async()=>{
    if (!alive()||!current||check.disabled) return
    const spec=request(current)
    const requireCurrent=()=>{
      guard()
      if (!alive() || !same(current,v[kind]) || !same(spec,request(v[kind]))) throw Error('设置已更新，请重新复核。')
    }
    check.disabled=accept.disabled=apply.disabled=q('fieldset').disabled=true
    alert.textContent=''
    try {
      requireCurrent()
      if (!await view.session.flush()) throw Error('保存设置失败，请重试。')
      requireCurrent()
      const model=await view.tickets.mechanics(kind,'/preflight',spec)
      if (!alive()) return
      requireCurrent()
      verifyFrozen(kind,v,c,spec,model)
      view.tickets.confirmMechanics(kind,model,requireCurrent)
    } catch(error) {alert.textContent=error.message}
    finally {check.disabled=q('fieldset').disabled=false}
  }
  toggle()
  focus(index)
  ;(index?sections[index]:editor).scrollIntoView({block:'start'})
}
