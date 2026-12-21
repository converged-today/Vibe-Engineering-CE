import {activeConnectors,mechanicsName,same} from './mechanics-state.js'
import {fmt} from './mechanics-fields.js'

const vector=v=>Array.isArray(v) && v.length===3 && v.every(Number.isFinite)
const xyz=v=>v.map(fmt).join(' / ')
const label=(p,i)=>`接触对 ${i+1} · 面 ${p.master_face} / ${p.slave_face}`
const material=s=>`E ${fmt(s.young_mpa)} MPa · ν ${fmt(s.poisson)}`
const positive=n=>Number.isFinite(n)&&n>0
const node=(n,m)=>Number.isSafeInteger(n)&&n>0&&n<=m.nodes
const digest=s=>/^[a-f0-9]{64}$/.test(s)

export function coupledTitle(kind,m) {
  if (kind==='statics') return `静力分析 · ${m.element_type} · ${m.bodies.length} 体 · ${m.settings.loads.length} 组面载荷${m.settings.gravity?' · 重力':''}`
  return `${mechanicsName(kind)} · ${m.pairs.length} 对`
}

export function coupledFields(kind,m) {
  const s=m.settings
  const rows=s.materials?[]:[['材料',material(s)]]
  if (kind==='statics') {
    if (s.materials) {
      if (s.temperature_c!=null) rows.push(['材料取值温度',s.temperature_c+' °C · 分段线性插值'])
      for (const entry of s.materials) {
        const r=m.resolved_materials?.find(x=>x.body===entry.body)
        if (!r || !positive(r.volume_mm3) || !positive(r.young_mpa) || !Number.isFinite(r.poisson)
            || !vector(r.gravity_n) || (s.gravity&&!positive(r.density_kg_m3))) throw Error('实体材料或重力数据不完整。')
        rows.push(['实体 '+entry.body,entry.name+' · '+entry.source+' · '+fmt(r.volume_mm3)+' mm³'],
          ['生效物性',material(r)+(r.density_kg_m3==null?'':' · ρ '+fmt(r.density_kg_m3)+' kg/m³')])
        if (entry.curve) rows.push(['温度曲线',entry.curve.map(p=>p.temperature_c+' °C · '+material(p)+
          (p.density_kg_m3==null?'':' · ρ '+p.density_kg_m3+' kg/m³')).join(' ｜ ')])
        if (s.gravity) rows.push(['实体 '+entry.body+' 重力 · XYZ',xyz(r.gravity_n)+' N'])
      }
      if (s.gravity) rows.push(['重力加速度',s.gravity.acceleration_m_s2+' m/s² · 方向 '+xyz(s.gravity.direction)])
    }
    rows.push(['固定支承',`面 ${s.support_faces.join(' / ')} · XYZ · ${m.support_nodes} 节点`])
    s.loads.forEach((l,i)=>rows.push([`载荷 ${i+1} · 面 ${l.faces.join(' / ')}`,
      l.kind==='force'?'合力 XYZ '+xyz(l.force_n)+' N':'沿内法线压力 '+fmt(l.pressure_mpa)+' MPa']))
    rows.push(['合计加载 · XYZ',xyz(m.applied_n)+' N'],['受载节点',m.loaded_nodes])
    return rows
  }
  rows.push(['支承 / 载荷',`面 ${s.support_face} 固定 XYZ / 面 ${s.load_face}`],
    ['法向罚系数',fmt(m.penalty_n_mm3)+' N/mm³'])
  if (kind==='gap') rows.push(['规定位移 · XYZ',xyz(s.vector)+' mm'])
  else {
    rows.push(['第一步','螺栓预紧'],['第二步 · 合力 XYZ','锁定调节量，施加 '+xyz(s.force_n)+' N'])
    activeConnectors(s).forEach((c,i)=>{
      const selection=m.active[i]
      rows.push([c.name,`${c.behavior} · 面 ${selection.faces.join(' / ')} · ${selection.node_count} 节点`])
      if (c.type==='bolt') rows.push(['螺栓',`Ø ${fmt(c.diameter*1000)} mm · E ${fmt(c.young/1e6)} MPa · ν ${fmt(c.poisson)} · ${c.preload?'预紧 '+fmt(c.force)+' N':'无预紧'}`])
      else rows.push(['销连接',`轴向 ${c.axial==='spring'?fmt(c.stiffness/1000)+' N/mm':c.axial} · 转动 ${c.rotation==='spring'?fmt(c.torsion)+' N·m/rad':c.rotation}`])
    })
  }
  m.pairs.forEach((p,i)=>{
    rows.push([label(p,i),`实体 ${p.master_body} → 实体 ${p.slave_body} · ${fmt(p.area_mm2)} mm²`])
    if (kind==='gap') rows.push(['离散间隙',`${fmt(p.gap_mm)} 至 ${fmt(p.max_gap_mm)} mm · 主 / 从 ${p.master_facets} / ${p.slave_facets} 片`])
  })
  return rows
}

