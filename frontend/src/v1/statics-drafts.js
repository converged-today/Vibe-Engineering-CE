import {same} from './mechanics-state.js'
import {askUser} from './desktop-dialog.js'

// 以网格版本对象隔离同机的工作页。只遍历当前目录可达的版本，不持有已删除的系统。
export const drafts=new WeakMap(),transfers=new WeakMap(),editing=new WeakMap()
export const identity=(record,v,workspace)=>[record.source?.blob_sha256,v.mesh_id,v.mesh?.blob_sha256,
  v.topology?.blob_sha256,v.nodes,v.elements,v.element_type,v.solids,workspace]

export function pendingDraft(record,v,workspace) {
  if (editing.has(v)) return editing.get(v)()
  if (transfers.has(v) && !v.statics) return true
  const prior=drafts.get(v)
  return !!prior?.modified && same(prior.baseline,v.statics) && same(prior.origin,identity(record,v,workspace))
}

export function staticEditLocation(view) {
  if (!view.session?.hasMechanicsV3 || !view.db()) return ''
  const {systems,states}=view.db()
  for (const [id,project,system] of systems) {
    for (const node of states[id]?.nodes??[]) {
      const record=node.stepMesh
      if (!Array.isArray(record?.versions)) continue
      const index=record.versions.findIndex(v=>v.topology && (v.solids===1 || view.session.hasMechanicsV4) &&
        pendingDraft(record,v,view.session.workspace))
      if (index!==-1) return project+' · '+system+' / '+node.name+' / M'+(index+1)
    }
  }
  return ''
}

export const discardMessage='放弃本版工作页草稿和本次会话的选集？保留上一次已保存的静力条件和历史运行。'
// 网格或原件读不到时仍能重试，或由用户明确放弃本次会话的草稿。
export function offerDiscard(view,el,node) {
  const record=node?.stepMesh,v=record?.versions[record.selected]
  if (!window.__VE_TAURI__ || !v || !pendingDraft(record,v,view.session.workspace)) return
  const prior=drafts.get(v),transfer=transfers.get(v)
  const button=document.createElement('button')
  button.className='btn'
  button.textContent='放弃工作页草稿'
  button.onclick=async()=>{
    if (!await askUser(button,discardMessage) || view.node(node.id)!==node || node.stepMesh!==record ||
        record.versions[record.selected]!==v || editing.has(v) ||
        drafts.get(v)!==prior || transfers.get(v)!==transfer) return
    drafts.delete(v)
    transfers.delete(v)
    button.remove()
  }
  el.append(button)
}
