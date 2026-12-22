import {markExternalSchema,analysisIdentity,analysisSummary,externalSubmission,matchingSubmissions,belongsToAnalysis,archivedInput,checkReceipt} from './external-analysis.js'
import {parseExternalMesh} from './external-mesh-check.js'
import {getBytes} from './portable.js'
import {same} from './mechanics-state.js'
import {bindingMaterials,prepareExternal,verifyExternalModel} from './external-mesh-deck.js'

const field=(title,html)=>`<label class="ve-field">${title}${html}</label>`
const numeric=(title,name)=>field(title,`<input name="${name}" type="number" step="any" required>`)
const significant=x=>Number(x.toPrecision(7))
const materialText=m=>m.elset+' · E '+m.young_mpa+' MPa · ν '+m.poisson+
  (m.density_kg_m3?' · '+m.density_kg_m3+' kg/m³':'')
const suffix=i=>i?'_'+(i+1):''

function formHtml(view,mesh,source,button,summary) {
  const {esc:E}=view
  const {sets,unit,points,count}=mesh.report
  const types=mesh.report.element_types??[mesh.report.element_type]
  const distribution={
    C3D4:'一次三角面按三个角点均分',
    C3D8:'四边形面按双线性形函数做 2 × 2 高斯积分',
    C3D10:'二次三角面仅分配到三个边中点，各占三分之一'
  }
  const select=(name,material=false)=>`<select name="${name}" required>
    <option value="">请选择</option>${sets.filter(s=>(s.kind==='ELSET')===material).map(s=>
      `<option value="${E(material?s.name:s.kind+':'+s.name)}">${s.kind} · ${E(s.name)}（${s.count}${s.kind==='SURFACE'?' 条定义':''}）</option>`).join('')}</select>`
  return `<div class="ce-modal">
    <div class="ce-row"><b>${E(source.name)}</b><span>${unit} · ${points} 节点 / ${count} 单元 · ${types.join('、')}</span></div>
    ${summary?'<p data-analysis-scope>'+E(summary)+'</p>':''}
    <p>独立工况 · 不映射 CAD，不继承 STEP 条件。求解采用 mm、N、s、MPa。更换原件或单位后须重新绑定。</p>
    <form class="vm-settings" novalidate>
      <div class="ve-row">${field('分析类型','<select name="analysis"><option value="static">静力分析</option><option value="frequency">模态分析</option></select>')}
        ${field('固定支承 · XYZ 三向',select('fixed'))}</div>
      <div class="ce-row"><h4>材料 · 各向同性线弹性</h4>${button('add-material','添加材料','plus')}</div>
      <p>每个单元须分配一种材料。单元集可以跨单元类型，所选集合不能重叠。</p>
      <div data-materials><fieldset data-material>
        <div class="ve-row">${field('材料单元集',select('elset',true))}
          ${numeric('弹性模量 · MPa','young_mpa')}${numeric('泊松比','poisson')}
          <label class="ve-field" data-frequency hidden>密度 · kg/m³<input name="density_kg_m3" type="number" step="any" required></label>
        </div>
      </fieldset></div>
      <hr>
      <div data-static>
        ${view.session.hasModelStress?'<label><input type="checkbox" name="stress"> 提取全模型节点 Mises 峰值（MPa）</label>':''}
        ${field('合力作用范围',select('load'))}
        <div class="ve-row">${['X','Y','Z'].map(x=>numeric('F'+x+' · N','f'+x.toLowerCase())).join('')}</div>
        <p>节点集均分合力。表面集按外表面积分配合力。${types.map(t=>distribution[t]).join('。')}。</p>
      </div>
      <div data-frequency hidden>${numeric('求解阶数 · 1 至 24 阶','modes')}<p>各材料密度由 kg/m³ 换算为 t/mm³。仅求解有固定支承的模态。</p></div>
    </form>
    <div class="ce-aux"><article aria-live="polite"></article>
      <div data-consent hidden><label><input type="checkbox" name="review">我已核对原件、单位、材料、选区与求解条件</label></div>
      <div role="alert" class="ve-red"></div>
      <div class="ve-act">${button('check-binding','检查绑定','scan')}${button('freeze','冻结输入','check',true)}</div>
    </div></div>`
}

