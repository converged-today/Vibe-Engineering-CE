import {fmt} from './mechanics-fields.js'
import {loadName,valueOfLoad} from './statics-conditions.js'
import {assigned} from './statics-materials.js'
import {curveRows} from './statics-material-editor.js'
import {readField,contour,components,unit} from './statics-field.js'
import {header,mountViewport,watchMount} from './statics-viewport.js'
import {staticComparison} from './statics-comparison.js'
import {attachRun,staticParent,staticQuestion,staticText} from './statics-report.js'
import {exportPdf} from './document-values.js'

const labels=['总位移','X 位移','Y 位移','Z 位移','等效应力','XX 应力','YY 应力','ZZ 应力','XY 剪应力','YZ 剪应力','ZX 剪应力']
const memories=new WeakMap()
const tabs={geometry:'几何输入',setup:'前处理',mesh:'网格与选区',solve:'求解与来源',result:'结果记录'}
const round=v=>String(+v.toPrecision(8))
const xyz=v=>v.map(round).join(' / ')
function download(name,content,type) {
  const a=document.createElement('a'),url=URL.createObjectURL(new Blob([content],{type}))
  a.href=url
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),3000)
}

export function mountStaticResult(view,el,job,f) {
  el.innerHTML=`<div class="vs-compare">
    <div class="vs-compare-bar" hidden>
      <select data-compare-run aria-label="第二次运行" disabled></select>
      <label><input type="checkbox" data-sync-camera checked disabled>同步相机</label>
      <button class="btn" data-close-compare>退出对比</button>
      <span role="status" data-compare-status></span>
    </div>
    <div class="vs-pair"><div data-static-side="left"></div><div data-static-side="right" hidden></div></div>
  </div>`
  const root=el.firstElementChild,q=k=>root.querySelector(k)
  const bar=q('.vs-compare-bar'),select=q('[data-compare-run]'),sync=q('[data-sync-camera]')
  const right=q('[data-static-side=right]'),status=q('[data-compare-status]')
  let secondary,pair,disposed=false,sequence=0
  const left=mountRun(view,q('[data-static-side=left]'),job,f,camera=>{
    if(sync.checked)secondary?.viewport.setCamera(camera)
  })
  const head=q('.ce-top')
  head.insertAdjacentHTML('beforeend','<button data-compare-statics class="ce-version">双视口</button>')
  const open=q('[data-compare-statics]')
  const visible=()=>!disposed&&root.isConnected&&!bar.hidden
  function clear(){
    sequence++
    secondary?.dispose()
    secondary=null
    right.replaceChildren()
    right.hidden=true
    sync.disabled=true
  }
  function align(){
    if(sync.checked)secondary?.viewport.setCamera(left.viewport.getCamera())
    if(secondary)status.textContent='工况 '+pair.scope.caseId+' · M'+(pair.scope.index+1)+' · '+
      (sync.checked?'相机已同步':'相机独立')+' · 两侧各自适配变形和图例范围，场、剖面与探针独立。'
  }
  sync.onchange=align
  q('[data-close-compare]').onclick=()=>{
    clear()
    pair=null
    bar.hidden=true
    open.hidden=false
    open.focus()
  }
  open.onclick=async()=>{
    open.hidden=true
    bar.hidden=false
    status.textContent='核对原工况与运行来源…'
    select.disabled=true
    select.replaceChildren(new Option('选择第二次运行',''))
    const token=++sequence
    const current=()=>visible()&&sequence===token
    try{
      const catalog=await staticComparison(view,job,visible)
      if(!current())return
      pair=catalog
      for(const item of pair.choices)select.add(new Option(item.run_id+' · '+(item.finished_at||item.ticket_id),item.run_id))
      select.disabled=!pair.choices.length
      status.textContent=select.disabled?'没有其他可核对的同工况、同输入运行。':
        '工况 '+pair.scope.caseId+' · M'+(pair.scope.index+1)+' · 仅并排查看，各自保留图例范围。'
      if(!select.disabled)select.focus()
    }catch(error){if(current())status.textContent=error.message}
  }
  select.onchange=async()=>{
    clear()
    const token=sequence,current=()=>visible()&&sequence===token
    status.textContent=''
    if(!select.value)return
    status.textContent='核验所选票据、冻结输入与原始场…'
    try{
      const result=await pair.read(select.value)
      if(!current())return
      right.hidden=false
      secondary=mountRun(view,right,result.job,result.field,camera=>{
        if(sync.checked&&current())left.viewport.setCamera(camera)
      })
      sync.disabled=false
      align()
    }catch(error){
      if(!current())return
      clear()
      select.value=''
      status.textContent=error.message
    }
  }
  return watchMount(root,()=>{
    disposed=true
    clear()
    left.dispose()
  })
}

