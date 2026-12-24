// 设置仅绑定已应用的网格版本。票据中的冻结输入保留当次计算的原始条件。
export const contactKinds=['contact','assembly','friction','spatial','multifriction','gap','clamp']
export const mechanicsV3=['gap','clamp','statics']
export const advanced=['spatial','multifriction','joint',...mechanicsV3]
export const availableKind=(session,k)=>mechanicsV3.includes(k)?session.hasMechanicsV3:
  advanced.includes(k)?session.hasMechanicsV2:k==='contact'?session.hasContact:session.hasMechanics
export const kinds=['assembly','friction',...advanced]
const titles={contact:'双体压紧',assembly:'装配接触',friction:'摩擦接触',
  spatial:'曲面与多方向接触',multifriction:'多对摩擦接触',joint:'连接器静力',
  gap:'非匹配曲面与间隙闭合',clamp:'螺栓预紧与接触',statics:'静力分析'}
export const mechanicsName=k=>titles[k]
export const savedContact=v=>contactKinds.find(k=>v[k])
export const same=(a,b)=>a===b || !!(a && b && typeof a==='object' && typeof b==='object' &&
  Array.isArray(a)===Array.isArray(b) && Object.keys(a).length===Object.keys(b).length &&
  Object.keys(a).every(k=>Object.hasOwn(b,k)&&same(a[k],b[k])))
export const matched=(p,v)=>p.mesh_id===v.mesh_id && p.mesh_sha256===v.mesh.blob_sha256 &&
  p.topology_sha256===v.topology.blob_sha256 && /^[a-f0-9]{64}$/.test(p.candidate_sha256)
export const activeConnectors=v=>(v.connectors||[]).filter(c=>c.enabled===true)

export const hasPreload=v=>activeConnectors(v).some(c=>c.type==='bolt' && c.preload===true)

export function checkConnectors(v,kind) {
  if (kind==='statics'&&savedContact(v)) throw Error('请先回到网格页删除已应用的接触条件。')
  if (contactKinds.includes(kind)&&v.support?.ids?.length) throw Error('请先返回网格页清除模态固定支承。')
  if (contactKinds.includes(kind)&&v.statics) throw Error('请先到静力分析工作页删除已应用的静力条件。')
  if (kind==='clamp') {
    if (!hasPreload(v)) throw Error('请先在连接器中启用螺栓预紧，填写预紧力并应用。')
    requireJoint(v)
    return
  }
  if (v.connectors!=null && (!Array.isArray(v.connectors) || v.connectors.some(c=>c?.enabled!==false))) {
    throw Error('此分析不含连接器。请使用连接器静力、螺栓预紧与接触，或先停用全部连接器。')
  }
}

export function exclusiveStatics(v) {
  checkConnectors(v,'statics')
  if (v.support?.ids?.length) throw Error('网格上还有模态支承。请返回网格页明确清除支承后再应用静力条件。')
  if (v.joint) throw Error('此版本仍有关联的连接器静力设置，请先回网格页核对。')
}

export function requireJoint(v) {
  if (!activeConnectors(v).length) throw Error('请先应用并启用连接器。')
  if (v.support?.ids?.length) throw Error('请先清除已应用的模态支承，再在连接器静力中选择支承。')
}
export function withReview(data) {
  const result={...data,confirmed:true}
  if (data.pairs) result.pairs=data.pairs.map(p=>({...p,confirmed:true}))
  return result
}
export async function validateSettings(view,kind,spec) {
  const response=await view.tickets.mechanics(kind,'/validate',spec)
  if (!same(response,spec)) throw Error('设置回执不符，请重新复核。')
}
export function verifyFrozen(kind,v,candidate,spec,model) {
  if (!matched(model,v) || model.nodes!==v.nodes || model.elements!==v.elements ||
      !same(model.settings,spec) || Object.keys(candidate).some(k=>!same(candidate[k],model[k])))
    throw Error('冻结输入与已复核的工况不符。')
  if (kind==='joint'||kind==='clamp') verifyConnectorModel(kind,v,model)
}

export function selectionMatches(c,pick){
  const faces=c.type==='pin'?[...c.faces]:[c.head,c.nut||c.thread]
  return pick?.id===c.id&&same(pick.faces,faces.sort((a,b)=>a-b))&&pick.side_count>0&&
    pick.node_count>0&&/^[a-f0-9]{64}$/.test(pick.selection_sha256)
}
const pinK=(mode,value,scale)=>mode==='free'?0:mode==='rigid'?null:value*scale

// 与 joint_kinematics.Couplings 对齐。刚性耦合逐节点三向约束，分布耦合按非自由分量计数。
export function verifyConnectorModel(kind,v,model) {
  requireJoint(v)
  if(kind==='joint'&&(hasPreload(v)||savedContact(v)))throw Error('连接器静力不含预紧或面接触。')
  if(kind==='clamp')checkConnectors(v,kind)
  const bad=()=>{throw Error('冻结连接器、选区、耦合方程或弹簧与当前配置不符。')}
  const active=activeConnectors(v)
  if(!same(model.settings?.connectors,v.connectors)||!model.settings.confirmed||
    model.active?.length!==active.length||model.links?.length!==active.length||
    v.connectors.some(c=>c.mesh_id!==v.mesh_id))bad()
  const springs=[],locks=[]
  let equations=0,auxiliaryCount=0
  for(const [i,c] of active.entries()){
    const pick=model.active[i],link=model.links[i]
    if(!selectionMatches(c,pick)||link?.id!==c.id||
      !Array.isArray(link.first)||!link.second?.length||link.stiffness?.length!==6||
      !link.stiffness.every(k=>k===null||Number.isFinite(k)&&k>=0)||
      link.spring_nodes?.length!==link.stiffness.filter(k=>k>0).length)bad()
    if(c.type==='pin'){
      if((c.interaction==='ground')!==(link.first.length===0)||
        !same(link.stiffness,[null,null,pinK(c.axial,c.stiffness,0.001),
          null,null,pinK(c.rotation,c.torsion,1000)]))bad()
    }else if(c.type!=='bolt'||!link.first.length||link.spring_nodes.length!==6)bad()
    const nodes=[...link.first,...link.second]
    if(pick.node_count!==nodes.length||new Set(nodes).size!==nodes.length||
      !nodes.every(n=>Number.isSafeInteger(n)&&n>0&&n<=model.nodes))bad()
    if(c.behavior==='RBE2'){
      equations+=3*nodes.length
      auxiliaryCount+=2+link.stiffness.filter(k=>k!==null).length
    }else if(c.behavior==='RBE3'){
      equations+=link.stiffness.filter(k=>k!==0).length
      auxiliaryCount+=link.spring_nodes.length
    }
    else bad()
    springs.push(...link.spring_nodes)
    if(c.type==='bolt'&&c.preload)locks.push(model.lock_nodes?.[c.id])
  }
  const auxiliary=[...springs,...locks]
  if(model.equations!==equations||model.spring_elements!==springs.length||model.auxiliary_nodes!==auxiliaryCount+locks.length||
    locks.length!==Object.keys(model.lock_nodes||{}).length||new Set(auxiliary).size!==auxiliary.length||
    !auxiliary.every(n=>Number.isSafeInteger(n)&&n>model.nodes&&n<=model.nodes+model.auxiliary_nodes))bad()
}
