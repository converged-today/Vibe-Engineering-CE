import {activeConnectors,mechanicsName} from './mechanics-state.js'
import {fmt} from './mechanics-fields.js'

const states={stick:'黏着',mixed:'部分滑移',slip:'全滑移'}
const xyz=v=>v.map(fmt).join(' / ')
const finiteVector=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const pairLabel=(p,i)=>`接触对 ${i+1} · 面 ${p.master_face} / ${p.slave_face}`
const kindOf=m=>m.model_id.split('-')[0]

export function advancedTitle(kind,m) {
  if (kind==='joint') return m.active.length===1?activeConnectors(m.settings)[0].name+' · 连接器静力':`连接器静力 · ${m.active.length} 个`
  return `${mechanicsName(kind)} · ${m.bodies.length} 体 · ${m.pairs.length} 对`
}

export function advancedFields(m) {
  const s=m.settings
  const support=s.support_face===null?'接地销':`面 ${s.support_face} 固定 XYZ`
  const rows=[
    ['参与体',m.bodies.join('、')],['材料',`E ${s.young_mpa} MPa · ν ${s.poisson}`],
    ['支承 / 载荷',`${support} / 面 ${s.load_face}`],
  ]
  if (kindOf(m)==='joint') {
    return rows.concat([
      ['全局合力 · XYZ',xyz(s.force_n)+' N'],
      ['辅助节点 / 弹簧单元 / 方程',`${m.auxiliary_nodes} / ${m.spring_elements} / ${m.equations}`],
      ...activeConnectors(s).flatMap((a,i)=>{
        const region=m.active[i]
        const terms=a.type==='bolt'?
          `直径 ${fmt(1000*a.diameter)} mm · E ${fmt(a.young/1e6)} MPa · ν ${a.poisson}${a.preload?' · 预紧 '+a.force+' N':''}`:
          `转动 ${motion(a.rotation,a.torsion,'N·m/rad')} · 轴向 ${motion(a.axial,a.stiffness,'N/m')}`
        return [[a.name,`${a.behavior} · 面 ${region.faces.join(' / ')} · ${region.node_count} 节点`],['参数',terms]]
      }),
      ['作用范围','仅启用的连接器传力，无面接触'],
    ])
  }
  rows.push(['法向罚系数',fmt(m.penalty_n_mm3)+' N/mm³'])
  if (kindOf(m)==='spatial') rows.push([s.mode==='force'?'合力 · XYZ':'位移 · XYZ',xyz(s.vector)+(s.mode==='force'?' N':' mm')])
  else rows.push(['两步位移',`沿 −Z 压紧 ${s.compression_mm} mm，保持压紧沿 X 移动 ${s.tangential_mm} mm · Uy 固定`])
  for (const [i,p] of m.pairs.entries()) {
    const setting=s.pairs[i]
    rows.push([pairLabel(p,i),`实体 ${p.master_body} → ${p.slave_body} · ${p.curved?'曲面':'平面'} · ${fmt(p.area_mm2)} mm²`])
    if (s.friction) rows.push(['切向行为',`μ ${setting.mu} · 罚系数 ${setting.t_penalty_n_mm3} N/mm³`])
  }
  return rows
}
function motion(type,k,unit) {
  return type==='spring'?fmt(k)+' '+unit:type==='rigid'?'刚性':'自由'
}

export function completeAdvanced(item) {
  const r=item.results,m=item.model
  if (item.analysis==='joint') return finiteVector(r.reaction_n) && m.active.length>0 &&
    r.connectors?.length===m.active.length && r.connectors.every((t,i)=>t.id===m.active[i].id &&
      [t.axial_force_n,t.shear_force_n,t.axial_displacement_mm,t.rotation_rad,t.torque_nmm].every(Number.isFinite))
  const pairs=frame=>frame?.pairs?.length===m.pairs.length && frame.pairs.every((p,i)=>
    p.master_face===m.pairs[i].master_face&&p.slave_face===m.pairs[i].slave_face&&
    p.contact_points>0 && Number.isFinite(p.contact_force_n) && (item.analysis==='spatial'?finiteVector(p.force_n):
    Number.isFinite(p.shear_force_n)&&Object.hasOwn(states,p.state)))
  if (!pairs(r)) return false
  if (item.analysis==='spatial') return finiteVector(r.reaction_n)&&finiteVector(r.applied_n)
  return [r.reaction_x_n,r.reaction_z_n].every(Number.isFinite) && r.increments>=2 &&
    r.history?.length===r.increments && r.history.every(pairs)
}

export function advancedReport(item,esc,row,values,common) {
  const r=item.results,m=item.model
  const line=(name,v)=>`<div class="ve-job">${name}<div class="ve-fill"></div>${xyz(v)} N</div>`
  const reaction=()=>line('支承反力 · XYZ',r.reaction_n)
  if (item.analysis==='joint') {
    const active=activeConnectors(m.settings)
    return reaction()+r.connectors.map((t,i)=>`<details data-connector-output data-joint-id="${esc(t.id)}" ${i===0?'open':''}>
      <summary>${esc(active[i].name)} · ${esc(t.behavior)}　轴力 ${fmt(t.axial_force_n)} N</summary>
      ${values(t,[['axial_force_n','轴力 · 拉伸为正','N'],['shear_force_n','剪力幅值','N'],
        ['axial_displacement_mm','轴向相对位移','mm'],['rotation_rad','相对转角','rad'],['torque_nmm','扭矩','N·mm']])}
      ${t.axial_stiffness_n_mm==null?'':row('axial_stiffness_n_mm','轴向刚度',t.axial_stiffness_n_mm,'N/mm')}
      <p class="ve-sub" style="overflow-wrap:anywhere">作用区 SHA-256　${esc(m.active[i].selection_sha256)}</p></details>`).join('')
  }
  const spatial=item.analysis==='spatial'
  const overview=spatial?line('加载端合力 · XYZ',r.applied_n)+reaction():
    values(r,[['reaction_z_n','支承反力 · Z','N'],['reaction_x_n','支承反力 · X','N']])
  const pairs=r.pairs.map((p,i)=>`<details data-interface="${i}">
    <summary>${esc(pairLabel(p,i))}　${spatial?fmt(p.contact_force_n)+' N':`μ ${fmt(m.settings.pairs[i].mu)} · ${states[p.state]} · ${fmt(p.shear_force_n)} N`}</summary>
    ${spatial?line('从面受力 · XYZ',p.force_n)+row('contact_force_n','合力模',p.contact_force_n,'N'):
      values(p,[['contact_force_n','法向传力','N'],['shear_force_n','切向力幅值','N'],['force_x_n','从面受力 · X','N'],
        ['max_shear_mpa','最大切向应力','MPa'],['sliding_points','滑移积分点']])}
    ${values(p,[...common,['contact_points','接触积分点']])}</details>`).join('')
  const history=spatial?'':`<details><summary>增量记录 · ${fmt(r.increments)} 个</summary>${r.history.map(h=>
    `<details data-increment="${fmt(h.increment)}"><summary>步 ${fmt(h.step)} · 增量 ${fmt(h.increment)}　残差 ${fmt(h.residual_percent)}%</summary>
      ${h.pairs.map((p,i)=>row('increment_force',`接触对 ${i+1} · ${states[p.state]} · 切向力`,p.shear_force_n,'N')).join('')}</details>`).join('')}</details>`
  return overview+pairs+history+row('iterations','迭代次数',r.iterations)
}