function conditions(view,spec,prepared) {
  const {esc:E}=view
  const {support,applied}=prepared
  const row=(title,v)=>`<div class="ce-row"><span>${title}</span><b>${E(v)}</b></div>`
  const region=r=>r.choice+' · '+r.weights.size+' 节点'+(r.faces.size?' · '+r.faces.size+' 面 / '+significant(r.total)+' mm²':'')
  const loaded=applied && [...applied.weights.values()].filter(w=>w>0).length
  const ids=r=>[...r.weights.keys()].join('、')+(r.faces.size?'<br>单元侧　'+[...r.faces].join('　'):'')
  return bindingMaterials(spec).map((m,i)=>row('ELSET · 材料 '+(i+1),materialText(m))).join('')+
    row('固定支承 · XYZ',region(support)+' · '+prepared.dofs+' 自由度')+
    (applied?row('合力 · X / Y / Z',spec.force_n.join(' / ')+' N')+row('作用范围',region(applied))+
      (spec.stress?row('应力输出','全模型 · FRD 节点平均分量计算 Mises · MPa'):'')+
      (loaded!==applied.weights.size?row('实际受力节点',loaded+' 个 · 二次三角面仅边中点受力'):''):
      row('有支承模态',spec.modes+' 阶'))+
    `<details><summary>原始编号与求解输入 · ${spec.unit} → mm</summary>
      <p>支承节点　${ids(support)}</p>${applied?'<p>加载选区节点　'+ids(applied)+'</p>':''}
      <p>原件 SHA-256　${spec.source_sha256}<br>输入 SHA-256　${prepared.input}</p>
      <pre>${E(prepared.content)}</pre></details>`
}

function renderJob(view,target,list,mesh,binding,prepared,job,history=false){
  const {esc:E}=view,{model}=binding
  if (!/^job-[a-f0-9]{32}$/.test(job.job_id) || !job.ticket_id || !job.request_id ||
      job.model_id!==model.model_id || job.normalized_sha256!==model.normalized_sha256)
    throw Error('票据与求解文件不符。')
  verifyExternalModel(prepared,mesh,binding,job)
  const item=document.createElement('div')
  item.className='ce-row'
  item.innerHTML=`<span>${E(job.job_id)}</span>${view.button('ccxMonitor:'+job.job_id,'查看作业','activity','btn')}`
  if(history)item.textContent=job.job_id
  const row=document.createElement('div')
  row.append(item)
  if(target.type==='analysis'){
    const ids=document.createElement('p')
    ids.textContent='请求 '+job.request_id+' · 票据 '+job.ticket_id+' · 运行 '+(job.run_id||'尚未启动')+' · 未采信'
    row.append(ids)
  }
  if (job.status==='completed' && job.run_id) {
    const result=document.createElement('p')
    const rf=job.reaction_force,hz=job.frequencies_hz
    if (job.analysis==='static' && Number.isFinite(job.max_displacement) && job.max_displacement>=0 &&
        rf?.length===3 && rf.every(Number.isFinite))
      result.textContent='最大位移 '+significant(job.max_displacement)+' mm · 支承反力 '+rf.map(significant).join(' / ')+' N'
    else if (job.analysis==='frequency' && hz?.length===job.modes && hz.every(x=>Number.isFinite(x)&&x>=0))
      result.textContent='固有频率 '+hz.map(significant).join(' / ')+' Hz'
    else throw Error('票据缺少完整结果。')
    row.append(result)
  } else {
    const status=document.createElement('p')
    status.textContent=job.message||'尚无完整结果，请核对作业。'
    row.append(status)
  }
  list.append(row)
}

