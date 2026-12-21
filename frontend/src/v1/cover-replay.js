import {fingerprint,getBytes} from './portable.js'

const labels={done:'已完成',satisfied:'目标已满足',failed:'目标缺失',paused:'等待修复'}
const digest=s=>typeof s==='string' && /^[0-9a-f]{64}$/.test(s)
const ids=arr=>arr.map(i=>'F'+i).join(' + ')||'—'
const holes=Array.from({length:8},(_,i)=>'H0'+(i+1))
const options=target=>holes.map(h=>`<option ${h===target?'selected':''}>${h}</option>`).join('')

export function replayHistory(view,history) {
  const E=view.esc
  return `<details data-replay-history><summary>几何准备历史</summary>
    <p class="ve-sub">${E(history.kernel)}</p>${history.steps.map(s=>`<p>${E(s.index)} · ${E(s.target)} 孔壁<br>
      z = ${E(s.z_mm)} mm · ${E(labels[s.status])}<br>${E(ids(s.before_faces))} → ${E(ids(s.after_faces))}</p>`).join('')}
    <p class="ve-sub">原始 STEP<br>${E(history.input_sha256)}</p></details>`
}

function validate(data,spec) {
  const bad=()=>{throw Error('几何准备记录与当前源件、目标孔或步骤顺序不符。')}
  if (data.mesh_id!==spec.mesh_id || data.input_sha256!==spec.input_sha256 ||
      data.steps?.length!==3 || data.kernel!=='Gmsh 4.15.2 / OpenCASCADE') bad()
  let previous=spec.input_sha256,failed=false
  const steps=data.steps.map((s,i)=>{
    const {index,target,operation,z_mm,status,input_sha256,output_sha256,before_faces,after_faces}=s
    if (index!==i+1 || target!==spec.targets[i] || operation!=='split_bore' || z_mm!==3 ||
        !Object.hasOwn(labels,status) || ![before_faces,after_faces].every(a=>Array.isArray(a)&&a.every(n=>Number.isSafeInteger(n)&&n>0)) ||
        (status==='paused')!==failed || input_sha256!==previous) bad()
    if (status==='failed') failed=true
    if (failed?output_sha256!==null:(!digest(output_sha256) || after_faces.length!==2)) bad()
    previous=output_sha256
    return {index,target,operation,z_mm,status,input_sha256,output_sha256,before_faces,after_faces}
  })
  if (data.status!==(failed?'blocked':'completed') || previous!==data.step_sha256 ||
      (failed?data.step_base64!==null:typeof data.step_base64!=='string')) bad()
  return steps
}

