// 只有节点集合、顺序、关系与节点外字段均未变化时才使用对象补丁。
import {same} from './mechanics-state.js'

export function nodeChanges(before, next, systemBase, versions) {
  if (!before || !next || !systemBase) return null
  const {nodes:old, ...oldState} = JSON.parse(before)
  const {nodes, ...state} = next
  if (!Array.isArray(nodes) || !Array.isArray(old) || nodes.length !== old.length ||
      !same(state, oldState)) return null
  const changed = []
  for (const [i, node] of nodes.entries()) {
    if (!node?.id || ['id','type','parent','input'].some(key=>node[key] !== old[i]?.[key])) return null
    if (!same(node,old[i])) changed.push([node.id, {base:versions?.get(node.id) ?? systemBase, node}])
  }
  return changed.length ? Object.fromEntries(changed) : null
}

// 结构编辑可能同时改变选区、归属、连线、工况与布局。这些字段不能另发请求。
export function objectTransaction(before,next,base) {
  if (!before||!next||!base)return null
  const {nodes:previous,...old}=JSON.parse(before)
  const {nodes,...state}=next
  if (!Array.isArray(previous)||!Array.isArray(nodes)||!nodes.length)return null
  const prior=new Map(previous.map(n=>[n.id,n]))
  const ids=nodes.map(n=>n.id),present=new Set(ids)
  if (present.size!==nodes.length||prior.size!==previous.length||nodes.some(n=>
    !n.id||prior.has(n.id)&&prior.get(n.id).type!==n.type))return null
  const upserts=Object.fromEntries(nodes.filter(n=>!same(n,prior.get(n.id))).map(n=>[n.id,n]))
  const remove=previous.map(n=>n.id).filter(id=>!present.has(id))
  const reorder=ids.length!==previous.length||ids.some((id,i)=>id!==previous[i].id)
  if (!reorder&&!Object.keys(upserts).length&&same(old.edges,state.edges)&&
      same(old.graph?.pos,state.graph?.pos))return null
  const fields=Object.fromEntries(Object.entries(state).filter(([k,v])=>!Object.hasOwn(old,k)||!same(v,old[k])))
  const unset=Object.keys(old).filter(k=>!Object.hasOwn(state,k))
  return {base,upserts,remove,fields,unset,...reorder?{order:ids}:{}}
}

// 跨窗口合并后，仅写过的节点拥有新基版。整系统写入前核对本地未编辑的原件。
export async function verifySystemBases(payload, ids, stored, workspace, project) {
  if (!ids.length) return
  const response = await fetch('/api/personal/session', {cache:'no-store',
    headers:{'X-VE-Workspace':workspace, 'X-VE-Project-Id':project}})
  if (!response.ok || response.headers.get('X-VE-Workspace') !== workspace ||
      !project || response.headers.get('X-VE-Project-Id') !== project ||
      response.headers.get('X-VE-CAD-Damaged') === '1') throw Error('无法核对工作区基版，请保留本地编辑后重开')
  const {revision,state} = await response.json()
  if (!Number.isSafeInteger(revision) || revision < payload.expected_revision ||
      ids.some(id=>!same(state?.states?.[id],JSON.parse(stored.states.get(id))))) {
    throw Error('系统版本冲突，请先导出副本再重新打开')
  }
  payload.expected_revision = revision
  for (const id of ids) {
    if (payload.transactions?.[id])payload.transactions[id].base=revision
    else payload.bases.states[id] = revision
  }
}
