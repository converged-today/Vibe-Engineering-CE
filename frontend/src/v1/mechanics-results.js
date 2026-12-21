import {coupledFields,coupledReport,coupledTitle,completeCoupled} from './coupled-results.js'
import {advanced,kinds,mechanicsV3} from './mechanics-state.js'
import {advancedTitle,advancedFields,advancedReport,completeAdvanced} from './advanced-results.js'
export {kinds,mechanicsName} from './mechanics-state.js'

// 模型快照和运行结果分别保留，重送只带冻结模型号和请求号。
export const isMechanics=m=>kinds.includes(m?.analysis)
export const pairsOf=m=>m.pairs||[m]

export function mechanicsItem(kind,raw) {
  const model=raw.model||raw
  if (!kinds.includes(kind) || !new RegExp('^'+kind+'-[a-f0-9]{64}$').test(model.model_id) ||
      !model.settings?.confirmed || !/^[a-f0-9]{64}$/.test(model.input_sha256) ||
      raw.model && (raw.kind!==kind || ['model_id','input_sha256','candidate_sha256','mesh_id'].some(k=>raw[k]!==model[k]))) {
    throw Error('冻结模型与求解票据不符。')
  }
  const name=mechanicsV3.includes(kind)?coupledTitle(kind,model):advanced.includes(kind)?advancedTitle(kind,model):kind==='assembly'?`装配压紧 · ${model.bodies.length} 体 · ${model.pairs.length} 对`:
    `库仑摩擦 · μ ${model.settings.mu}`
  return {...raw,analysis:kind,name,model}
}
const fmt=v=>Number.isFinite(v)?String(+v.toPrecision(7)):'—'
export function mechanicsFields(m) {
  const s=m.settings,kind=m.model_id.split('-')[0]
  return [
    ['模型',m.model_id],['网格版本',m.mesh_id],['网格 SHA-256',m.mesh_sha256],['面映射 SHA-256',m.topology_sha256],
    [kind==='statics'?'几何候选 SHA-256':'接触候选 SHA-256',m.candidate_sha256],['约束自由度',m.constrained_dofs],
    ...(mechanicsV3.includes(kind)?coupledFields(kind,m):advanced.includes(kind)?advancedFields(m):[
    ...pairsOf(m).map((p,i)=>['接触对 '+(i+1),`实体 ${p.master_body} · 面 ${p.master_face} → 实体 ${p.slave_body} · 面 ${p.slave_face}`]),
    ['法向罚系数',fmt(m.penalty_n_mm3)+' N/mm³'],
    ['材料',`E ${s.young_mpa} MPa · ν ${s.poisson}`],
    ...(m.pairs?[
      ['支承 / 载荷',`面 ${s.support_face} 固定局部 Uz / 面 ${s.load_face} 沿局部 −Z 加载 ${s.force_n} N`],
      ['局部 +Z',m.axis.map(fmt).join(' / ')],['导向','每体两点，第一点限 Ux、Uy，第二点限 Uy'],
      ...(m.guides||[]).map(g=>['实体 '+g.body+' 导向节点',`${g.xy_node} / ${g.y_node}`]),
    ]:[
      ['支承 / 载荷',`面 ${s.support_face} 固定 XYZ / 面 ${s.load_face} 固定 Uy`],
      ['两步位移',`沿 −Z 压紧 ${s.compression_mm} mm，保持压紧并沿 X 移动 ${s.tangential_mm} mm`],
      ['库仑摩擦',`μ ${s.mu} · 切向罚系数 ${s.t_penalty_n_mm3} N/mm³`],
    ]),
    ]),
  ]
}
export function describeMechanics(item,esc) {
  const m=item.model
  return `<div class="ve-row"><b>${esc(item.name)}</b><span class="ve-tag">本机实算</span></div>
    <p>${fmt(m.nodes)} 个节点 · ${fmt(m.elements)} 个单元${m.element_type?' · '+esc(m.element_type):m.model_id.startsWith('joint-')?'':' · C3D4'} · CalculiX 2.24</p>
    ${mechanicsFields(m).slice(5).map(([k,v])=>`<p>${esc(k)}　${esc(v)}</p>`).join('')}
    <p class="ve-sub" style="overflow-wrap:anywhere">输入 SHA-256　${esc(m.input_sha256)}</p>
    <div class="ve-note">请确认以上冻结输入。结果单独保存，不自动采信。</div>`
}