// 打开旧记录只校对来源、重建输入及查阅票据，不恢复执行权限。
async function review(view,mesh,previous,binding,out,current,target) {
  const {esc:E,tickets}=view
  const active=()=>out.isConnected && current()
  try {
    if (binding.source_sha256!==previous.source.blob_sha256 || binding.unit!==previous.unit)
      throw Error('原件或单位已变化。')
    const prepared=await prepareExternal(mesh,binding)
    const {model}=binding
    verifyExternalModel(prepared,mesh,binding,model)
    if (!active()) return
    out.innerHTML=`<h4>上次冻结 · 只读</h4>${conditions(view,binding,prepared)}
      <p>模型　${E(model.model_id)}<br>求解文件 SHA-256　${E(model.normalized_sha256)}</p>`
    const list=document.createElement('div')
    out.append(list)
    const show=job=>renderJob(view,target,list,mesh,binding,prepared,job)
    if(target.type==='analysis'){
      const refs=matchingSubmissions(view,target,binding)
      if(!refs.length){list.textContent='当前工程与工况没有对应的已确认请求。';return}
      const snapshot=structuredClone(binding)
      const guard=()=>{
        if(!current()||!same(binding,snapshot))throw Error('网格、单位或绑定已变化。')
      }
      if(!tickets)throw Error('本机尚未配置求解服务。')
      for(const ref of refs){
        try{
          const link=await externalSubmission(view,target,binding,guard,ref)
          if(!active())return
          const job=await tickets.modelTicket(ref,active)
          if(!active())return
          if(!job)throw Error('未找到票据，请到本机作业核对，勿重复提交。')
          verifyExternalModel(prepared,mesh,binding,job)
          await link.receipt(job)
          if(!active())return
          show(job)
        }catch(error){
          if(!active())return
          const warning=document.createElement('p')
          warning.textContent='请求 '+ref.request_id+' 未核实 · '+error.message
          list.append(warning)
        }
      }
      return
    }
    if(view.isExample?.()===false){
      list.textContent='独立网格未关联当前分析的票据，请到本机作业核对。'
      return
    }
    if(tickets)await tickets.refresh()
    if(!active())return
    const matches=await tickets?.modelJobs(model.model_id,active)??[]
    if(!active())return
    if(!matches.length)list.textContent='本机未找到对应票据，请到作业监控核对。'
    for(const job of matches)show(job)
  } catch (e) {
    if (!active()) return
    out.textContent='无法复核上次绑定。'+e.message+' 请重新核对。'
  }
}

