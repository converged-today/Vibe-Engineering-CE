import {fingerprint,getBytes} from './portable.js'
import {same} from './mechanics-state.js'
import './step-replay.css'

const operations={scale:'缩放',translate:'平移',rotate:'旋转',split:'平面分割'}
const units={mm:1,cm:10,m:1000,um:0.001,in:25.4,ft:304.8}
const axes=['X','Y','Z']
const statuses={done:'已完成',failed:'请修复',paused:'等待修复'}
const digest=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v)
const rounded=n=>Number(n.toFixed(6))
const metrics=m=>m&&Number.isInteger(m.solids)&&m.solids>=1&&m.solids<=64&&
  Number.isFinite(m.volume_mm3)&&m.volume_mm3>0&&m.bounds_mm?.length===6&&
  m.bounds_mm.every((v,i)=>Number.isFinite(v)&&(i>2||v<m.bounds_mm[i+3]))
const describe=m=>m.solids+' 个实体 · '+rounded(m.volume_mm3)+' mm³'
const bounds=m=>axes.map((a,i)=>a+'　'+rounded(m.bounds_mm[i])+' ～ '+rounded(m.bounds_mm[i+3])).join('　　')+' mm'
const defaultRow=operation=>operation==='scale'?{operation,factors:[1,1,1]}:
  operation==='rotate'?{operation,axis:'Z',angle_deg:90}:{operation,axis:'X',unit:'mm',value:0}
const stepFrom=s=>Object.fromEntries(Object.keys(defaultRow(s.operation)).map(k=>[k,structuredClone(s[k])]))

function validate(data,spec,version) {
  const invalid=()=>{throw Error('重放回执与当前模型、参数顺序或几何不一致。')}
  if (data.mesh_id!==spec.mesh_id || data.input_sha256!==spec.input_sha256 ||
      data.source_unit!==version.source_unit || data.kernel!=='Gmsh 4.15.2 / OpenCASCADE' ||
      data.steps?.length!==spec.steps.length || !metrics(data.before) || data.before.solids!==version.solids ||
      !(Math.abs(data.before.volume_mm3/version.volume_mm3-1)<1e-5)) invalid()
  let previous=data.before,hash=spec.input_sha256,failed=false
  for (const [i,s] of data.steps.entries()) {
    const expected=spec.steps[i]
    if (s.index!==i+1 || s.operation!==expected.operation || !same(stepFrom(s),expected) ||
        !Object.hasOwn(statuses,s.status) || typeof s.message!=='string' ||
        (s.status==='paused')!==failed || !same(s.before,previous) || s.input_sha256!==hash) invalid()
    if (expected.unit && s.value_mm!==expected.value*units[expected.unit]) invalid()
    if (s.status==='failed') failed=true
    if (failed) {
      if (s.output_sha256!==null || s.after!==null) invalid()
    } else {
      if (!digest(s.output_sha256) || !metrics(s.after) ||
          (s.operation==='split'?s.after.solids<=previous.solids:s.after.solids!==previous.solids)) invalid()
      const ratio=expected.factors?.reduce((v,x)=>v*x,1)??1
      if (!(Math.abs(s.after.volume_mm3/previous.volume_mm3/ratio-1)<1.1e-5)) invalid()
    }
    previous=s.after
    hash=s.output_sha256
  }
  if (!same(previous,data.after) || hash!==data.step_sha256 ||
      data.status!==(failed?'blocked':'completed') ||
      (failed?data.step_base64!==null:typeof data.step_base64!=='string')) invalid()
}

