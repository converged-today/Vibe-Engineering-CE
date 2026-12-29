import {askUser} from './desktop-dialog.js'
import {contactKinds,same} from './mechanics-state.js'

// 确认期间视图可能被重挂载，或者当前工程已切换到另一版网格。
export async function confirmCondition(view,v,owner,message) {
  const state=view.s,session=view.session,workspace=session.workspace
  const snapshot=()=>[
    v.mesh_id,v.mesh?.blob_sha256,v.topology?.blob_sha256,v.connectors,v.support,v.statics,v.joint,
    ...contactKinds.map(k=>v[k]),
    [...owner.querySelectorAll('input,select')].map(field=>[field.name,field.value,field.checked])
  ]
  const before=structuredClone(snapshot())
  if (!await askUser(owner,message)) return false
  return owner.isConnected && view.s===state && session===view.session && session.workspace===workspace &&
    view.stepActive() && state.nodes.some(n=>n.stepMesh?.versions[n.stepMesh.selected]===v) &&
    same(before,snapshot())
}
