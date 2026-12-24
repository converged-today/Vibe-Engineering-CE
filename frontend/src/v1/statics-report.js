// Read only the job/field pair checked by readField, never a current draft or another run.
const num=x=>String(+x.toPrecision(9))
const vector=xyz=>xyz.map(num).join(' / ')
const faces=ids=>ids.map(id=>'F'+id).join('、')

export function staticParent(nodes,m) {
  const matches=(nodes||[]).filter(n=>n.parametricRevision?.step_sha256 &&
    n.parametricRevision.step_sha256===n.stepMesh?.source?.blob_sha256 &&
    n.stepMesh.versions?.some(v=>v.mesh_id===m.mesh_id &&
      v.mesh?.blob_sha256===m.mesh_sha256 && v.topology?.blob_sha256===m.topology_sha256))
  if(matches.length!==1)return null
  return matches[0]
}

export function runReference(job) {
  return {job:job.job_id,run:job.run_id,mesh:job.model.mesh_id,input:job.input_sha256,
    model:job.model.model_id,field:job.results.frd_sha256}
}

export function matchesReference(nodes,analysis,job) {
  const parent=staticParent(nodes,job.model),ref=runReference(job)
  return !!parent && !parent.standalone && analysis.parent===parent.id && analysis.input===parent.id &&
    Object.keys(ref).every(key=>ref[key]===analysis.staticRecord?.[key])
}

export async function attachRun(view,job) {
  const owner=view.s, parent=staticParent(owner.nodes,job.model)
  if(!parent || parent.standalone)throw Error('请先将对应网格零件加入 Flow。')
  const old=owner.nodes.find(n=>n.staticRecord?.job===job.job_id)
  if(old) {
    if (!matchesReference(owner.nodes,old,job)) throw Error('原静力记录的来源已变化。')
    return old
  }
  const id=view.uid('stat'),entry={
    id,type:'analysis',parent:parent.id,input:parent.id,rev:parent.rev,kind:'静力分析',
    solver:'CalculiX',name:'静力记录 · '+parent.parametricRevision.rev+' · '+job.run_id.slice(4,10),
    status:'实算记录 · 未采信',value:'',readOnly:true,staticRecord:runReference(job)
  }
  const edge={a:parent.id,b:id,kind:'data',label:'几何输入'}
  owner.nodes.push(entry)
  owner.edges.push(edge)
  try {
    if (!await view.session.flush()) throw Error('静力记录未保存，请重试。')
  } catch(error) {
    owner.nodes=owner.nodes.filter(n=>n!==entry)
    owner.edges=owner.edges.filter(e=>e!==edge)
    if (view.s===owner) view.save()
    throw error
  }
  return entry
}

export function staticText(job,design) {
  const {model:m,results:r}=job,s=m.settings
  const material=s.materials ? m.resolved_materials.map(b=>
    '实体 '+b.body+'   E = '+b.young_mpa+' MPa   泊松比 '+b.poisson+
    (s.gravity?'   重力 XYZ · N   '+vector(b.gravity_n):'')) :
    ['E = '+s.young_mpa+' MPa   泊松比 '+s.poisson]
  return [
    '线弹性静力分析   /   CalculiX 2.24   /   mm、N、MPa',
    ...(design?['设计   '+design.name+'   '+design.rev,'外形尺寸   '+design.size_mm.join(' × ')+' mm',
      '原生实体体积   '+num(design.volume_mm3)+' mm³']:[]),
    '', '01    冻结输入',
    m.element_type+'   '+m.nodes+' 个节点   '+m.elements+' 个单元',
    ...material, '固定 XYZ   '+faces(s.support_faces)+'   '+m.support_nodes+' 个节点',
    ...s.loads.map(l=>faces(l.faces)+'   '+(l.kind==='pressure'?
      '法向压力   '+l.pressure_mpa+' MPa':'合力 XYZ · N   '+vector(l.force_n))),
    '', '02    运行结果',
    '总载荷 XYZ · N   '+vector(r.applied_n),
    '支承反力 XYZ · N   '+vector(r.reaction_n),
    '相对平衡误差   '+num(r.balance_error)+'   应变能   '+num(r.strain_energy_j)+' J',
    '最大位移   '+num(r.max_displacement_mm)+' mm   节点 '+r.max_displacement_node,
    'Mises 峰值   '+num(r.max_mises_mpa)+' MPa   节点 '+r.max_mises_node,
    '应力经外推和节点平均，Mises 由平均张量计算。峰值与局部网格及支承有关。',
    '本页记录该次计算。工程判定另需复核实际工况、许用值与收敛性。',
    '', '03    原始记录',
    '作业   '+job.job_id,'运行   '+job.run_id,'票据   '+job.ticket_id,
    ...(design?['原生设计 SHA-256',design.native_sha256,'STEP SHA-256',design.step_sha256]:[]),
    '网格 SHA-256',m.mesh_sha256,'输入 SHA-256',job.input_sha256,'FRD SHA-256',r.frd_sha256,
  ].join('\n')
}

export function staticQuestion(job,design) {
  const {model:m,results:r}=job
  return '请解读以下静力计算结果，指出局限，并给出一个可复算的优化建议。不要直接判定合格。'+
    (design?'模型外形 '+design.size_mm.join(' × ')+' mm。':'')+
    '单元 '+m.element_type+'，共 '+m.elements+' 个，固定 '+m.settings.support_faces.length+' 个面。'+
    '总载荷 XYZ 为 '+vector(r.applied_n)+' N，反力 '+vector(r.reaction_n)+' N。'+
    '最大位移 '+num(r.max_displacement_mm)+' mm，节点平均 Mises 峰值 '+num(r.max_mises_mpa)+' MPa。'
}