function mountRun(view,el,job,f,onCamera) {
  const {valuesOf,bounds,frame}=readField(job,f)
  const originalBounds=[...bounds],originalScale=frame.scale
  const {esc,ico}=view,{model:m,results:r}=job,s=m.settings
  const owner=view.s, session=view.session
  const parent=staticParent(owner?.nodes,m),design=parent?.parametricRevision
  const kv=(k,v)=>`<div class="ce-row"><span>${esc(k)}</span><span class="vs-value">${esc(v)}</span></div>`
  const id=JSON.stringify([view.session.workspace,view.session.projectId,view.sys?.(),job.job_id,
    job.ticket_id,job.run_id,job.input_sha256,f.frd_sha256]),history=memories.get(view.session)??new Map()
  memories.set(view.session,history)
  const state=structuredClone(history.get(id)??{key:'U',factor:1,shape:'original',row:null})
  const btn=(action,title,icon)=>`<button class="btn" data-action="${action}">${ico(icon)}${title}</button>`
  const source=`<article data-source>${[
    ['作业号',job.job_id],['运行号',job.run_id],['票据',job.ticket_id],['请求号',job.request_id],['求解器','CalculiX 2.24'],
    ['求解器 SHA-256',job.solver_sha256],['冻结模型',m.model_id],['网格版本',m.mesh_id],
    ['网格 SHA-256',m.mesh_sha256],['面映射 SHA-256',m.topology_sha256],['候选 SHA-256',m.candidate_sha256],
    ['输入 SHA-256',job.input_sha256],['mod.frd SHA-256',r.frd_sha256],['mod.dat SHA-256',job.outputs_sha256['mod.dat']]
  ].map(([k,v])=>kv(k,v??'未附')).join('')}</article>`
  const summary=`<article>${kv('加载 XYZ · N',xyz(r.applied_n))}${kv('反力 XYZ · N',xyz(r.reaction_n))}
    ${kv('平衡误差',round(r.balance_error*100)+' %')}${kv('应变能',round(r.strain_energy_j)+' J')}
    ${kv('最大位移',round(r.max_displacement_mm)+' mm · N'+r.max_displacement_node)}
    ${kv('Mises 峰值',round(r.max_mises_mpa)+' MPa · N'+r.max_mises_node)}</article>`
  const materialSnapshot=s.materials?`${s.temperature_c!==undefined?kv('统一温度',s.temperature_c+' °C'):''}
    ${s.gravity?kv('重力加速度',s.gravity.acceleration_m_s2+' m/s²')+kv('全局方向',s.gravity.direction.join(' / ')):''}
    ${m.resolved_materials.map(r=>{
      const material=assigned(s,r.body)
      const fixed=m.faces.filter(f=>f.body===r.body && s.support_faces.includes(f.id))
      return `<section data-resolved="${r.body}"><h4>实体 ${r.body} · ${esc(material.name)}</h4>
        ${kv('来源',material.source)}${kv('弹性模量 E',r.young_mpa+' MPa')}${kv('泊松比 ν',r.poisson)}
        ${r.density_kg_m3!==undefined?kv('密度 ρ',r.density_kg_m3+' kg/m³'):''}
        ${kv('网格体积',round(r.volume_mm3)+' mm³') }${kv('固定 XYZ',fixed.map(f=>'F'+f.id).join('、'))}
        ${s.gravity?kv('重力 XYZ · N',xyz(r.gravity_n)):''}
        ${material.curve?`<details><summary>材料温度表 · 线性插值</summary>${curveRows(material,esc)}</details>`:''}</section>`
    }).join('')}`:kv('弹性模量 E',s.young_mpa+' MPa')+kv('泊松比 ν',s.poisson)+kv('固定 XYZ',s.support_faces.map(i=>'F'+i).join('、'))
  const views={
    geometry:`<article>${kv('参与体','STEP · '+m.bodies.map(b=>'实体 '+b).join('、'))}${kv('包围盒 · mm',xyz(bounds.slice(3).map((x,i)=>x-bounds[i])))}
      ${kv('网格版本',m.mesh_id)}</article><p>使用本次冻结网格的节点与表面。切换原形可查初始形状。</p>`,
    setup:`<article>${kv('材料','各向同性线弹性')}${materialSnapshot}
      ${s.loads.map((l,i)=>kv((i+1)+' · '+loadName(l),l.faces.map(id=>'F'+id).join('、')+' · '+valueOfLoad(l))).join('')}
      </article><p>合力按全局 XYZ 分量显示，正压力指向面内。仅显示本次运行的冻结条件。</p>`,
    mesh:`<article>${kv('单元',m.element_type)}${kv('节点 / 单元',m.nodes+' / '+m.elements)}
      ${kv('固定节点',m.support_nodes)}${kv('约束自由度',m.constrained_dofs)}${kv('加载节点',m.loaded_nodes)}
      ${m.faces.map(face=>kv('实体 '+face.body+' · F'+face.id,face.node_count+' 节点 · '+face.side_count+' 侧 · '+fmt(face.area_mm2)+' mm²')).join('')}</article>`,
    solve:summary,
  }
  el.innerHTML=`<section class="ce-shell vs-result">${header(view,job.run_id,'输入快照 · 只读','CalculiX 2.24',true)}
    <div class="ce-results"><aside class="ce-post-inner"><h4 data-tab-title></h4>
      <div class="vs-run">${esc(job.run_id)}<br>静力 · 步 1 · 增量 1 · 全局 XYZ</div>
      <div data-history></div>
      <div data-detail>
      <div class="vs-peak"></div><h4>三维视图</h4>
      <select name="field" aria-label="场与分量">${components.map((k,i)=>`<option value="${k}">${k} · ${labels[i]}（${unit(k)}）</option>`).join('')}</select>
      <div class="ce-row"><select name="shape" aria-label="显示形状"><option value="original">原形</option><option value="deformed">变形</option></select>
      <label>倍率<input aria-label="变形倍率" type="number" name="scale" step="any" min="0"></label></div>
      <div class="ce-row">${btn('auto','自动倍率','maximize')}${btn('actual','真实倍率','move-3d')}</div>
      <p>位移来自 FRD。应力为外推后节点平均值，Mises 由平均张量计算。剖面按显示坐标线性插值。</p>
      <h4>节点探针</h4><div class="ce-row">
      <input name="node" type="number" aria-label="节点号" placeholder="节点号 1–${f.nodes}" min="1" max="${f.nodes}">
      <button data-probe class="primary">读取</button></div>
      <div class="ce-row">${btn('min','最小值','arrow-down')}${btn('max','最大值','arrow-up')}</div>
      <div data-probe-value role="status"></div><div class="vs-probe-help">点击表面吸附至最近可见侧节点。截面吸附至相交棱边的保留端节点。坐标取自原形。</div>
      <details><summary>反力与能量</summary>${summary}</details></div>
      <details data-origin><summary>结果来源</summary>${source}</details>
      <div class="ce-row">${btn('snapshot','输入快照','file')}${btn('csv','导出 CSV','download')}</div>
      <div class="ce-row">
        ${session.hasDocumentPdf?btn('pdf','计算报告','file-text'):''}
        ${session.hasAssistant?btn('question','准备解读','message-square'):''}
      </div>
      ${parent && !parent.standalone && !view.isExample?.() && !owner.nodes.some(n=>n.staticRecord?.job===job.job_id)
        ?btn('attach-run','在 Flow 关联本次运行','workflow'):''}
      <div class="vs-alert" role="alert"></div></aside>
      <div class="ds st27"><div class="s-area"><section class="s-canvas"></section></div></div></div></section>`
  const host=el.firstElementChild,q=k=>host.querySelector(k),stage=q('.s-canvas')
  const field=q('[name=field]'),shape=q('[name=shape]'),scale=q('[name=scale]'),node=q('[name=node]')
  const message=q('[role=alert]'),probe=q('[data-probe-value]')
  field.value=state.key
  shape.value=state.shape
  scale.value=state.factor
  let data,values,clip
  function pick(t,pointer,project) {
    const [x,y]=pointer
    const rows=new Set(data.triangles[t].flatMap(i=>data.sources.get(i)??[i]))
    let best=Infinity,next
    for (const i of rows) {
      if (excluded(i)) continue
      const [a,b]=project(i),dist=Math.hypot(x-a,y-b)
      if (dist<best) {best=dist;next=i}
    }
    if (next!==undefined) selectNode(next)
    else message.textContent='剖切面附近未找到可读节点。'
  }
  function excluded(i) {
    return clip && (data.points[i][clip.axis+1]-clip.at)*clip.sign>1e-8/frame.scale
  }
  function overlay(project) {
    const mark=q('.vs-mark')
    if (!mark || state.row==null || !data) return
    const [x,y]=project(state.row)
    mark.hidden=!!excluded(state.row)
    mark.style.left=x+'px'
    mark.style.top=y+'px'
  }
  const viewport=mountViewport(view,stage,state,{result:true,frame,bounds,overlay,pick,onCamera,
    section:plane=>{clip=plane;plot()}})
  stage.insertAdjacentHTML('beforeend',`<div class="vs-legend" data-legend></div><span class="vs-mark" hidden></span>`)
  function selectNode(row) {
    const marker=q('.vs-mark')
    if (row==null) {
      probe.textContent='请拾取节点或输入节点号。'
      marker.hidden=true
      return
    }
    if (!Number.isInteger(row) || row<0 || row>=f.nodes) {
      message.textContent='节点号超出当前网格，未读取。'
      state.row=null
      selectNode(null)
      return
    }
    message.textContent=''
    state.row=row
    node.value=row+1
    const label='N'+(row+1)+' · '+state.key+' = '+values[row]+' '+unit(state.key)
    marker.textContent='N'+(row+1)
    probe.innerHTML=`<b title="${label}">N${row+1} · ${state.key} = ${fmt(values[row])} ${unit(state.key)}</b><article>
      ${kv('原形 XYZ · mm',xyz(f.points[row].slice(1)))}
      ${kv('U · mm',xyz(f.displacement_mm[row]))}${kv('Mises · MPa',fmt(f.mises_mpa[row]))}
      <details><summary>探针原值与分量</summary><strong data-probe-raw>${label}</strong>
      ${kv('U · mm',Math.hypot(...f.displacement_mm[row]))}${kv('Mises · MPa',f.mises_mpa[row])}
      ${[...f.displacement_mm[row],...f.stress_mpa[row]].map((v,i)=>
        kv(i<3?components[1+i]+' · mm':components[2+i]+' · MPa',v)).join('')}</details>
      ${excluded(row)?'<p>此节点位于剖切移除的一侧。</p>':''}</article>`
    overlay(viewport.project)
  }
  function plot() {
    values=valuesOf(state.key)
    const factor=state.shape==='original'?0:state.factor
    data=contour(f,frame,values,factor,clip)
    viewport.update(data)
    const {min,max,uniform}=data
    const extreme=Math.abs(min)>Math.abs(max)?min:max
    q('.vs-peak').innerHTML=`${fmt(extreme)} ${unit(state.key)} <small>${state.key} · 绝对值最大处</small>`
    const legend=q('[data-legend]')
    host.classList.toggle('vs-uniform',uniform)
    legend.innerHTML=`<b>${state.key} · ${unit(state.key)}</b>　${factor?'变形 × '+fmt(factor):'原形'}
      <div class="mv-ramp"></div>`+(uniform?
      `<div>近似均匀 · 约 ${fmt((min+max)/2)} ${unit(state.key)}</div><small>${min===max?'节点值一致':'跨度小于 FRD 输出末位，未放大显示'}</small>`:
      `<div class="mv-ticks"><span>${round(min)}</span><span>${round((min+max)/2)}</span><span>${round(max)}</span></div>`)
    legend.title=`全体节点 · 最小 ${min} · 最大 ${max}`
    const label=`静力云图 · ${state.key} · ${unit(state.key)}`
    q('.vs-render').setAttribute('aria-label',label)
    q('canvas')?.setAttribute('aria-label',label)
    scale.disabled=shape.value==='original'
    selectNode(state.row)
  }
  // 公共视口的默认可访问名称针对模态；切换 WebGL / 后备画布时也同步为当前场。
  const observe=new MutationObserver(()=>q('canvas')?.setAttribute('aria-label',q('.vs-render').getAttribute('aria-label')))
  observe.observe(q('.vs-render'),{childList:true,subtree:true})
  function show(tab) {
    host.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('is-on',b.dataset.mode===tab))
    q('[data-tab-title]').textContent=tabs[tab]+' · 只读'
    q('[data-detail]').hidden=tab!=='result'
    q('[data-origin]').open=tab==='solve'
    q('[data-history]').innerHTML=tab==='result'?'':views[tab]+btn('back','返回后处理','arrow-left')
    q('aside').scrollTop=0
    if (tab==='mesh') {state.wire=true;viewport.paint()}
  }
  function fitDeformation() {
    const factor=state.shape==='original'?0:state.factor
    if (!factor) {
      bounds.splice(0,6,...originalBounds)
    } else {
      bounds.splice(0,6,Infinity,Infinity,Infinity,-Infinity,-Infinity,-Infinity)
      for (let i=0;i<f.nodes;i++) for (let k=0;k<3;k++) {
        const coord=f.points[i][k+1]+factor*f.displacement_mm[i][k]
        bounds[k]=Math.min(bounds[k],coord)
        bounds[k+3]=Math.max(bounds[k+3],coord)
      }
    }
    const span=bounds.slice(3).map((x,k)=>x-bounds[k])
    frame.center=span.map((x,k)=>bounds[k]+x/2)
    frame.scale=Math.min(originalScale,124/Math.hypot(...span))
  }
  function change() {
    message.textContent=''
    if (shape.value==='deformed') {
      const factor=scale.valueAsNumber
      if (!(factor>0) || !Number.isFinite(factor*r.max_displacement_mm*Math.max(originalScale,1)*8)) {
        message.textContent='请填写有限正倍率，或选择自动倍率。'
        scale.value=state.factor
        field.value=state.key
        shape.value=state.shape
        return
      }
      state.factor=factor
    }
    state.key=field.value
    state.shape=shape.value
    fitDeformation()
    viewport.rebuild()
  }
  field.onchange=shape.onchange=scale.onchange=change
  node.onkeydown=e=>{if (e.key==='Enter') selectNode(node.valueAsNumber-1)}
  host.onclick=async e=>{
    const button=e.target.closest('button')
    if (!button) return
    const {mode,s:key,action}=button.dataset
    if (mode) show(mode)
    if (key==='solver') show('solve')
    if ('probe' in button.dataset) selectNode(node.valueAsNumber-1)
    if (action==='max' || action==='min') selectNode(action==='max'?data.high:data.low)
    if (action==='back') show('result')
    if (action==='auto' || action==='actual') {
      shape.value='deformed'
      scale.value=action==='auto'?fmt(12/(r.max_displacement_mm*originalScale)):1
      change()
    }
    if (key==='version' || action==='snapshot') download(job.run_id+'-input.json',JSON.stringify(m,null,2),'application/json')
    if (action==='attach-run' && owner===view.s && session===view.session && host.isConnected) {
      button.disabled=true
      try {
        await attachRun(view,job)
        if (owner===view.s && host.isConnected) {
          button.hidden=true
          view.toast('已关联只读运行记录，未采信结果。')
        }
      } catch(error) {button.disabled=false;message.textContent=error.message}
    }
    if (action==='pdf') {
      button.disabled=true
      try {
        const bytes=await exportPdf(session.workspace,'静力计算报告',staticText(job,design))
        if(host.isConnected && session===view.session && view.s===owner)
          download(job.run_id+'.pdf',bytes,'application/pdf')
      } catch (error) { message.textContent=error.message }
      finally { button.disabled=false }
    }
    if (action==='question' && owner===view.s && host.isConnected) {
      const text=staticQuestion(job,design)
      view.modal('准备解读 · '+job.run_id.slice(0,12),
        '<p>'+esc(text)+'</p><p class="ve-sub">只将以上文字带回工作区。选择 CLI 后仍需核对并确认发送。</p>'+
        '<div class="ve-act"><button class="primary" data-use-question>载入提问草稿</button></div>',body=>{
          body.querySelector('[data-use-question]').onclick=()=>{
            if (view.s!==owner || view.session!==session || !host.isConnected || !body.isConnected) return
            if (owner.chatDraft?.trim() && owner.chatDraft!==text) return view.toast('请先处理未发送的提问。')
            owner.chatDraft=text
            view.close()
            view.open('flow')
            view.refreshAgent()
          }
        })
    }
    if (action==='csv') {
      const rows=['run_id,input_sha256,frd_sha256,node,x_mm,y_mm,z_mm,Ux_mm,Uy_mm,Uz_mm,U_mm,Sxx_MPa,Syy_MPa,Szz_MPa,Sxy_MPa,Syz_MPa,Szx_MPa,Mises_MPa']
      f.points.forEach((p,i)=>rows.push([job.run_id,job.input_sha256,f.frd_sha256,...p,...f.displacement_mm[i],
        Math.hypot(...f.displacement_mm[i]),...f.stress_mpa[i],f.mises_mpa[i]].join(',')))
      download(job.run_id+'-nodes.csv',rows.join('\r\n'),'text/csv')
    }
  }
  show('result')
  fitDeformation()
  viewport.rebuild()
  return {viewport,dispose:watchMount(host,()=>{
    history.set(id,state)
    observe.disconnect()
    viewport.dispose()
  })}
}