export function openExternalBinding(view,{target,analysisNode,mesh,previous,saved,button,current}) {
  const {session,tickets}=view
  const source=structuredClone(previous)
  const context=analysisNode&&analysisIdentity(view,analysisNode)
  const summary=context&&analysisSummary(view,analysisNode,context)
  const prior=target.externalBinding
  const unchanged=()=>current() && same(previous,source)
  if (prior) void review(view,mesh,source,prior,saved.querySelector('[data-binding]'),
    ()=>unchanged() && target.externalBinding===prior,analysisNode||target)
  const detach=saved.querySelector('[data-ce=detach]')
  if (context && prior && detach) detach.onclick=()=>{
    if (!unchanged() || saved.hidden || !saved.isConnected || target.externalBinding!==prior) return
    const snapshot=structuredClone(prior)
    const refs=matchingSubmissions(view,analysisNode,prior)
    view.modal('撤销输入绑定', '<p>'+view.esc(summary)+'</p><p>'+view.esc(source.name)+' · '+view.esc(source.unit)+'</p>'+
      '<div class="ve-note">移除本分析当前的材料、支承和载荷绑定。保留网格检查摘要及已有的 '+refs.length+
      ' 条关联请求。排队和运行中的作业不受影响，原票据仍可在本机作业中查看。再次运行前须重新绑定并预检。</div>'+
      '<p role="alert"></p><div class="ve-act">'+view.button('close','取消','','btn')+button('confirm-detach','确认撤销','unlink',true)+'</div>',body=>{
      const confirm=body.querySelector('[data-ce=confirm-detach]')
      confirm.onclick=async()=>{
        if (!body.isConnected || confirm.disabled) return
        confirm.disabled=true
        try {
          if (!unchanged() || target.externalBinding!==prior || !same(snapshot,prior) ||
              !same(context,analysisIdentity(view,analysisNode)) || !same(refs,matchingSubmissions(view,analysisNode,prior)))
            throw Error('分析、输入或关联请求已变化，请重新打开核对。')
          const rollback=markExternalSchema(analysisNode)
          delete target.externalBinding
          try {
            if (!await session.flush()) throw Error('撤销未保存，请检查工作区。')
          } catch (error) {
            if (target.externalBinding===undefined && target.externalMesh===previous) {
              rollback()
              target.externalBinding=prior
              view.save()
            }
            throw error
          }
          if (body.isConnected) {view.close();view.toast('已撤销输入绑定，原作业保留。')}
        } catch (error) {
          body.querySelector('[role=alert]').textContent=error.message
        }
      }
    })
  }
  const bind=saved.querySelector('[data-ce=bind]')
  const materialCount=mesh.report.sets.filter(s=>s.kind==='ELSET').length
  if (!materialCount ||
      !mesh.report.sets.some(s=>s.kind==='NSET'||s.kind==='SURFACE')) {
    bind.disabled=true
    bind.previousElementSibling.textContent='请在原件中提供材料单元集和支承节点集或表面集。'
  }
  bind.onclick=()=>{
    if (!unchanged() || saved.hidden || !saved.isConnected) return
    view.modal('外部网格 · 手动绑定',formHtml(view,mesh,source,button,summary),body=>{
      const q=sel=>body.querySelector(sel)
      const form=q('form'),get=name=>form.elements.namedItem(name)
      if(context){
        get('analysis').value=context.analysis
        get('analysis').disabled=true
      }
      const alert=q('[role=alert]'),article=q('article'),consent=q('[data-consent]'),agree=q('[name=review]')
      const check=q('[data-ce=check-binding]'),freeze=q('[data-ce=freeze]')
      const rows=q('[data-materials]'),add=q('[data-ce=add-material]')
      const blank=rows.firstElementChild.cloneNode(true)
      let prepared,checked,serial=0,saving=false
      const active=()=>body.isConnected && unchanged() && target.externalBinding===prior
      function read() {
        const value=name=>get(name).valueAsNumber
        const analysis=context?.analysis||get('analysis').value
        const materials=Array.from(rows.children,(_,i)=>{
          const tag=suffix(i)
          return {elset:get('elset'+tag).value,young_mpa:value('young_mpa'+tag),poisson:value('poisson'+tag),
            ...(analysis==='frequency'?{density_kg_m3:value('density_kg_m3'+tag)}:{})}
        })
        const legacy=mesh.report.element_type==='C3D4' && materials.length===1
        return {source_sha256:source.source.blob_sha256,unit:source.unit,analysis,fixed:get('fixed').value,
          ...(legacy?{schema:1,...materials[0]}:{schema:2,materials}),
          ...(analysis==='static'?{...(get('stress')?.checked?{stress:true}:{}),load:get('load').value,force_n:['fx','fy','fz'].map(value)}:{modes:value('modes')})}
      }
      function invalidate() {
        serial++
        checked=prepared=null
        freeze.disabled=consent.hidden=true
        agree.checked=false
        alert.textContent=article.textContent=''
        const modal=get('analysis').value==='frequency'
        q('[data-static]').hidden=modal
        for (const item of form.querySelectorAll('[data-frequency]')) item.hidden=!modal
        add.disabled=rows.childElementCount>=Math.min(materialCount,64)
      }
      function updateRows() {
        Array.from(rows.children).forEach((row,i)=>{
          for (const input of row.querySelectorAll('[name]')) input.name=input.name.replace(/_\d+$/,'')+suffix(i)
          row.setAttribute('aria-label','材料 '+(i+1))
        })
        invalidate()
      }
      add.onclick=()=>{
        if (saving || add.disabled) return
        const row=blank.cloneNode(true)
        row.querySelector('.ve-row').insertAdjacentHTML('beforeend',button('remove-material','移除','trash'))
        row.querySelector('button').onclick=()=>{
          if (saving) return
          row.remove()
          updateRows()
          add.focus()
        }
        rows.append(row)
        updateRows()
        row.querySelector('select').focus()
      }
      form.oninput=form.onchange=invalidate
      form.onsubmit=event=>event.preventDefault()
      updateRows()
      agree.onchange=()=>{freeze.disabled=!checked||!agree.checked||saving}
      check.onclick=async()=>{
        if (!active()||saving) return
        invalidate()
        const id=serial,spec=read()
        try {
          const result=await prepareExternal(mesh,spec)
          if (serial!==id || !active() || !same(read(),spec)) return
          article.innerHTML='<h4>核对绑定 · 未冻结</h4>'+conditions(view,spec,result)
          checked=spec
          prepared=result
          if (!session.hasModels || !tickets) throw Error('本机未配置 CalculiX，无法冻结和运行。')
          consent.hidden=false
          agree.focus()
          body.scrollTop=body.scrollHeight
        } catch (e) {
          if (serial===id && active()) {
            alert.textContent=e.message
            body.scrollTop=body.scrollHeight
          }
        }
      }
      freeze.onclick=async()=>{
        if (!active() || saving || !checked || !agree.checked || freeze.disabled) return
        const spec=checked,plan=prepared
        const valid=()=>active() && checked===spec && same(read(),spec) && agree.checked
        if (!valid()) return invalidate()
        saving=check.disabled=freeze.disabled=agree.disabled=true
        for (const item of form.elements) item.disabled=true
        alert.textContent=''
        try {
          try {await getBytes(session.workspace,spec.source_sha256)}
          catch {throw Error('外部网格原件缺失或摘要不匹配，请重新检查。')}
          if (!valid()) return
          const model=await tickets.freezeModel(plan.name,plan.content)
          if (!valid()) return
          verifyExternalModel(plan,mesh,spec,model)
          const binding={...spec,model}
          const snapshot=structuredClone(binding)
          const rollback=markExternalSchema(analysisNode)
          target.externalBinding=binding
          try {
            if (!await session.flush()) throw Error('无法保存绑定，未派发求解。')
          } catch (e) {
            if (target.externalBinding===binding) {
              rollback()
              if (prior===undefined) delete target.externalBinding
              else target.externalBinding=prior
              view.save()
            }
            throw e
          }
          const guard=()=>{
            if (!unchanged() || target.externalBinding!==binding || !same(binding,snapshot))
              throw Error('网格、单位或绑定已变化，请重新核对。')
          }
          if (!body.isConnected) return
          guard()
          body.innerHTML=`<div class="ce-modal ce-aux">
            <h4>已冻结 · ${view.esc(source.name)}</h4>${conditions(view,spec,plan)}
            <p>模型　${model.model_id}<br>求解文件 SHA-256　${model.normalized_sha256}</p>
            <div class="ve-note">尚未运行。独立保存本次输出，不自动映射或采信。</div>
            <div class="ve-act">${view.button('close','关闭','','btn')}${button('run','运行','play',true)}</div></div>`
          body.scrollTop=0
          const run=q('[data-ce=run]')
          run.onclick=async()=>{
            if(run.disabled)return
            run.disabled=true
            try{
              const link=context?await externalSubmission(view,analysisNode,binding,guard):undefined
              if(!run.isConnected)return
              tickets.confirmModel({...model,
              materialSummary:bindingMaterials(spec).map(materialText).join('，'),
              supportSummary:spec.fixed+' · 固定 XYZ · '+plan.dofs+' 自由度'+
                (plan.applied?' · '+spec.load+' · 合力 '+spec.force_n.join(' / ')+' N':'')},guard,link)
            }catch(error){view.toast(error.message)}
            finally{run.disabled=false}
          }
        } catch (e) {
          if (body.isConnected) {
            invalidate()
            alert.textContent=e.message
          }
        } finally {
          saving=check.disabled=agree.disabled=false
          for (const item of form.elements) item.disabled=!!context&&item===get('analysis')
          add.disabled=rows.childElementCount>=Math.min(materialCount,64)
          freeze.disabled=!checked||!agree.checked
        }
      }
    },640)
  }
}