export function completeMechanics(job) {
  const r=job.results
  if (job.status!=='completed' || !job.run_id || !r || !Number.isFinite(r.max_displacement_mm) ||
      r.max_displacement_mm<0 || !Number.isFinite(r.balance_error) || r.balance_error<0 || r.balance_error>0.001) return false
  if (mechanicsV3.includes(job.analysis)) return completeCoupled(job)
  if (advanced.includes(job.analysis)) return completeAdvanced(job)
  if (job.analysis==='assembly') return Number.isFinite(r.reaction_n) &&
    r.pairs?.length===job.model.pairs.length && r.pairs.every((p,i)=>Number.isFinite(p.contact_force_n) &&
      p.master_face===job.model.pairs[i].master_face && p.slave_face===job.model.pairs[i].slave_face)
  return [r.contact_force_n,r.shear_force_n,r.reaction_x_n,r.reaction_z_n].every(Number.isFinite) &&
    ['stick','slip','mixed'].includes(r.state)
}

export function mechanicsReport(item,esc) {
  if (!completeMechanics(item)) return ''
  const r=item.results
  const row=(key,label,v,unit='')=>`<div class="ve-job" data-result="${key}">${label}<div class="ve-fill"></div>${fmt(v)} ${unit}</div>`
  const values=(o,fields)=>fields.map(([k,label,u])=>row(k,label,o[k],u)).join('')
  const common=[['contact_area_mm2','接触面积','mm²'],['max_pressure_mpa','最大接触压力','MPa'],['max_overclosure_mm','最大过闭合量','mm']]
  if (advanced.includes(item.analysis)) return `<div data-mechanics-output>${(mechanicsV3.includes(item.analysis)?coupledReport:advancedReport)(item,esc,row,values,common)}
    ${row('balance_error','平衡相对误差',100*r.balance_error,'%')}${row('max_displacement_mm','最大位移',r.max_displacement_mm,'mm')}</div>`
  const state={stick:'黏着',slip:'滑移',mixed:'部分滑移'}
  const panels=item.analysis==='assembly'?
    row('reaction_n','轴向支承反力',r.reaction_n,'N')+r.pairs.map((p,i)=>`<details data-interface="${i}"><summary>接触对 ${i+1} · 面 ${fmt(p.master_face)} / ${fmt(p.slave_face)}　${fmt(p.contact_force_n)} N</summary>
      ${values(p,[['contact_force_n','法向传力','N'],...common])}</details>`).join(''):
    `<p>库仑摩擦 · ${state[r.state]}　μ ${fmt(item.model.settings.mu)}</p>`+
      values(r,[['contact_force_n','法向传力','N'],['shear_force_n','切向力幅值','N'],
        ['reaction_z_n','支承反力 · Z','N'],['reaction_x_n','支承反力 · X','N']])+
      `<details><summary>接触区与增量</summary>${values(r,[...common,['max_shear_mpa','最大切向应力','MPa'],['increments','增量数']])}
        ${r.history.map(h=>`<details data-increment="${fmt(h.increment)}">
          <summary>步 ${fmt(h.step)} · 增量 ${fmt(h.increment)}　${state[h.state]||'待核实'}　切向力 ${fmt(h.shear_force_n)} N</summary>
          ${values(h,[['compression_mm','压紧量','mm'],['tangential_mm','切向位移','mm'],
            ['contact_force_n','法向传力','N'],['sliding_points','滑移积分点'],['residual_percent','残差','%'],['iterations','迭代次数']])}</details>`).join('')}</details>`
  return `<div data-mechanics-output>${panels}${row('balance_error','反力平衡相对误差',100*r.balance_error,'%')}
    ${values(r,[['max_displacement_mm','最大位移','mm'],['contact_points','接触积分点'],['iterations','迭代次数']])}</div>`
}
