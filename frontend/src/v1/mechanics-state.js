// 设置仅绑定已应用的网格版本。票据中的冻结输入保留当次计算的原始条件。
export const contactKinds=['contact','assembly','friction','spatial','multifriction']
export const advanced=['spatial','multifriction','joint']
export const kinds=['assembly','friction',...advanced]
const titles={contact:'双体压紧',assembly:'装配接触',friction:'摩擦接触',
  spatial:'曲面与多方向接触',multifriction:'多对摩擦接触',joint:'连接器静力'}
export const mechanicsName=k=>titles[k]
export const savedContact=v=>contactKinds.find(k=>v[k])
export const same=(a,b)=>a===b || !!(a && b && typeof a==='object' && typeof b==='object' &&
  Array.isArray(a)===Array.isArray(b) && Object.keys(a).length===Object.keys(b).length &&
  Object.keys(a).every(k=>Object.hasOwn(b,k)&&same(a[k],b[k])))
export const matched=(p,v)=>p.mesh_id===v.mesh_id && p.mesh_sha256===v.mesh.blob_sha256 &&
  p.topology_sha256===v.topology.blob_sha256 && /^[a-f0-9]{64}$/.test(p.candidate_sha256)
export const activeConnectors=v=>(v.connectors||[]).filter(c=>c.enabled===true)

export function checkConnectors(v) {
  if (v.connectors!=null && (!Array.isArray(v.connectors) || v.connectors.some(c=>c?.enabled!==false))) {
    throw Error('此分析不含连接器。请使用连接器静力，或先停用全部连接器。')
  }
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
  if (kind==='joint') {
    const active=activeConnectors(v)
    if (!active.length || model.active?.length!==active.length ||
        !model.active.every((x,i)=>x.id===active[i].id && /^[a-f0-9]{64}$/.test(x.selection_sha256)))
      throw Error('冻结模型的连接器及选区不匹配。')
  }
}