// 跨方案回看只读原件和本次票据。当前选中的工况和 CAD 版本不提供任何输入。
export function openExternalHistory(view,node,current,selected=null) {
  const refs=(node.externalSubmissions||[]).filter(r=>belongsToAnalysis(view,node,r)&&
    (!selected||r.request_id===selected.request_id)).reverse()
  if(selected&&refs.length!==1)throw Error('当前系统缺少唯一的原分析请求。')
  view.modal('实算记录 · 只读','<section class="ce-modal ce-aux" data-external-history></section>',body=>{
    const container=body.querySelector('[data-external-history]')
    if (!refs.length)container.textContent='本分析暂无已确认的实算请求。'
    for (const ref of refs) {
      const {scope}=ref
      const row=document.createElement('section')
      const head=document.createElement('p')
      const button=document.createElement('button')
      const result=document.createElement('article')
      head.textContent=[scope.revision,scope.snapshot_id,'工况 '+scope.case_id,ref.request_id].filter(Boolean).join(' · ')
      head.style.overflowWrap='anywhere'
      button.textContent='核验票据'
      button.className='btn'
      row.append(head,button,result)
      container.append(row)
      const active=()=>body.isConnected&&current()&&belongsToAnalysis(view,node,ref)&&node.externalSubmissions?.includes(ref)
      button.onclick=async()=>{
        if (button.disabled||!active())return
        button.disabled=true
        result.textContent='正在核验…'
        try {
          const snapshot=structuredClone(ref)
          const {name,binding}=await archivedInput(view,node,ref)
          const mesh=parseExternalMesh(await getBytes(view.session.workspace,scope.source_sha256),scope.unit)
          const prepared=await prepareExternal(mesh,binding)
          verifyExternalModel(prepared,mesh,binding,binding.model)
          if (!active())return
          const job=await view.tickets?.modelTicket(snapshot,active)
          if (!active())return
          if (!job)throw Error('未找到原票据。')
          checkReceipt(snapshot,job)
          checkReceipt(ref,job)
          if(selected) {
            checkReceipt(ref,selected)
            for(const k of ['job_id','ticket_id','submitted_at','normalized_sha256','name','request_id','input_sha256','model_id'])
              if(selected[k]!==job[k])throw Error('作业行与本次票据不符。')
            if(selected.run_id&&selected.run_id!==job.run_id)throw Error('运行身份已变化。')
          }
          if (!same(snapshot.scope,ref.scope))throw Error('请求范围已变化。')
          const panel=document.createElement('div')
          panel.innerHTML='<h4>'+view.esc(name)+'</h4>'+conditions(view,binding,prepared)
          renderJob(view,node,panel,mesh,binding,prepared,job,true)
          result.replaceChildren(panel)
        } catch (error) {
          if (active())result.textContent='未核实 · '+error.message
        } finally {
          button.disabled=false
        }
      }
      if(selected)button.click()
    }
  },660)
}

