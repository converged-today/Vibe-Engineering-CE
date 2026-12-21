// 只从指定作业的原始输出核对量值，不触发求解或自动采信。
const fmt=n=>Number.isFinite(n)?String(Number(n.toPrecision(7))):'—'
const state={single:'单档读数',stable:'连续两档满足判据',unstable:'未达到判据',indeterminate:'近零量 · 仅核对绝对差'}
const units=n=>n==null?'—':fmt(n)+'%'
const text=j=>j.model.elements+' 单元 · '+j.run_id.slice(0,16)+' · '+j.submitted_at.slice(0,19).replace('T',' ')

function verify(data,picked) {
  const bad=()=>{throw Error('结果与所选运行或冻结网格不一致。')}
  if (data.kind!==picked[0].analysis || !Object.hasOwn(state,data.status) ||
      (data.status==='single')!==(picked.length===1) || !/^[a-f0-9]{64}$/.test(data.source_sha256) ||
      data.runs?.length!==picked.length || new Set(data.runs.map(r=>r.job_id)).size!==picked.length ||
      !data.region || !data.rows?.length) bad()
  for (const [i,r] of data.runs.entries()) {
    const j=picked.find(item=>item.job_id===r.job_id)
    if (!j || ['ticket_id','run_id','mesh_id','input_sha256'].some(k=>r[k]!==j[k]) ||
        r.nodes!==j.model.nodes || r.elements!==j.model.elements || !(r.mesh_size_mm>0) ||
        i>0 && !(r.mesh_size_mm<data.runs[i-1].mesh_size_mm)) bad()
  }
  for (const r of data.rows) {
    if (r.values?.length!==(r.key==='vector_change'?0:picked.length) || !r.values.every(Number.isFinite) ||
        r.differences?.length!==picked.length-1 || r.differences.some(d=>
          !Number.isFinite(d.absolute) || d.percent!==null&&!Number.isFinite(d.percent))) bad()
  }
}

function render(view,data) {
  const {esc:E}=view,{runs,rows,status}=data
  const many=runs.length===3
  const limit=r=>r.mode==='info'?'诊断':r.mode==='absolute'?'差 '+fmt(r.limit)+' '+E(r.unit):
    (r.mode==='maximum'?'各档 ':'变化 ')+'≤ '+units(r.limit)
  const result=r=>r.mode==='info'?'':r.passed===null?' · 近零':r.passed?' · 满足':' · 超限'
  const diff=d=>fmt(d.absolute)+(d.percent==null?'':'<br><small class="ve-sub">'+units(d.percent)+'</small>')
  return `<p class="${status==='unstable'?'ve-red':'ve-blue'}" data-verdict="${status}">${state[status]} · 未采信</p>
    <p>${E(data.region)}</p><div style="overflow:auto">
    <table class="ve-table" data-convergence-table><thead><tr><th>指标</th>
    ${runs.map((r,i)=>`<th>${many?'ABC'[i]+' · ':''}${fmt(r.mesh_size_mm)} mm<br>${r.elements} 单元</th>`).join('')}
    ${many?'<th>A → B</th><th>B → C</th><th>研发判据</th>':''}</tr></thead><tbody>
    ${rows.map(r=>`<tr data-metric="${E(r.key)}"><td>${E(r.label)} · ${E(r.unit)}</td>
    ${runs.map((_,i)=>`<td>${fmt(r.values[i])}</td>`).join('')}
    ${r.differences.map(d=>'<td>'+diff(d)+'</td>').join('')}
    ${many?`<td class="${r.passed===false?'ve-red':''}">${limit(r)}${result(r)}</td>`:''}</tr>`).join('')}
    </tbody></table></div>
    <p class="ve-sub">${many?'相邻档显示绝对差和相对细网格的变化率。近零只看绝对差，诊断项不参与判定。':'仅核对本次运行。另选两次不同尺寸的运行可比较网格收敛。'}判定仅适用于所选网格，不能推断其他尺寸或连续体精度。</p>
    <details><summary>运行来源与测量位置</summary>
    <p style="overflow-wrap:anywhere">STEP SHA-256　${E(data.source_sha256)}</p>
    ${runs.map((r,i)=>`<section style="overflow-wrap:anywhere"><b>${'ABC'[i]} · ${E(r.run_id)}</b>
      <p>${r.nodes} 节点 · 罚系数 ${fmt(r.penalty_n_mm3)} N/mm³</p>
      ${r.details.map(d=>'<p>'+E(d)+'</p>').join('')}
      <p class="ve-sub">网格　${E(r.mesh_id)}<br>输入 SHA-256　${E(r.input_sha256)}</p></section>`).join('')}</details>
    <div class="ve-act"><button class="btn" data-export-convergence>${view.ico('download')}导出核对记录</button></div>`
}

export function showConvergence(view,job,other,request,back) {
  const {esc:E,ico}=view
  const choices=other.filter(j=>j.mesh_id!==job.mesh_id)
  const options=choices.map(j=>`<option value="${E(j.job_id)}">${E(text(j))}</option>`).join('')
  view.modal('网格收敛对比 · '+(job.analysis==='gap'?'非匹配曲面与间隙闭合':'螺栓预紧与接触'),`
    <div class="ve-row"><button type="button" class="btn" data-back>${ico('arrow-left')}作业监控</button>
    <span>本次运行　${E(text(job))}</span></div>
    <p class="ve-sub">选用同一 STEP、算法、工况和区域的手动网格，按目标边长从粗到细排列。只读已完成的本机作业。</p>
    <div class="ve-grid">${[1,2].map(n=>`<label class="ve-field">对比运行 ${n}
      <select data-other-run="${n}"><option value="">请选择运行</option>${options}</select></label>`).join('')}</div>
    <div class="ve-act"><button class="btn" data-single>查看本次精度</button>
      <button class="primary" disabled data-compare>${ico('columns-2')}三档对比</button></div>
    <section aria-live="polite" data-comparison></section>`,body=>{
    const q=s=>body.querySelector(s),out=q('[data-comparison]')
    const selects=[...body.querySelectorAll('[data-other-run]')]
    const single=q('[data-single]'),compare=q('[data-compare]')
    const picked=()=>selects.map(s=>choices.find(j=>j.job_id===s.value))
    const ready=()=>{compare.disabled=new Set([job,...picked()].map(j=>j?.mesh_id).filter(Boolean)).size!==3}
    q('[data-back]').onclick=back
    selects.forEach(s=>s.onchange=()=>{out.replaceChildren();ready()})
    async function read(list) {
      single.disabled=compare.disabled=true
      selects.forEach(s=>s.disabled=true)
      out.textContent='正在核对冻结输入、原始结果与测量位置…'
      try {
        const data=await request('/'+job.analysis+'/convergence',{job_ids:list.map(j=>j.job_id)},240000)
        if (!out.isConnected) return
        verify(data,list)
        out.innerHTML=render(view,data)
        q('[data-export-convergence]').onclick=()=>view.download(JSON.stringify(data,null,2),'convergence-'+job.run_id+'.json','application/json')
      } catch(error) {
        out.innerHTML='<p role="alert" class="ve-red">'+E(error.message)+'</p>'
      } finally {
        selects.forEach(s=>s.disabled=false)
        single.disabled=false
        ready()
      }
    }
    single.onclick=()=>read([job])
    compare.onclick=()=>read([job,...picked()])
  },1000)
}
