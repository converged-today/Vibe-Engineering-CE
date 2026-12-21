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
  for (const id of ids) payload.bases.states[id] = revision
}