export function replayCover(view,node,use) {
  const owner=view.s,workspace=view.session.workspace,record=node.stepMesh
  const version=record.versions[record.selected],mesh_id=version.mesh_id,input_sha256=record.source.blob_sha256
  const E=view.esc
  const prior=owner.nodes.filter(n=>n.coverReplay?.steps?.length===3)
  view.modal('几何准备与联动',`
    <p>${E(node.name)} · M${record.selected+1}　<span class="ve-sub">A 前端盖 · 孔壁分割 · z = 3 mm</span></p>
    <label class="ve-field">准备历史<select data-replay-plan>
      <option value="">端盖孔壁分割 · H01 → H04 → H02</option>
      ${prior.map((n,i)=>`<option value="${i}">${E(n.name)} · ${E(n.coverReplay.steps.map(s=>s.target).join(' → '))}</option>`).join('')}
    </select></label>
    <table class="ve-table"><thead><tr><th>步骤</th><th>目标孔</th><th>处理状态</th><th>几何面变化</th></tr></thead>
      <tbody>${['H01','H04','H02'].map((h,i)=>`<tr data-replay-row="${i+1}"><td>${i+1} · 分割孔壁</td>
      <td><select aria-label="第 ${i+1} 步目标孔" data-replay-target>${options(h)}</select></td>
      <td data-step-state>待重放</td><td data-step-faces>—</td></tr>`).join('')}</tbody></table>
    <p class="ve-sub">在原始 STEP 的副本上依次重放。目标缺失时可重选孔位后重放。几何面号仅用于该步核对。</p>
    <div role="status" data-replay-status></div>
    <div class="ve-red" role="alert"></div>
    <div class="ve-act">${view.button('close','取消','','btn')}
      <button class="btn" data-replay-run>重放</button>
      <button class="primary" data-replay-use disabled>使用此 STEP</button></div>`,body=>{
    const q=k=>body.querySelector(k)
    const plan=q('[data-replay-plan]'),run=q('[data-replay-run]'),apply=q('[data-replay-use]')
    const status=q('[data-replay-status]'),warning=q('[role=alert]')
    const rows=[...body.querySelectorAll('[data-replay-row]')],fields=rows.map(tr=>tr.querySelector('select'))
    let prepared
    const current=()=>body.isConnected && owner===view.s && workspace===view.session.workspace &&
      view.node(node.id)===node && node.stepMesh===record && record.versions[record.selected]===version &&
      version.mesh_id===mesh_id && record.source.blob_sha256===input_sha256
    const reset=()=>{
      prepared=null
      apply.disabled=true
      warning.textContent=status.textContent=''
      for (const row of rows) {
        row.querySelector('[data-step-state]').textContent='待重放'
        row.querySelector('[data-step-faces]').textContent='—'
        row.className=''
      }
    }
    plan.onchange=()=>{
      reset()
      const history=plan.value===''?null:prior[Number(plan.value)].coverReplay
      fields.forEach((el,i)=>{el.value=history?.steps[i].target??['H01','H04','H02'][i]})
    }
    for (const el of fields) el.onchange=reset
    run.onclick=async()=>{
      if (run.disabled || !current()) return
      reset()
      const targets=fields.map(el=>el.value)
      if (new Set(targets).size!==3) {warning.textContent='三个步骤需选择不同的目标孔。';return}
      const spec={mesh_id,input_sha256,targets}
      run.disabled=plan.disabled=true
      fields.forEach(f=>{f.disabled=true})
      status.textContent='正在核对源件并重放…'
      const controller=new AbortController()
      const observer=new MutationObserver(()=>{if (!body.isConnected) controller.abort()})
      observer.observe(body.parentElement,{childList:true})
      try {
        await getBytes(workspace,input_sha256)
        if (!current()) return
        const res=await fetch('/api/personal/cover-replay',{method:'POST',cache:'no-store',
          headers:{'X-VE-Workspace':workspace,'Content-Type':'application/json'},
          signal:AbortSignal.any([controller.signal,AbortSignal.timeout(75000)]),body:JSON.stringify(spec)})
        const data=await res.json()
        if (!current() || res.headers.get('X-VE-Workspace')!==workspace) throw Error('源件或工作区已切换。')
        if (!res.ok) throw Error(data.detail||'几何准备失败。')
        const steps=validate(data,spec)
        for (let i=0;i<steps.length;i++) {
          const s=steps[i],row=rows[i]
          row.querySelector('[data-step-state]').textContent=labels[s.status]
          row.querySelector('[data-step-faces]').textContent=ids(s.before_faces)+' → '+ids(s.after_faces)
          if (s.status==='failed') {
            row.className='ve-red'
            warning.textContent='第 '+s.index+' 步 · '+data.steps[i].message+' 可选 '+data.steps[i].candidates.join('、')
          }
        }
        if (data.status==='blocked') {
          status.textContent='重放已暂停，未生成派生件。'
          return
        }
        const bytes=Uint8Array.from(atob(data.step_base64),c=>c.charCodeAt(0))
        if (await fingerprint(bytes)!==data.step_sha256) throw Error('派生 STEP 摘要不符。')
        const file=new File([bytes],'A-'+targets.join('-')+'.step',{type:'model/step'})
        const history={source_id:node.id,mesh_id,input_sha256,kernel:data.kernel,steps,step_sha256:data.step_sha256}
        prepared={file,history}
        status.textContent='3/3 · 已验证派生 STEP。生成新网格后可查看准备历史。'
        apply.disabled=false
      } catch(e) {
        status.textContent=''
        warning.textContent=e.message
      } finally {
        observer.disconnect()
        run.disabled=plan.disabled=false
        fields.forEach(f=>{f.disabled=false})
      }
    }
    apply.onclick=()=>{
      if (prepared && current() && !apply.disabled) use(prepared.file,prepared.history)
    }
  },730)
}