export function completeCoupled(job) {
  const r=job.results,m=job.model
  if (!vector(r.reaction_n)||!vector(r.applied_n)) return false
  if (job.analysis==='statics') return digest(r.frd_sha256) && r.frd_sha256===job.outputs_sha256?.['mod.frd'] &&
    node(r.max_displacement_node,m) && node(r.max_mises_node,m) && Number.isFinite(r.max_mises_mpa) &&
    r.max_mises_mpa>=0 && positive(r.strain_energy_j)
  const gap=job.analysis==='gap'
  const valid=stage=>!!stage&&vector(stage.reaction_n)&&vector(stage.applied_n)&&
    stage.balance_error>=0&&stage.balance_error<=.001&&stage.pairs?.length===m.pairs.length&&
    stage.pairs.every((p,i)=>{
      const open=gap?!p.closed:p.separated
      return p.master_face===m.pairs[i].master_face&&p.slave_face===m.pairs[i].slave_face&&
        vector(p.force_n)&&typeof (gap?p.closed:p.separated)==='boolean'&&
        (open?p.contact_points===0&&p.contact_force_n===0&&p.contact_area_mm2===0:
          positive(p.contact_points)&&positive(p.contact_area_mm2)&&positive(p.contact_force_n))
    })
  if (!valid(r)) return false
  if (gap) return r.history?.length>0 && r.history.every((h,i)=>valid(h)&&h.increment===i+1&&vector(h.vector)) &&
    r.history.at(-1).time===1 && same(r.pairs,r.history.at(-1).pairs)
  return valid(r.preload)&&[r.preload,r].every(h=>h.connectors?.length===m.active.length &&
    h.connectors.every((c,i)=>c.id===m.active[i].id && Number.isFinite(c.axial_force_n)))
}

export function coupledReport(item,esc,row,values,common) {
  const r=item.results,m=item.model,statics=item.analysis==='statics',gap=item.analysis==='gap'
  const line=(name,v)=>`<div class="ve-job">${name}<div class="ve-fill"></div>${xyz(v)} N</div>`
  const forces=h=>line('外载合力 · XYZ',h.applied_n)+line('支承反力 · XYZ',h.reaction_n)
  if (statics) return forces(r)+values(r,[
    ['max_mises_mpa','最大等效应力 · 节点 '+r.max_mises_node,'MPa'],
    ['strain_energy_j','应变能','J']])+`<p class="ve-sub">最大位移节点 ${r.max_displacement_node} · 应力按节点外推平均</p>`
  const interfaces=(h,final)=>h.pairs.map((p,i)=>`<details ${final?'data-interface="'+i+'"':'data-stage-pair="'+i+'"'}>
    <summary>${label(p,i)} · ${gap?p.closed?'闭合':'未闭合':p.separated?'分离':'接触'}　${fmt(p.contact_force_n)} N</summary>
    ${line('从体合力 · XYZ',p.force_n)}${values(p,[['contact_points','接触积分点'],...common])}
    ${gap?row('min_gap_mm','最小离散间隙',p.min_gap_mm,'mm'):''}</details>`).join('')
  if (gap) return forces(r)+interfaces(r,true)+`<details><summary>闭合历程 · ${r.history.length} 个增量</summary>
    ${r.history.map(h=>`<details data-increment="${h.increment}"><summary>增量 ${h.increment} · ${h.pairs.filter(p=>p.closed).length} 对闭合 · ${fmt(100*h.time)}%</summary>
      <p>规定位移 XYZ　${xyz(h.vector)} mm</p>${forces(h)}${interfaces(h,false)}
      ${values(h,[['iterations','迭代次数'],['residual_percent','残差','%']])}</details>`).join('')}</details>`
  const active=activeConnectors(m.settings)
  const stage=(h,i)=>`<section data-clamp-step="${i}"><h4>${i===1?'第一步 · 预紧':'第二步 · 锁定调节量并加载'}</h4>
    ${forces(h)}${h.connectors.map((c,j)=>`<details data-connector-output>
      <summary>${esc(active[j].name)} · 轴力 ${fmt(c.axial_force_n)} N</summary>
      ${values(c,[['axial_force_n','轴力 · 拉伸为正','N'],['shear_force_n','剪力幅值','N'],
        ['axial_displacement_mm','轴向相对位移','mm'],['rotation_rad','相对转角','rad'],['torque_nmm','扭矩','N·mm'],
        ...['adjustment_mm','elastic_extension_mm'].filter(k=>Number.isFinite(c[k])).map(k=>[k,k==='adjustment_mm'?'调节量':'弹性伸长','mm'])])}
      <p class="ve-sub" style="overflow-wrap:anywhere">作用区 SHA-256　${esc(m.active[j].selection_sha256)}</p></details>`).join('')}
    ${interfaces(h,i===2)}${i===1?row('preload_error','预紧平衡相对误差',100*h.balance_error,'%'):''}</section>`
  return stage(r.preload,1)+stage(r,2)
}
