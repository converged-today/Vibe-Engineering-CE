// 接触票据独立于 INP 入口。显示、重送和复算仅引用原冻结模型。
export const isContact=item=>item?.analysis==='contact'
export const contactItem=data=>({...data,analysis:'contact',name:'双体压紧 · 面 '+data.master_face+' / '+data.slave_face})

export function completeContact(j) {
  return j.status==='completed' && !!j.run_id &&
    [j.reaction_z_n,j.contact_force_n,j.balance_error,j.max_displacement_mm,j.force_n].every(Number.isFinite) &&
    j.force_n>0 && j.balance_error>=0 && j.balance_error<=0.001 &&
    Math.abs(j.contact_force_n-j.force_n)<=j.force_n*0.001 &&
    Math.abs(j.reaction_z_n-j.force_n)<=j.force_n*0.001
}

export function describeContact(m,esc) {
  const rows=[
    ['主面 / 从面',`实体 ${m.master_body} · 面 ${m.master_face} / 实体 ${m.slave_body} · 面 ${m.slave_face}`],
    ['支承 / 载荷',`面 ${m.support_face} 固定 Uz / 面 ${m.load_face} 沿 −Z 加载 ${m.force_n} N`],
    ['导向',`X 最小面 ${m.guide_x_faces.join('、')} · Y 最小面 ${m.guide_y_faces.join('、')}`],
    ['两体材料',`E ${m.young_mpa} MPa · ν ${m.poisson}`],
    ['接触',`无摩擦 · 法向罚刚度 ${m.penalty_n_mm3} N/mm³`],
  ]
  return `<div class="ve-row"><b>物理接触对 · 法向压紧</b><span class="ve-tag">本机实算</span></div>
    <p>${esc(String(m.nodes))} 个节点 · ${esc(String(m.elements))} 个单元 · C3D4 · CalculiX 2.24</p>
    ${rows.map(([k,v])=>`<p>${k}　${esc(v)}</p>`).join('')}
    <p class="ve-sub" style="overflow-wrap:anywhere">输入 SHA-256　${esc(m.input_sha256)}</p>
    <div class="ve-note">请确认以上冻结输入。结果单独保存，不自动采信。</div>`
}

export function contactReport(job,esc) {
  const fields=[
    ['force_n','压紧合力','N'],['contact_force_n','界面法向传力','N'],
    ['reaction_z_n','底面反力 · Z','N'],['balance_error','反力平衡相对误差','%',100],
    ['max_displacement_mm','最大位移','mm'],['shear_force_n','界面切向力','N'],
    ['contact_area_mm2','接触面积','mm²'],['max_overclosure_mm','最大过闭合量','mm'],
    ['contact_points','接触积分点',''],['iterations','迭代次数',''],
  ]
  return `<p>主面 ${esc(String(job.master_face))} / 从面 ${esc(String(job.slave_face))} · 无摩擦 · 法向压紧</p>`+
    (completeContact(job)?fields.filter(([key])=>Number.isFinite(job[key])).map(([key,label,unit,factor=1])=>
      `<div class="ve-job" data-contact-output="${key}">${label}<span class="ve-fill"></span>${Number((job[key]*factor).toPrecision(7))} ${unit}</div>`).join(''):'')
}