export function prepareStep(view,node,use) {
  const owner=view.s,workspace=view.session.workspace,record=node.stepMesh,E=view.esc
  const version=record.versions[record.selected],mesh_id=version.mesh_id,input_sha256=record.source.blob_sha256
  const histories=owner.nodes.filter(n=>n.stepReplay && !n.meshCaseOf)
  const options=(items,value)=>Object.entries(items).map(([k,v])=>
    `<option value="${E(k)}" ${k===value?'selected':''}>${E(v)}</option>`).join('')
  view.modal('几何准备与联动',`<div class="vm-settings vm-prepare">
    <div class="ve-row"><b>${E(node.name)} · M${record.selected+1}</b><div class="ve-fill"></div>
      <span class="ve-tag">${E(version.solids)} 个实体</span></div>
    <label class="ve-field">准备历史<select data-step-plan><option value="">新建步骤</option>
      ${histories.map((n,i)=>`<option value="${i}">${E(n.name)} · ${n.stepReplay.steps.length} 步</option>`).join('')}</select></label>
    <div class="ve-sub">在原始 STEP 的独立副本上按顺序执行。缩放和旋转以全局原点为基准，分割平面垂直于所选轴。包围盒为测量值。</div>
    <fieldset data-plan-fields><div data-plan-rows></div>
      <div class="ve-row"><button class="btn" type="button" data-step-add>${view.ico('plus')}添加步骤</button>
      <button class="btn" type="button" data-step-undo>撤销修改</button></div></fieldset>
    <div role="status" data-step-summary></div><div class="ve-red" role="alert"></div>
    <div class="ve-act">${view.button('close','取消','','btn')}
      <button class="btn" data-step-run>重放</button><button class="primary" data-step-use disabled>使用此 STEP</button></div>
    </div>`,body=>{
    const q=s=>body.querySelector(s),plan=q('[data-step-plan]'),rows=q('[data-plan-rows]')
    const run=q('[data-step-run]'),apply=q('[data-step-use]'),add=q('[data-step-add]'),undo=q('[data-step-undo]')
    const status=q('[role=status]'),error=q('[role=alert]'),fields=q('[data-plan-fields]')
    const current=()=>body.isConnected && owner===view.s && workspace===view.session.workspace &&
      view.node(node.id)===node && node.stepMesh===record && record.source.blob_sha256===input_sha256 &&
      record.versions[record.selected]===version && version.mesh_id===mesh_id
    const stack=[]
    let steps=[defaultRow('scale')],prepared
    const remember=()=>{
      if (stack.length>=40) stack.shift()
      stack.push({steps:structuredClone(steps),plan:plan.value})
      undo.disabled=false
    }
    const invalidate=()=>{
      prepared=null
      apply.disabled=true
      status.textContent=error.textContent=''
      for (const elt of rows.querySelectorAll('[data-progress]')) elt.replaceChildren()
    }
    const number=(label,key,n)=>`<label class="ve-field">${label}<input data-arg="${key}" value="${E(n)}" type="number" step="any" required></label>`
    function draw() {
      invalidate()
      rows.innerHTML=steps.map((s,i)=>`<div class="vm-operation" data-operation="${i}">
        <div class="ve-row"><label class="ve-field">第 ${i+1} 步<select data-op>${options(operations,s.operation)}</select></label>
        ${s.operation==='scale'?axes.map((a,j)=>number(a+' 倍率',j,s.factors[j])).join(''):
          `<label class="ve-field">方向<select data-arg="axis">${options({X:'X',Y:'Y',Z:'Z'},s.axis)}</select></label>
          ${s.operation==='rotate'?number('角度 · °','angle_deg',s.angle_deg):
            number(s.operation==='translate'?'位移':'平面坐标','value',s.value)+
            `<label class="ve-field">单位<select data-arg="unit">${options(Object.fromEntries(Object.keys(units).map(k=>[k,k])),s.unit)}</select></label>`}`}
        <button class="btn" type="button" title="删除第 ${i+1} 步" aria-label="删除第 ${i+1} 步" data-remove ${steps.length===1?'disabled':''}>${view.ico('x')}</button></div>
        <div data-progress class="ve-sub"></div></div>`).join('')
      add.disabled=steps.length>=8
      undo.disabled=!stack.length
      for (const [i,row] of [...rows.children].entries()) {
        row.querySelector('[data-op]').onchange=e=>{remember();steps[i]=defaultRow(e.target.value);draw()}
        row.querySelector('[data-remove]').onclick=()=>{remember();steps.splice(i,1);draw()}
        for (const input of row.querySelectorAll('[data-arg]')) {
          let editing=false
          input.onblur=()=>{editing=false}
          input.oninput=()=>{
            if (!editing || input.tagName==='SELECT') remember()
            editing=true
            const key=input.dataset.arg
            const value=input.tagName==='SELECT'?input.value:input.value===''?'':input.valueAsNumber
            if (steps[i].operation==='scale') steps[i].factors[Number(key)]=value
            else steps[i][key]=value
            invalidate()
          }
        }
      }
    }
    let lastPlan=''
    plan.onchange=()=>{
      const selection=plan.value
      plan.value=lastPlan
      remember()
      lastPlan=plan.value=selection
      steps=selection===''?[defaultRow('scale')]:histories[Number(selection)].stepReplay.steps.map(stepFrom)
      draw()
    }
    undo.onclick=()=>{
      if (!stack.length) return
      const earlier=stack.pop()
      steps=earlier.steps
      lastPlan=plan.value=earlier.plan
      draw()
    }
    add.onclick=()=>{if (steps.length<8) {remember();steps.push(defaultRow('translate'));draw()}}
    draw()
    run.onclick=async()=>{
      if (!current() || run.disabled) return
      invalidate()
      for (const [i,s] of steps.entries()) {
        if (s.operation==='scale'?s.factors.some(f=>!Number.isFinite(f)||f<0.01||f>100):
            s.operation==='rotate'?!Number.isFinite(s.angle_deg)||Math.abs(s.angle_deg)>360:
            !Number.isFinite(s.value)||Math.abs(s.value*units[s.unit])>1e6) {
          error.textContent='第 '+(i+1)+' 步的参数无效。倍率须为 0.01 至 100，角度在 ±360° 内，长度换算后不超过 ±1,000,000 mm。'
          return
        }
      }
      const spec={mesh_id,input_sha256,steps:structuredClone(steps)}
      const controller=new AbortController()
      const observer=new MutationObserver(()=>{if (!current()) controller.abort()})
      observer.observe(body.parentElement,{childList:true})
      run.disabled=fields.disabled=plan.disabled=true
      status.textContent='正在重放并回读实体…'
      try {
        await getBytes(workspace,input_sha256)
        if (!current()) return
        const response=await fetch('/api/personal/step-replay',{method:'POST',headers:{'Content-Type':'application/json','X-VE-Workspace':workspace},
          body:JSON.stringify(spec),signal:AbortSignal.any([controller.signal,AbortSignal.timeout(75000)])})
        const data=await response.json()
        if (!current() || response.headers.get('X-VE-Workspace')!==workspace) throw Error('来源或工作区已改变。')
        if (!response.ok) throw Error(data.detail||'无法重放该 STEP。')
        validate(data,spec,version)
        for (const [i,s] of data.steps.entries()) {
          const report=rows.children[i].querySelector('[data-progress]')
          report.className=s.status==='failed'?'ve-red':'ve-sub'
          report.textContent=s.status==='paused'?s.message:statuses[s.status]+' · '+(s.after?describe(s.after):s.message)
        }
        if (data.status==='blocked') {
          const step=data.steps.find(s=>s.status==='failed')
          error.textContent='第 '+step.index+' 步失败。'+(step.index<steps.length?'后续步骤已暂停。':'')+'请修改参数后重放。'
          status.textContent='上一步范围　'+bounds(step.before)
          return
        }
        const {step_base64,...history}=data
        const bytes=Uint8Array.from(atob(step_base64),c=>c.charCodeAt(0))
        if (!bytes.length || bytes.length>8388608 || await fingerprint(bytes)!==history.step_sha256)
          throw Error('派生 STEP 与重放回执不符。')
        if (!current() || !same(steps,spec.steps)) return
        const stem=node.name.replace(/\.(stp|step)$/i,'').slice(0,52)
        const file=new File([bytes],stem+'-prep-'+history.step_sha256.slice(0,8)+'.step',{type:'model/step'})
        prepared={file,history:{...history,source_id:node.id},spec}
        status.textContent='原件　'+describe(data.before)+'\n派生件　'+describe(data.after)+'\n'+bounds(data.after)
        apply.disabled=false
      } catch(e) {status.textContent='';error.textContent=e.message}
      finally {observer.disconnect();run.disabled=fields.disabled=plan.disabled=false}
    }
    apply.onclick=()=>{
      if (prepared && !apply.disabled && current() && same(steps,prepared.spec.steps)) use(prepared.file,prepared.history)
    }
  },720)
}