// 只核对当前正式工况。入口与跨版本的只读历史分开，所有请求均为读取。
export async function openCaseReview(view,node) {
  const {reviewCase}=await import('./external-evidence.js')
  const {esc:E}=view
  const activeTab=view.active()
  if(activeTab?.k!=='cae'||activeTab.id!==node.id||activeTab.vtLook)return
  view.modal('核对结果 · 当前工况','<section class="ce-modal ce-aux" data-review-case></section>',body=>{
    const box=body.querySelector('[data-review-case]')
    const active=()=>box.isConnected&&view.active()===activeTab&&view.node(node.id)===node
    const progress=message=>{box.textContent=message}
    const frequencies=proof=>proof.stress?
      '<p>全模型节点 Mises 峰值 '+E(proof.stress.max_mises)+' MPa · 节点 '+E(proof.stress.node_id)+
      ' · 相邻单元 '+E(proof.stress.element_ids.join('、'))+' · FRD 节点平均分量计算，非积分点峰值</p>':proof.frequencies_hz?
      '<div data-mode-list>'+proof.frequencies_hz.map((value,i)=>
        '<span data-mode="'+(i+1)+'">第 '+(i+1)+' 阶 · '+E(value)+' Hz</span>').join('　')+'</div>':''
    async function load(ref,binding,guard){
      if(!view.tickets?.modelTicket||!view.session.hasModels)throw Error('请连接原工作区的本机服务。')
      const bytes=await getBytes(view.session.workspace,binding.source_sha256)
      guard()
      const mesh=parseExternalMesh(bytes,binding.unit)
      const prepared=await prepareExternal(mesh,binding)
      guard()
      verifyExternalModel(prepared,mesh,binding,binding.model)
      const job=await view.tickets.modelTicket(ref,active)
      guard()
      if(job)verifyExternalModel(prepared,mesh,binding,job)
      return job
    }
    async function run(){
      progress('正在核对输入、原件和提取记录…')
      try{
        const result=await reviewCase(view,node,active,load)
        if(!active())return
        const {items,selected,canUse,warnings,history}=result
        const selectedLabel=selected?'已采信 · '+selected.quantity+' '+selected.value+' '+selected.unit:
          canUse?'未采信 · 请先核对候选和原记录':'试算只读 · 当前结果不能用于正式指标'
        box.innerHTML='<h4>'+E(selectedLabel)+'</h4>'+
          (items.some(p=>p.frequencies_hz)?'<p>频率按求解器原始阶次列出，保留零频与重根。未区分刚体与弹性模态，未做振型配对。采信整次运行，需求和资料可分阶引用。</p>':'')+
          warnings.map(w=>'<p class="ve-red">'+E(w.request)+' · '+E(w.reason)+'</p>').join('')+
          items.map((p,i)=>'<article><div class="ce-row"><b>'+E(p.quantity+' '+p.value+' '+p.unit)+'</b>'+
            (selected===p?'当前选用':'候选')+
            (canUse?'<button class="btn" data-decide="'+i+'">'+(selected===p?'复核后保留':'复核并选用')+'</button>':'')+
            '</div>'+frequencies(p)+'<details><summary>'+E(p.finished_at+' · '+p.run_id)+'</summary><pre>'+E(JSON.stringify(p,null,2))+'</pre></details></article>').join('')+
          (history.length?'<h4>采信记录</h4>'+history.map(r=>'<p>'+E(r.time+' · '+r.proof.run_id+' · '+r.reason)+'</p>').join(''):'')+
          '<div data-confirm></div><div class="ve-act">'+view.button('close','关闭','','btn')+'</div>'
        for(const button of box.querySelectorAll('[data-decide]'))button.onclick=()=>{
          const proof=items[Number(button.dataset.decide)]
          const panel=box.querySelector('[data-confirm]')
          panel.innerHTML='<h4>'+E(proof.run_id+' · '+proof.quantity+' '+proof.value+' '+proof.unit)+'</h4>'+frequencies(proof)+
            '<p>核对本工况所有候选后再确认。原运行和已固定报告保留。</p>'+
            '<label class="ve-field">复核理由<input maxlength="320"></label><button class="primary">确认采信</button>'
          const input=panel.querySelector('input')
          input.focus()
          panel.querySelector('button').onclick=async()=>{
            if(!input.value.trim())return view.toast('请先填写复核理由。')
            progress('正在重新核验…')
            try{
              await result.decide(proof,input.value)
              if(active())await run()
            }catch(error){if(active())progress(error.message)}
          }
        }
      }catch(error){if(active())progress(error.message)}
    }
    try{
      const identity=analysisIdentity(view,node)
      box.style.overflowWrap='anywhere'
      box.innerHTML='<p>'+E(analysisSummary(view,node,identity))+'</p>'+
        '<p>核验正式版本当前工况的归档输入、运行与提取。首份合格的正式结果将用于指标。重试只列为候选，已有选用不会被覆盖。此操作不会启动求解。</p>'+
        '<div class="ve-act">'+view.button('close','取消','','btn')+'<button class="primary" data-read-case>核验归档</button></div>'
      box.querySelector('[data-read-case]').onclick=run
    }catch(error){progress(error.message)}
  },690)
}
